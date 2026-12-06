"""Flat catalog deletion marks: logical SQLite behavior, not native parity."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlite_catalog_fixture import configuration_files
from test_catalog_commit_cleanup_recovery import FaultConnection
from yadinassi import Interpreter
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.types.errors import BSLRuntimeError


class CatalogDeletionMarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'owned.sqlite'
        self.context = SQLiteDBContext.create(self.path, import_configuration(configuration_files()))
        self.out = []
        self.vm = Interpreter(database_context=self.context, output=self.out.append)
        self.vm.execute('P=Catalogs.Products.CreateItem();P.Code="10";P.Description="original";P.Write();')

    def tearDown(self):
        self.context.close()
        self.temp.cleanup()

    def test_assignment_is_detached_until_write_and_reopens(self):
        self.vm.execute('''O=P.Ref.GetObject();O.DeletionMark=True;
Message(O.DeletionMark);Message(P.Ref.DeletionMark);O.Write();Message(P.Ref.DeletionMark);''')
        self.assertEqual(self.out, ['Да', 'Нет', 'Да'])
        self.context.close()
        self.context = SQLiteDBContext(self.path)
        vm = Interpreter(database_context=self.context)
        self.assertTrue(vm.execute('Catalogs.Products.FindByCode("10").DeletionMark'))

    def test_assignment_writes_dirty_values_and_toggles_mark(self):
        self.vm.execute('''O=P.Ref.GetObject();O.Description="changed";O.DeletionMark=True;O.Write();
Message(P.Ref.Description);Message(P.Ref.DeletionMark);O.ПометкаУдаления=Ложь;O.Write();
Message(P.Ref.DeletionMark);''')
        self.assertEqual(self.out, ['changed', 'Да', 'Нет'])

    def test_new_object_assignment_and_method_refusal(self):
        self.vm.execute('''N=Catalogs.Products.CreateItem();N.Code="20";N.ПометкаУдаления=Истина;N.Write();
Message(N.IsNew());Message(N.Ref.DeletionMark);''')
        self.assertEqual(self.out, ['Нет', 'Да'])
        for expr in ('P.Ref.GetObject()', 'Catalogs.Products.CreateItem()'):
            obj = self.vm.execute(expr)
            was_new = obj.is_new()
            obj.set_member('Description', 'dirty')
            obj.set_member('DeletionMark', True)
            for name in ('SetDeletionMark', 'УстановитьПометкуУдаления'):
                with self.subTest(expr=expr, name=name), self.assertRaises(ValueError):
                    obj.get_member(name)
                self.assertEqual(obj.get_member('Description'), 'dirty')
                self.assertTrue(obj.get_member('DeletionMark'))
                self.assertEqual(obj.is_new(), was_new)
                if was_new: self.assertTrue(obj.get_member('Ref').is_empty())
        self.assertFalse(self.vm.execute('P.Ref.DeletionMark'))
        self.assertEqual(self.vm.execute('P.Ref.Description'), 'original')

    def test_query_and_selection_observe_mark_without_filtering(self):
        self.vm.execute('''P.DeletionMark=True;P.Write();S=Catalogs.Products.Select();S.Next();Message(S.DeletionMark);
Q=New Query("SELECT Code FROM Catalog.Products WHERE DeletionMark=TRUE");R=Q.Execute().Select();
Message(R.Next());Message(R.Code);Message(R.Next());''')
        self.assertEqual(self.out, ['Да', 'Да', '10', 'Нет'])

    def test_non_boolean_rejected_without_mutation(self):
        obj = self.vm.execute('P.Ref.GetObject()')
        for value in (None, 1, 'true'):
            with self.subTest(value=value):
                with self.assertRaises(TypeError): obj.set_member('DeletionMark', value)
                self.assertFalse(obj.get_member('DeletionMark'))
        self.assertFalse(self.vm.execute('P.Ref.DeletionMark'))

    def test_stale_mark_conflict_preserves_detached_buffer(self):
        stale = self.vm.execute('P.Ref.GetObject()')
        self.vm.execute('O=P.Ref.GetObject();O.Description="newer";O.Write();')
        stale.set_member('DeletionMark', True)
        with self.assertRaises(BackendError) as raised:
            stale.write()
        self.assertEqual(raised.exception.code, 'conflict')
        self.assertTrue(stale.get_member('DeletionMark'))
        self.assertFalse(self.vm.execute('P.Ref.DeletionMark'))
        self.assertEqual(self.vm.execute('P.Ref.Description'), 'newer')

    def test_new_import_preserves_colliding_attribute_names(self):
        for name in ('SetDeletionMark', 'УстановитьПометкуУдаления'):
            files = configuration_files()
            files['Catalogs/Products.xml'] = files['Catalogs/Products.xml'].replace(
                b'<Name>Text</Name>', ('<Name>'+name+'</Name>').encode())
            with self.subTest(name=name):
                config = import_configuration(files)
                self.assertTrue(any(f.name == name for c in config.catalogs for f in c.fields))

    def test_colliding_attributes_remain_readable_not_callable(self):
        files = configuration_files()
        xml = files['Catalogs/Products.xml'].replace(b'<Name>Text</Name>', b'<Name>SetDeletionMark</Name>')
        xml = xml.replace(b'<Name>Amount</Name>', '<Name>УстановитьПометкуУдаления</Name>'.encode())
        files['Catalogs/Products.xml'] = xml
        imported = import_configuration(files)
        legacy_path = Path(self.temp.name) / 'legacy.sqlite'
        legacy = SQLiteDBContext.create(legacy_path, imported)
        try:
            vm = Interpreter(database_context=legacy)
            vm.execute('P=Catalogs.Products.CreateItem();P.Code="1";P.SetDeletionMark="preserved";P.УстановитьПометкуУдаления=42;P.Write();')
            legacy.close(); legacy = SQLiteDBContext(legacy_path)
            vm = Interpreter(database_context=legacy)
            self.assertEqual(vm.execute('Catalogs.Products.FindByCode("1").GetObject().setdeletionmark'), 'preserved')
            self.assertEqual(str(vm.execute('Catalogs.Products.FindByCode("1").GetObject().УСТАНОВИТЬПОМЕТКУУДАЛЕНИЯ')), '42.00')
            vm.execute('P=Catalogs.Products.FindByCode("1").GetObject();')
            with patch.object(legacy.backend, 'begin_write', side_effect=AssertionError('unexpected write')):
                for name in ('SetDeletionMark', 'УстановитьПометкуУдаления'):
                    with self.subTest(name=name), self.assertRaises(BSLRuntimeError):
                        vm.execute(f'P.{name}(True);')
                    self.assertFalse(vm.execute('P.DeletionMark'))
            self.assertFalse(vm.execute('P.Ref.DeletionMark'))
        finally:
            legacy.close()

    def test_lost_commit_response_requires_fresh_object_and_cannot_replay_mark(self):
        obj = self.vm.execute('P.Ref.GetObject()')
        backend = self.context.backend
        begin_write = backend.begin_write
        def lost_response(operation):
            view = begin_write(operation)
            view._connection = FaultConnection(view._connection, commit_fault='after')
            return view
        obj.set_member('DeletionMark', True)
        with patch.object(backend, 'begin_write', lost_response), self.assertRaisesRegex(BackendError, 'uncertain_commit'):
            obj.write()
        with self.assertRaisesRegex(BackendError, 'uncertain_commit'):
            obj.set_member('DeletionMark', False)
        with patch.object(backend, 'begin_write') as begin:
            with self.assertRaisesRegex(BackendError, 'uncertain_commit'):
                obj.write()
            begin.assert_not_called()
        self.assertTrue(self.vm.execute('P.Ref.DeletionMark'))
        self.vm.execute('Fresh=P.Ref.GetObject(); Fresh.DeletionMark=False; Fresh.Write();')
        self.assertFalse(self.vm.execute('P.Ref.DeletionMark'))


if __name__ == '__main__':
    unittest.main()
