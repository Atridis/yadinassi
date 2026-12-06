"""One database end-to-end: original policy, inventory and explicit CLI grant."""
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import tempfile
import unittest
from yadinassi import Interpreter, cli
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.configuration.configuration_main_demo import PROFILE, import_main_demo_configuration
from yadinassi.db.catalog.catalog_object_preparation import CatalogWriteRefused, write_prepared_catalog_object
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.db.sqlite.sqlite_launch import launch_snapshot
from test_main_demo_configuration import source, ROOT

SEED='''Вид=Справочники.ВидыНоменклатуры.СоздатьЭлемент(); Вид.Наименование="Товары"; Вид.Записать();
Склад=Справочники.Склады.СоздатьЭлемент(); Склад.Наименование="Основной"; Склад.Записать();
Карточка=Справочники.Номенклатура.СоздатьЭлемент(); Карточка.Наименование="  Кабель  ";
Карточка.ВидНоменклатуры=Вид.Ссылка; Строка=Карточка.Склады.Добавить(); Строка.Склад=Склад.Ссылка;
Карточка.Записать();'''

class MainDemoRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/'main.sqlite'
        self.context=SQLiteDBContext.create_main_demo(self.path,
            import_main_demo_configuration(source(),profile=PROFILE));self.addCleanup(self.context.close)
        self.output=[];self.vm=Interpreter(database_context=self.context,output=self.output.append)
        self.addCleanup(self.vm.close)

    def test_fresh_empty_database_reopens_with_full_source(self):
        with SQLiteDBContext(self.path) as reopened:
            self.assertEqual(reopened.backend.accumulation_configuration.profile,PROFILE)
            self.assertEqual(len(reopened.backend.accumulation_configuration.catalogs),3)
        self.vm.execute('Q=New Query("SELECT COUNT(*) AS N FROM Catalog.Номенклатура");S=Q.Execute().Select();S.Next();Message(S.N);')
        self.assertEqual(self.output,['0'])

    def test_programmatic_write_cannot_skip_original_object_validation(self):
        self.vm.execute('Карточка=Справочники.Номенклатура.СоздатьЭлемент();Карточка.Наименование=" x ";')
        card=self.vm.variables['карточка']
        with self.assertRaises(CatalogWriteRefused) as refused:card.write()
        self.assertEqual(len(refused.exception.messages),3);self.assertTrue(card.is_new())

    def test_original_reference_section_trim_and_reopen(self):
        self.vm.execute(SEED+'Прочитано=Карточка.Ссылка.ПолучитьОбъект();')
        card=self.vm.variables['прочитано']
        self.assertEqual(card.get_member('наименование'),'Кабель')
        self.assertEqual(card.get_member('код'),'000000001')
        self.vm.execute('Message(Прочитано.Склады.Количество());')
        self.assertEqual(self.output,['1'])

    def test_catalog_and_document_line_positions_survive_load_and_removal(self):
        self.vm.execute(SEED + """
            For I=2 To 3 Do
                W=Catalogs.Склады.CreateItem(); W.Description="Склад " + String(I); W.Write();
                L=Карточка.Склады.Add(); L.Склад=W.Ref;
            EndDo;
            Карточка.Write();
            C=Карточка.Ref.GetObject();
            D=Documents.Receipt.CreateDocument(); D.Number="line positions"; D.Date=Date(2024,1,1);
            D.Warehouse=Склад.Ref; D.State=Enums.States.Draft;
            For I=1 To 3 Do
                L=D.Lines.Add(); L.Product=Карточка.Ref; L.Quantity=I; L.Amount=I;
                L.Unit=Enums.Units.Piece;
            EndDo;
            D.Write(); D=D.Ref.GetObject();
        """)
        for expression in ('C.Склады', 'D.Lines'):
            with self.subTest(expression=expression):
                section = self.vm.execute(expression)
                rows = tuple(section)
                self.assertEqual([r.get_member('НомерСтроки') for r in rows], [1, 2, 3])
                section.delete(rows[0])
                self.assertIs(next(iter(section)), rows[1])
                self.assertEqual([r.get_member('LineNumber') for r in section], [1, 2])
                with self.assertRaisesRegex(ValueError, 'detached'):
                    rows[0].get_member('LineNumber')
                section.delete(self.vm.execute('1'))
                self.assertEqual(section.add().get_member('LineNumber'), 2)
                section.clear()
                self.assertEqual(section.add().get_member('LineNumber'), 1)

    def test_ordinary_document_write_does_not_construct_movement_port_for_membership(self):
        from unittest.mock import patch
        self.vm.execute('W=Catalogs.Склады.CreateItem();W.Description="Warehouse";W.Write();'
                        'D=Documents.Receipt.CreateDocument();D.Date=Date(2024,1,1);'
                        'D.Number="R1";D.Warehouse=W.Ref;D.State=Enums.States.Draft;')
        with patch('yadinassi.db.sqlite.sqlite_transactions._posting_port',
                   side_effect=AssertionError('storage port is not needed for membership')):
            self.vm.execute('BeginTransaction();D.Write();RollbackTransaction();')
            self.assertTrue(self.vm.variables['d'].is_new())
            self.vm.execute('D.Write();')
        document = self.vm.variables['d']
        self.assertFalse(document.is_new())
        self.assertIs(self.context.backend.read_document_posted(document._key), False)

    def test_posted_inventory_uses_same_russian_catalogs(self):
        self.vm.execute(SEED+'''D=Documents.Receipt.CreateDocument();D.Number="r1";D.Date=Date(2024,1,1);
D.Warehouse=Склад.Ссылка;L=D.Lines.Add();L.Product=Карточка.Ссылка;L.Quantity=5;L.Amount=10;
L.Unit=Enums.Units.Piece;D.Write(DocumentWriteMode.Posting);
Q=New Query("SELECT SUM(Quantity) AS N FROM AccumulationRegister.Stock");S=Q.Execute().Select();S.Next();Message(S.N);''')
        self.assertEqual(self.output,['5'])

    def test_foreign_preparation_cannot_replace_original_handler(self):
        self.vm.execute('Карточка=Справочники.Номенклатура.СоздатьЭлемент();')
        with self.assertRaises(BackendError):write_prepared_catalog_object(
            'Процедура ПередЗаписью(Отказ) КонецПроцедуры',self.vm.variables['карточка'])

    def test_launch_snapshot_preserves_main_demo_route(self):
        snapshot=launch_snapshot(self.context.backend)
        self.assertEqual((snapshot.profile,snapshot.route),(PROFILE,'main-demo'))
        self.assertEqual(len(snapshot.files),47)

    def test_cli_creates_one_main_demo_from_canonical_xml(self):
        path=self.path.with_name('cli.sqlite');out=StringIO();err=StringIO()
        with redirect_stdout(out),redirect_stderr(err):
            code=cli.main(['--create-demo-db',str(path),'--import-xml',str(ROOT/'examples/demo')])
        self.assertEqual(code,0,err.getvalue())
        with SQLiteDBContext(path) as reopened:self.assertEqual(reopened.backend.accumulation_configuration.profile,PROFILE)

    def test_duplicate_warehouse_section_refuses_without_persisting_candidate(self):
        self.vm.execute(SEED+'Строка=Карточка.Склады.Добавить();Строка.Склад=Склад.Ссылка;')
        with self.assertRaises(CatalogWriteRefused):self.vm.variables['карточка'].write()
        self.vm.execute('Сохранено=Карточка.Ссылка.ПолучитьОбъект();Message(Сохранено.Склады.Количество());')
        self.assertEqual(self.output,['1'])

    def test_marked_warehouse_refuses_product_update(self):
        self.vm.execute(SEED+'Склад.ПометкаУдаления=Истина;Склад.Записать();Карточка.Наименование="Новый кабель";')
        with self.assertRaises(CatalogWriteRefused):self.vm.variables['карточка'].write()
        self.vm.execute('Сохранено=Карточка.Ссылка.ПолучитьОбъект();Message(Сохранено.Наименование);')
        self.assertEqual(self.output,['Кабель'])

    def test_active_transaction_cannot_bypass_preparation(self):
        from yadinassi import BSLRuntimeError
        from yadinassi.db.database_transactions import current
        self.vm.execute('Карточка=Справочники.Номенклатура.СоздатьЭлемент();')
        # Enter through the actual execution boundary, never host-only begin().
        with self.assertRaisesRegex((BackendError, BSLRuntimeError), 'write refused'):
            self.vm.execute('НачатьТранзакцию();Карточка.Записать();')
        self.assertIsNone(current(self.context.backend))
        self.assertTrue(self.vm.variables['карточка'].is_new())

    def test_original_forms_are_explicit_active_source_capabilities(self):
        backend=self.context.backend;config=backend.accumulation_configuration
        names={c.identity:c.name for c in config.catalogs}
        self.assertEqual({names[x] for x in backend.active_form_catalogs()}, {'ВидыНоменклатуры','Номенклатура'})
        for identity in backend.active_form_catalogs():
            form=backend.read_form_source(identity)
            self.assertEqual(form.identity.manifest_sha256,config.source_digest)
            self.assertEqual(form.module_source,dict(config.files)[form.module_path])
            self.assertEqual(backend.read_form_source(identity,expected=form.identity),form)

    def test_original_form_identity_cannot_cross_source_or_catalog(self):
        from dataclasses import replace
        backend=self.context.backend;identity=backend.active_form_catalogs()[0]
        form=backend.read_form_source(identity)
        with self.assertRaises(BackendError):
            backend.read_form_source(identity,expected=replace(form.identity,manifest_sha256='0'*64))
        warehouse=next(c for c in backend.accumulation_configuration.catalogs if c.name=='Склады')
        with self.assertRaises(BackendError):backend.read_form_source(warehouse.identity)
