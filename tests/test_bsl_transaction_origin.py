"""Origin-bound transaction admission across configured common-module calls."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from configuration_runtime_fixture import module_files, SERVER
from yadinassi.configuration.configuration_modules import MODULE_RUNTIME
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.configuration.configuration_runtime import ConfigurationApplication
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.sqlite.sqlite_migration_plan import prepare, apply
from yadinassi.types.errors import BSLError


class TransactionOriginTests(unittest.TestCase):
    def app(self, *, global_tools=False, inline_server=False):
        source = 'Procedure Start() Export BeginTransaction(); CommitTransaction(); EndProcedure'
        alias = 'Procedure AliasStart() Export НачатьТранзакцию(); ОтменитьТранзакцию(); EndProcedure'
        flags = {'Server': 'true', 'Global': 'true' if global_tools else 'false'}
        target = 'Start()' if global_tools else 'Tools.Start()'
        modules = [('Tools', source + '\n' + alias, flags),
                   ('Gateway', 'Procedure Go() Export ' + target + '; EndProcedure', SERVER),
                   ('Middle', 'Procedure Go() Export Gateway.Go(); EndProcedure', SERVER)]
        program = ('&AtServer\nProcedure Direct() ' + target + '; EndProcedure\n'
                   '&AtServerNoContext\nProcedure Stateless() ' + target + '; EndProcedure\n')
        config = import_configuration(module_files(modules), module_runtime=MODULE_RUNTIME)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'origin.sqlite'
        context = SQLiteDBContext.create(path, config); context.close()
        apply(path, prepare(path, maintenance=True), maintenance=True)
        context = SQLiteDBContext(path); self.addCleanup(context.close)
        app = ConfigurationApplication(config, database_context=context, output=lambda x: None)
        self.addCleanup(app.close, force=True)
        app.start()
        if inline_server:
            app.execute(program)
        return app, context.backend

    def refused(self, command, *, global_tools=False, inline_server=True):
        app, backend = self.app(global_tools=global_tools, inline_server=inline_server)
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            with self.assertRaises(BSLError): app.execute(command)
            begin.assert_not_called()
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
        app.execute('BeginTransaction(); RollbackTransaction();')

    def test_server_same_context_indirect_named_module(self):
        self.refused('Direct();')

    def test_server_no_context_indirect_named_module(self):
        self.refused('Stateless();')

    def test_servercall_indirect_module_chain(self):
        # The configured public call doesn't need session-local declarations.
        self.refused('Middle.Go();', inline_server=False)

    def test_server_same_context_global_export(self):
        self.refused('Direct();', global_tools=True)

    def test_server_no_context_global_export(self):
        self.refused('Stateless();', global_tools=True)

    def test_server_alias_indirect(self):
        app, backend = self.app()
        app.execute('&AtServer\nProcedure AliasGateway() Tools.AliasStart(); EndProcedure')
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            with self.assertRaises(BSLError): app.execute('AliasGateway();')
            begin.assert_not_called()

    def test_caught_failure_restores_client_admission_same_execution(self):
        app, backend = self.app(inline_server=True)
        app.execute('Try Direct(); Except EndTry; BeginTransaction(); RollbackTransaction();')
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def test_client_named_common_module_remains_allowed(self):
        app, backend = self.app()
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            app.execute('Tools.Start(); Tools.AliasStart();')
            self.assertEqual(begin.call_count, 2)
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def test_client_global_common_module_remains_allowed(self):
        app, backend = self.app(global_tools=True)
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            app.execute('Start(); AliasStart();')
            self.assertEqual(begin.call_count, 2)
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
