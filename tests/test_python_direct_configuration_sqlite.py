"""Owned app.execute routes local Val common routines to ordinary SQLite."""
from contextlib import closing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from configuration_runtime_fixture import SERVER, module_files
from test_runtime_context_bindings import BODY
from test_configuration_enumerations import enum_files
from yadinassi import Interpreter
from yadinassi.configuration.configuration_modules import MODULE_RUNTIME
from yadinassi.configuration.configuration_runtime import ConfigurationApplication
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.direct.python_direct import PythonDirectUnsupported


class DirectConfigurationSQLiteTests(unittest.TestCase):
    def make(self, common_body, *, with_enums=False, output=print):
        module='Function Check() Export\n'+common_body+'\nEndFunction'
        files=enum_files() if with_enums else module_files([('Tools',module,{})])
        if with_enums:files['CommonModules/Tools/Ext/Module.bsl']=module.encode()
        config = import_configuration(files,module_runtime=MODULE_RUNTIME)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        context = SQLiteDBContext.create(Path(temp.name)/'app.sqlite',config)
        self.addCleanup(context.close)
        seed = Interpreter(database_context=context)
        try: seed.execute('C=Catalogs.Categories.CreateItem();C.Code="01";C.Description="target";C.Write();')
        finally: seed.close()
        app = ConfigurationApplication(config,database_context=context,output=output)
        self.addCleanup(lambda: app.close(force=True))
        app.start()
        return app,context

    def test_client_module_has_query_temp_manager_and_catalog_buffers(self):
        app, context = self.make(BODY)
        with patch.object(context.backend,'begin_write',side_effect=AssertionError('durable write')):
            self.assertTrue(app.execute('Tools.Check()'))
            self.assertTrue(app.execute('Tools.Check()'))
        self.assertIsNone(context.backend._active)
        with self.assertRaises(PythonDirectUnsupported):
            app.interpreter.execute('Tools.Check()')

    def test_managed_cli_common_routines_use_the_same_read_scope(self):
        save = ('Procedure Store() Export '
                'P=Catalogs.Categories.FindByCode("01").GetObject(); '
                'P.Description="changed"; Message("ready to write"); P.Write(); EndProcedure')
        for flags in ({}, {'Global': 'true'}, SERVER):
            with self.subTest(flags=flags), TemporaryDirectory() as tmp:
                source = 'Function Check() Export\n' + BODY + '\nEndFunction\n' + save
                files = module_files([('Tools', source, flags)])
                config = import_configuration(files, numbering_policy='decimal_v1',
                                              module_runtime=MODULE_RUNTIME)
                path = Path(tmp) / 'app.sqlite'
                with SQLiteDBContext.create(path, config) as db, closing(Interpreter(database_context=db)) as seed:
                    seed.execute('C=Catalogs.Categories.CreateItem(); C.Code="01"; '
                                 'C.Description="target"; C.Write();')
                prefix = '' if flags.get('Global') == 'true' else 'Tools.'
                base = [sys.executable, '-m', 'yadinassi', '--f', str(path),
                        '--module-runtime', MODULE_RUNTIME, '-c']
                read = subprocess.run([*base, 'Message(' + prefix + 'Check());'],
                                      capture_output=True, encoding='utf-8', timeout=15)
                self.assertEqual((read.returncode, read.stdout.strip(), read.stderr), (0, 'Да', ''))
                write = subprocess.run([*base, prefix + 'Store();'],
                                       capture_output=True, encoding='utf-8', timeout=15)
                self.assertNotEqual(write.returncode, 0)
                self.assertEqual(write.stdout.strip(), 'ready to write')
                self.assertIn('database receiver', write.stderr)
                with SQLiteDBContext(path) as reopened, closing(Interpreter(database_context=reopened)) as fresh:
                    self.assertEqual(fresh.execute('Catalogs.Categories.FindByCode("01").Description'),
                                     'target')
                    self.assertEqual(reopened.backend.export_configuration(), files)

    def test_client_common_routine_reads_without_transaction_authority(self):
        app, context = self.make(
            'C=Catalogs.Categories; R=C.FindByCode("01"); '
            'Q=New Query("SELECT Ref FROM Catalog.Categories WHERE Ref=&Target"); '
            'Q.SetParameter("Target", R); S=Q.Execute().Select(); '
            'Return S.Next() And S.Ref=R And C.EmptyRef().IsEmpty();')
        with patch.object(context.backend, 'begin_write', side_effect=AssertionError('durable write')):
            self.assertTrue(app.execute('Tools.Check()'))
        self.assertIsNone(context.backend._active)

        app, context = self.make(
            'C=Catalogs.Categories; R=C.FindByCode("01"); '
            'P=R.GetObject(); P.Description="changed"; P.Write(); Return True;')
        with patch.object(context.backend, 'begin_write', side_effect=AssertionError('durable write')):
            with self.assertRaises(BoundaryViolation):
                app.execute('Tools.Check()')
        self.assertIsNone(context.backend._active)
        seed = Interpreter(database_context=context)
        self.addCleanup(seed.close)
        self.assertEqual(seed.execute('Catalogs.Categories.FindByCode("01").Description'), 'target')

    def test_query_handle_cannot_leave_the_command(self):
        app, context = self.make('Return New Запрос;')
        with self.assertRaises(BoundaryViolation):
            app.execute('Tools.Check()')
        self.assertIsNone(context.backend._active)

    def test_catalog_buffer_cannot_write_through_scoped_client_route(self):
        output = []
        app, context = self.make('P=Catalogs.Products.CreateItem();P.Code="07";'
                                 'Message(P.Code);P.Write();Return True;', output=output.append)
        with patch.object(context.backend, 'begin_write', side_effect=AssertionError('unexpected write')), \
             self.assertRaises(BoundaryViolation):
            app.execute('Tools.Check()')
        self.assertEqual(output, ['07'])
        self.assertIsNone(context.backend._active)
        with closing(Interpreter(database_context=context)) as fresh:
            self.assertTrue(fresh.execute('Catalogs.Products.FindByCode("07").IsEmpty()'))

    def test_query_factory_requires_the_actual_common_module_owner(self):
        app, context = self.make('Q=New Query;Return True;')
        owner = app._modules['tools','client'].interpreter
        parent_factory = app.interpreter.types['query']
        with patch.dict(owner.types,query=parent_factory), \
             self.assertRaisesRegex(BoundaryViolation,'requires owning binding'):
            app.execute('Tools.Check()')
        self.assertIsNone(context.backend._active)

    def test_catalog_type_and_enumeration_type_keep_their_owners(self):
        app, _ = self.make(
            'R=Catalogs.Categories.EmptyRef();'
            'Return TypeOf(R)=Type("CatalogRef.Categories") And '
            'TypeOf(Enums.Status.Active)=Type("EnumRef.Status") And '
            'Metadata.FindByType(TypeOf(R)).Name="Categories" And '
            'Metadata.FindByType(TypeOf(Enums.Status.Active)).Name="Status";',
            with_enums=True)
        self.assertTrue(app.execute('Tools.Check()'))
