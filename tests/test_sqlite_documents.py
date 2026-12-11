"""Owned SQLite document lifecycle; no native compatibility evidence claimed."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from yadinassi import Interpreter, BSLRuntimeError
from yadinassi.db.catalog.catalog_backend import BackendError, CatalogKey, CatalogSelection, CatalogScanRequest, TabularRow, TabularSectionRows
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.document.document_backend import DocumentDraft, DocumentKey, DocumentSelection
from yadinassi.db.document.document_types import BSLDocumentReference
from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend
from yadinassi.db.sqlite.sqlite_documents import DocumentView
from test_document_configuration_xml import document_files


class SQLiteDocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'application.sqlite'
        self.files = document_files()
        self.imported = import_configuration(self.files)
        self.context = SQLiteDBContext.create(self.path,self.imported)
        self.schema = self.imported.documents[0]
        self.lines = []
        self.vm = Interpreter(database_context=self.context,output=self.lines.append)
    def tearDown(self): self.context.close(); self.temp.cleanup()
    def execute(self,code):
        self.lines.clear(); self.vm.execute(code); return list(self.lines)
    def object(self):
        self.vm.execute('D=Documents.Orders.CreateDocument();D.Date=Date(2026,11,9,12,30,5);')
        return self.vm.execute('D')
    def sql(self,query,args=()):
        # The connection context manager ends the transaction, not the handle.
        with closing(sqlite3.connect(self.path)) as c, c:
            return c.execute(query,args).fetchall()
    def draft(self):
        s = self.schema
        values = ('hello',Decimal('12.50'),True,datetime(2026,11,9),CatalogKey(self.context.backend.database_id,s.fields[-1].target_catalog_id,uuid4()))
        return DocumentDraft(DocumentKey(self.context.backend.database_id,s.identity,uuid4()),'',datetime(2026,11,9),False,values,(),True)

    def test_large_schema_is_persisted_and_reopened(self):
        files = document_files(catalogs=False, fields=False)
        xml = files['Documents/Orders.xml'].decode()
        marker = '</ChildObjects></Document>'
        sections = ''.join(
            f'<TabularSection uuid="{uuid4()}"><Properties><Name>Extra{i:04d}</Name></Properties>'
            f'<ChildObjects><Attribute uuid="{uuid4()}"><Properties><Name>Flag</Name>'
            '<Type><v8:Type>xs:boolean</v8:Type></Type></Properties></Attribute></ChildObjects></TabularSection>'
            for i in range(680))
        files['Documents/Orders.xml'] = xml.replace(marker, sections + marker).encode()
        path = self.path.with_name('large-schema.sqlite')
        imported = import_configuration(files)
        with closing(SQLiteDBContext.create(path, imported)):
            with closing(sqlite3.connect(path)) as db:
                size, = db.execute('SELECT length(definition) FROM document_schema').fetchone()
            self.assertGreater(size, 65536)
        with closing(SQLiteDBContext(path)) as reopened:
            with closing(Interpreter(database_context=reopened)) as vm:
                result = vm.execute('D=Documents.Orders.CreateDocument();D.Date=Date(2026,11,9);R=D.Extra0679.Add();R.Flag=True;'
                                    'D.Write();D.Ref.GetObject().Extra0679.Get(0).Flag')
                self.assertIs(result, True)

    def test_sql_helper_closes_connections_after_success_and_error(self):
        real_connect = sqlite3.connect
        connections = []
        def connect(*args, **kwargs):
            connection = real_connect(*args, **kwargs)
            connections.append(connection)
            return connection
        try:
            with patch('test_sqlite_documents.sqlite3.connect', side_effect=connect):
                self.assertEqual(self.sql('SELECT 1'), [(1,)])
                self.assertEqual(self.sql('UPDATE document_sequence SET next_value=?', (2,)), [])
                self.assertEqual(self.sql('SELECT next_value FROM document_sequence'), [(2,)])
                with self.assertRaises(sqlite3.OperationalError):
                    self.sql('SELECT * FROM no_such_table')
            self.assertEqual(len(connections), 4)
            # Retain each handle so garbage collection cannot conceal a leak,
            # including on platforms that allow deleting an open database.
            for connection in connections:
                with self.assertRaisesRegex(sqlite3.ProgrammingError, 'closed'):
                    connection.execute('SELECT 1')
        finally:
            for connection in connections:
                connection.close()

    def test_document_sections_roundtrip_above_former_row_quota(self):
        self.object()
        vm = self.vm
        vm.execute_prepared(vm.prepare(
            'For I=1 To 1100 Do R=D.Lines.Add(); R.Flag=True; EndDo; '
            'D.Write(); D=D.Ref.GetObject(); C=D.Lines.Count();'))
        self.assertEqual(vm.variables['c'], Decimal(1100))
        vm.execute('D.Lines.Delete(0); D.Write(); D=D.Ref.GetObject(); C=D.Lines.Count();')
        self.assertEqual(vm.variables['c'], Decimal(1099))
        self.assertEqual(vm.execute('D.Lines.Get(1098).Flag'), True)

    def test_direct_plain_document_write_keeps_omission_and_owner(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        document = self.object()
        backend = self.context.backend
        vm = self.vm
        with patch.object(backend, 'begin_document_write', wraps=backend.begin_document_write) as begin:
            with self.assertRaises(BSLRuntimeError):
                vm.execute('D.Write(Undefined);')
            begin.assert_not_called()

        self.assertTrue(document.is_new())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'), [(0,)])
        vm.execute_prepared(vm.prepare('D.Записать();'))
        self.assertFalse(document.is_new())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'), [(1,)])
        reference = vm.execute('D.Ref')
        with patch.object(backend, 'begin_document_read', wraps=backend.begin_document_read) as begin:
            self.assertFalse(vm.execute('D.Ссылка.Пустая()'))
            self.assertEqual(vm.execute('D.Ref.UUID()'), reference.unique_identifier())
            begin.assert_not_called()
        read = vm.execute_prepared(vm.prepare('D.Ссылка.ПолучитьОбъект()'))
        self.assertEqual(read._key, document._key)

        other = Interpreter(database_context=self.context)
        self.addCleanup(other.close)
        other.set_variable('doc', document)
        with patch.object(backend, 'begin_document_write', wraps=backend.begin_document_write) as begin:
            with self.assertRaisesRegex(BoundaryViolation, 'foreign database receiver'):
                other.execute('Doc.Write();')
            begin.assert_not_called()
        other.set_variable('item', reference)
        vm.set_variable('forged', replace(
            reference, get_object=lambda ref: self.fail('unissued document reader ran')))
        for caller, source in ((other, 'Item.GetObject()'), (vm, 'Forged.GetObject()'),
                               (other, 'Item.IsEmpty()'), (vm, 'Forged.UUID()')):
            with self.subTest(source=source), self.assertRaisesRegex(BoundaryViolation, 'foreign database receiver'):
                caller.execute(source)

    def test_standalone_reference_reads_keep_owning_catalog_and_document(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        self.vm.execute(
            'C=Catalogs.Categories.CreateItem(); C.Description="Customer"; C.Write(); '
            'D=Documents.Orders.CreateDocument(); D.Text="Order"; D.Write(); '
            'CRef=C.Ref; DRef=D.Ref;'
        )
        for source, expected in (('CRef.Наименование', 'Customer'), ('DRef.Text', 'Order')):
            with self.subTest(source=source):
                self.assertEqual(self.vm.execute(source), expected)
                self.assertEqual(self.vm.execute_prepared(self.vm.prepare(source)), expected)
        self.assertIs(self.vm.execute('DRef.Ref'), self.vm.variables['dref'])

        foreign = Interpreter(database_context=self.context)
        self.addCleanup(foreign.close)
        for key, field in (('cref', 'Description'), ('dref', 'Text')):
            foreign.set_variable('value', self.vm.variables[key])
            with self.subTest(foreign=key), self.assertRaises(BoundaryViolation):
                foreign.execute('Value.' + field)
            with self.subTest(readonly=key), self.assertRaises(BSLRuntimeError):
                self.vm.execute(key + '.' + field + '="wrong";')

    def test_large_document_bundle_write_read_count_reopen(self):
        import re

        files = document_files(catalogs=False, fields=False)
        path = Path(self.temp.name) / 'wide.sqlite'
        attributes = ''.join(
            f'<Attribute uuid="{uuid4()}"><Properties><Name>Text{i}</Name><Type>'
            '<v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>4096</v8:Length>'
            '<v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers>'
            '</Type></Properties></Attribute>'
            for i in range(17)
        ).encode()
        files['Documents/Orders.xml'] = re.sub(rb'<Attribute .*?</Attribute>', attributes,
                                              files['Documents/Orders.xml'])
        config = import_configuration(files)
        self.assertFalse(config.activation_issues)
        schema, = config.documents
        contents = tuple('x' * 4096 for _ in schema.tabular_sections[0].fields)
        rows = tuple(TabularRow(uuid4(), contents) for _ in range(17))
        self.assertGreater(len(rows) * sum(map(len, contents)), 1024 * 1024)
        parts = (TabularSectionRows(schema.tabular_sections[0].identity, rows),)
        with closing(SQLiteDBContext.create(path, config)) as context:
            key = DocumentKey(context.backend.database_id, schema.identity, uuid4())
            draft = DocumentDraft(key, '', datetime(2026, 11, 9), False, (), parts, True)
            with closing(context.backend.begin_document_write(uuid4())) as view:
                view.create(draft)
                view.commit()
        with closing(SQLiteDBContext(path)) as context:
            with closing(Interpreter(database_context=context)) as vm:
                self.assertEqual(vm.execute(
                    'Q = New Query("SELECT COUNT(*) AS N FROM Document.Orders.Lines"); '
                    'Q.Execute().Unload()[0].N'), len(rows))
            with closing(context.backend.begin_document_read()) as view:
                self.assertEqual(view.read_document(key).tabular_sections, parts)

    def test_document_preflight_checks_count_and_header_in_one_scan(self):
        self.vm.execute('D=Documents.Orders.CreateDocument();D.Date=Date(2026,11,9);D.Write();')
        backend = self.context.backend
        with closing(backend.begin_document_write(uuid4())) as view:
            statements = []
            view._connection.set_trace_callback(statements.append)
            try:
                self.assertEqual(view._preflight(self.schema), 1)
            finally:
                view._connection.set_trace_callback(None)
            header = [sql for sql in statements if 'FROM document_record WHERE document_id=' in sql]
            self.assertEqual(len(header), 1)
        self.sql("UPDATE document_record SET date='short'")
        with closing(backend.begin_document_write(uuid4())) as view:
            with self.assertRaisesRegex(BackendError, 'integrity'):
                view._preflight(self.schema)

    def test_bsl_create_read_update_reopen_with_catalog_reference(self):
        result = self.execute('''C=Catalogs.Categories.CreateItem();C.Code="C";C.Description="Customer";C.Write();
D=Documents.Orders.CreateDocument();Message(D.IsNew());Message(D.Ref.IsEmpty());D.Date=Date(2026,11,9,12,30,5);
D.Text="original";D.Amount=12.345;D.Active=True;D.Stamp=Date(2024,2,29);D.Category=C.Ref;
R=D.Lines.Add();R.Flag=True;D.Write();Message(D.Number);Message(D.IsNew());Message(D.Posted);
O=Documents.Orders.FindByNumber(D.Number).GetObject();Message(O.Category.Description);Message(O.Amount);
Message(O.Lines.Get(0).Flag);O.Text="changed";O.DeletionMark=True;O.Write();Message(D.Ref.Text);''')
        self.assertEqual(result,['Да','Да','000000001','Нет','Нет','Customer','12,35','Да','changed'])
        self.context.close(); self.context = SQLiteDBContext(self.path)
        vm = Interpreter(database_context=self.context)
        self.assertEqual(vm.execute('Documents.Orders.FindByNumber("000000001").Text'),'changed')
        self.assertTrue(vm.execute('Documents.Orders.FindByNumber("000000001").DeletionMark'))
        self.assertEqual(self.context.backend.export_configuration(),self.files)

    def test_local_types_metadata_and_no_native_presentation_or_codec(self):
        self.assertEqual(self.execute('''D=Documents.Orders.CreateDocument();
Message(TypeOf(D)=Type("DocumentObject.Orders"));Message(TypeOf(D.Ref)=Type("ДокументСсылка.Orders"));
Message(TypeOf(Documents.Orders)=Type("DocumentManager.Orders"));
Message(TypeOf(D.Lines)=Type("DocumentTabularSection.Orders.Lines"));
R=D.Lines.Add();Message(TypeOf(R)=Type("DocumentTabularSectionRow.Orders.Lines"));
Message(D.Metadata().FullName());Message(Metadata.Documents.Count());'''),['Да']*5+['Документ.Orders','1'])
        for expression in ('String(D)','String(Type("DocumentObject.Orders"))',
                           'String(Type("DocumentTabularSection.Orders.Lines"))','ValueToStringInternal(D)','ValueToStringInternal(D.Ref)','ValueToStringInternal(Type("DocumentTabularSection.Orders.Lines"))',
                           'ValueToStringInternal(Type("DocumentTabularSectionRow.Orders.Lines"))','New("DocumentObject.Orders")'):
            with self.subTest(expression=expression),self.assertRaises(BSLRuntimeError): self.vm.execute(expression)

    def test_catalog_document_namespace_isolation_and_document_query(self):
        view = self.context.backend.begin_read()
        try:
            self.assertNotIn(self.schema.identity,{s.identity for s in view.catalogs()})
            for call in (lambda:view.catalog_schema(self.schema.identity),
                         lambda:view.read_catalog(CatalogKey(view.database_id,self.schema.identity,uuid4())),
                         lambda:view.select_catalog(self.schema.identity,CatalogSelection()),
                         lambda:view.scan_catalog(self.schema.identity,CatalogScanRequest())):
                with self.assertRaises(BackendError): call()
        finally: view.close()
        for code in ('Catalogs.Orders','Metadata.Catalogs.Orders','Type("CatalogRef.Orders")',
                     'Q=New Query("SELECT Ref FROM Catalog.Orders");Q.Execute();'):
            with self.subTest(code=code),self.assertRaises(BSLRuntimeError): self.vm.execute(code)
        self.assertEqual(self.vm.execute('Q=New Query("SELECT Ref FROM Document.Orders");Q.Execute().IsEmpty();'), True)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM catalog_schema')[0][0],2)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_schema')[0][0],1)

    def test_document_only_database_and_old_catalog_format_unchanged(self):
        files = document_files(catalogs=False,fields=False)
        db = SQLiteDBContext.create(Path(self.temp.name)/'only.sqlite',import_configuration(files))
        try:
            vm = Interpreter(database_context=db)
            vm.execute('O=Documents.Orders.CreateDocument();O.Write();')
            self.assertEqual(vm.execute('O.Number'),'000000001')
            self.assertEqual(vm.execute('Metadata.Catalogs.Count()'),Decimal(0))
        finally: db.close()
        from sqlite_catalog_fixture import configuration_files
        db = SQLiteCatalogBackend.create(Path(self.temp.name)/'catalog.sqlite',import_configuration(configuration_files()))
        try:
            self.assertEqual(db.storage_version,2)
            self.assertFalse(db.capabilities().document_read)
            with self.assertRaises(BackendError): db.begin_document_read()
        finally: db.close()

    def test_no_implicit_creation_or_old_format_upgrade(self):
        missing = Path(self.temp.name)/'missing.sqlite'
        with self.assertRaises(BackendError): SQLiteCatalogBackend(missing)
        self.assertFalse(missing.exists())
        self.assertEqual(self.context.backend.storage_version,7)
        self.assertEqual(self.sql('PRAGMA user_version'),[(7,)])

    def test_readonly_document_reads_but_creation_and_write_rejected(self):
        obj = self.object(); obj.write()
        self.context.close(); self.context._backend = SQLiteCatalogBackend(self.path,read_only=True)
        self.vm = Interpreter(database_context=self.context)
        self.assertEqual(self.vm.execute('Documents.Orders.FindByNumber("000000001").Number'),'000000001')
        for code in ('Documents.Orders.CreateDocument()', 'O=Documents.Orders.FindByNumber("000000001").GetObject();O.Write();'):
            with self.assertRaises(BSLRuntimeError): self.vm.execute(code)
        with self.assertRaises(BackendError): self.context.backend.begin_document_write(uuid4())
        self.assertIsNone(self.context.backend._active)

    def test_stale_update_and_duplicate_number_preserve_buffers(self):
        result = self.execute('''D=Documents.Orders.CreateDocument();D.Write();A=D.Ref.GetObject();B=D.Ref.GetObject();
A.Text="first";A.Write();B.Text="stale";Try B.Write();Except Message("conflict");EndTry;
Message(B.Text);Message(D.Ref.Text);N=Documents.Orders.CreateDocument();N.Number=D.Number;
Try N.Write();Except Message("duplicate");EndTry;Message(N.IsNew());Message(N.Ref.IsEmpty());''')
        self.assertEqual(result,['conflict','stale','first','duplicate','Да','Да'])

    def test_sections_detach_iteration_indices_and_atomic_owner_write(self):
        result = self.execute('''D=Documents.Orders.CreateDocument();A=D.Lines.Add();A["Flag"]=True;B=D.Lines.Add();
Message(A.LineNumber);Message(B.LineNumber);N=0;For Each R In D.Lines Do N=N+1;EndDo;Message(N);
D.Lines.Delete(A);Message(B.LineNumber);Try Message(A.Flag);Except Message("detached");EndTry;
D.Write();O=D.Ref.GetObject();Message(O.Lines.Count());O.Lines.Clear();O.Write();Message(D.Ref.GetObject().Lines.Count());''')
        self.assertEqual(result,['1','2','2','1','detached','1','0'])

    def test_document_section_payload_delta_binds_one_row(self):
        from yadinassi.db.sqlite.sqlite_document_layout import section_table
        self.vm.execute('D=Documents.Orders.CreateDocument();'
                        'For I=1 To 200 Do D.Lines.Add(); EndDo; D.Write();')
        doc = self.vm.execute('D')
        old = doc._manager._read(doc._key.record_id)
        table = section_table(self.schema,self.schema.tabular_sections[0])
        backend = self.context.backend
        connect = backend._connect
        trace = []
        def traced_connect(**kwargs):
            connection = connect(**kwargs)
            connection.set_trace_callback(trace.append)
            return connection
        with patch.object(backend,'_connect',side_effect=traced_connect):
            self.vm.execute('D.Lines[31].Flag=True;D.Write();')
        mutations = [sql for sql in trace if table in sql and sql.startswith(('INSERT','UPDATE','DELETE'))]
        self.assertEqual(len(mutations),1)
        self.assertIn('DO UPDATE SET',mutations[0])
        self.assertIn(str(old.tabular_sections[0].rows[31].identity),mutations[0])
        self.assertNotIn(str(old.tabular_sections[0].rows[30].identity),mutations[0])
        new = doc._manager._read(doc._key.record_id)
        rows = old.tabular_sections[0].rows
        expected = (*rows[:31],replace(rows[31],values=(True,)),*rows[32:])
        self.assertEqual(new.tabular_sections[0].rows,expected)
        self.assertNotEqual(old.revision,new.revision)

    def test_document_part_reorder_keeps_uuid_and_position(self):
        self.vm.execute('D=Documents.Orders.CreateDocument();'
                        'D.Lines.Add().Flag=True;D.Lines.Add();D.Lines.Add().Flag=True;D.Write();')
        doc = self.vm.execute('D')
        manager = doc._manager
        card = manager._read(doc._key.record_id)
        old = card.tabular_sections[0]
        first, second, _ = old.rows
        added = TabularRow(uuid4(),(False,))
        desired = (TabularSectionRows(old.section_id,(second,added,first)),)
        draft = DocumentDraft(card.key,card.number,card.date,card.deletion_mark,card.values,desired)
        tx = self.context.backend.begin_document_write(uuid4())
        try:
            tx.update(draft,card.revision)
            outcome = tx.commit()
        finally:
            tx.close()
        current = manager._read(doc._key.record_id)
        self.assertEqual(current.tabular_sections,desired)
        self.assertEqual(current.revision,outcome.revision)
        tx = self.context.backend.begin_document_write(uuid4())
        try:
            with self.assertRaisesRegex(BackendError,'conflict'): tx.update(draft,card.revision)
        finally:
            tx.close()
        self.assertEqual(manager._read(doc._key.record_id),current)

    def test_section_and_owner_changes_roll_back_together(self):
        obj = self.object(); obj.get_member('Lines').add().set_member('Flag',True); obj.write()
        from sqlite_document_physical_fixture import table_snapshot
        with closing(sqlite3.connect(self.path)) as connection:
            before = table_snapshot(connection,self.schema)
        obj.set_member('Text','uncommitted');obj.get_member('Lines').clear()
        tx = self.context.backend.begin_document_write(uuid4())
        try:
            original = tx._preflight
            def fail_after_write(schema):
                revision, = tx._connection.execute(
                    'SELECT revision FROM document_record WHERE document_id=? AND record_id=?',
                    (str(obj._key.document_id),str(obj._key.record_id))).fetchone()
                if revision != int(obj._revision.token): raise BackendError('storage_error')
                return original(schema)
            with patch.object(tx,'_preflight',side_effect=fail_after_write):
                with self.assertRaisesRegex(BackendError, 'storage_error'): tx.update(replace(self.draft(),key=obj._key,number=obj.get_member('Number'),values=('uncommitted',Decimal(0),False,datetime(1,1,1),obj._manager._stored(self.schema.fields[-1],obj.get_member('Category'))),tabular_sections=(),auto_number=False),obj._revision)
            # Verify rollback at the operation's savepoint before ending this writer.
            current = table_snapshot(tx._connection,self.schema)
            self.assertEqual(current,before)
        finally: tx.rollback()
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(table_snapshot(connection,self.schema),before)
        tx = self.context.backend.begin_document_write(uuid4())
        try:
            card = tx.read_document(obj._key)
            draft = DocumentDraft(replace(card.key,record_id=uuid4()),'',card.date,False,card.values,(),True)
            with patch('yadinassi.db.sqlite.sqlite_documents.DocumentWriteOutcome',side_effect=MemoryError),self.assertRaises(MemoryError): tx.create(draft)
            self.assertIsNone(tx.read_document(draft.key))
            tx.create(replace(draft,key=replace(draft.key,record_id=uuid4())))
            outcome = tx.commit()
            self.assertEqual(outcome.number,'000000002')
        finally: tx.close()
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(2,)])

    def test_lost_commit_acknowledgement_never_replays_and_cleanup_is_separate(self):
        from test_catalog_commit_cleanup_recovery import FaultConnection
        faults = ({'commit_fault':'after'}, {'close_fault':'after','close_count':1},
                  {'close_fault':'before','close_count':100}, {'commit_fault':'interrupt'},
                  {'commit_fault':'memory'})
        for index,fault in enumerate(faults,1):
            with self.subTest(fault=fault):
                obj = self.object(); section = obj.get_member('Lines')
                section.add().set_member('Flag',True)
                backend = self.context.backend; original = backend.begin_document_write
                captured = []
                def begin(operation):
                    tx = original(operation)
                    tx._view._connection = FaultConnection(tx._view._connection,**fault)
                    captured.append(tx)
                    return tx
                expected = (KeyboardInterrupt if fault.get('commit_fault') == 'interrupt' else
                            MemoryError if fault.get('commit_fault') == 'memory' else BackendError)
                with patch.object(backend,'begin_document_write',side_effect=begin),self.assertRaises(expected): obj.write()
                if fault.get('commit_fault'):
                    self.assertTrue(obj.is_new())
                    with self.assertRaisesRegex(BackendError,'uncertain_commit'): obj.set_member('Text','different')
                    with self.assertRaisesRegex(BackendError,'uncertain_commit'): section.add()
                    with patch.object(backend,'begin_document_write') as retry:
                        with self.assertRaisesRegex(BackendError,'uncertain_commit'): obj.write()
                        retry.assert_not_called()
                else:
                    self.assertFalse(obj.is_new())
                    self.assertEqual(obj.get_member('Number'),str(index).zfill(9))
                if fault.get('close_count') == 100:
                    self.assertIs(backend._active,captured[0]._view)
                    with self.assertRaisesRegex(BackendError,'closed'): captured[0].documents()
                    with self.assertRaisesRegex(BackendError,'busy'): backend.begin_document_read()
                    captured[0]._view._connection.close_count = 0
                    captured[0].close()
                self.assertIsNone(backend._active)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(len(faults),)])
        self.assertEqual(self.sql("SELECT name FROM sqlite_schema WHERE type='table' AND name='document_commit_receipt'"),[])

    def test_uncertain_uncommitted_response_refuses_same_frozen_intent(self):
        obj = self.object()
        def fail_before_commit(tx): tx.close(); raise BackendError('uncertain_commit')
        with patch.object(DocumentView,'_confirm_commit',fail_before_commit),self.assertRaises(BackendError): obj.write()
        self.assertTrue(obj.is_new());self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(0,)])
        with self.assertRaisesRegex(BackendError,'uncertain_commit'): obj.write()
        fresh = self.object();fresh.write()
        self.assertEqual(fresh.get_member('Number'),'000000001')

    def test_explicit_number_collision_skipped_and_rollback_does_not_consume(self):
        self.execute('D=Documents.Orders.CreateDocument();D.Number="000000001";D.Write();N=Documents.Orders.CreateDocument();N.Write();')
        self.assertEqual(self.vm.execute('N.Number'),'000000002')
        obj = self.object()
        with patch.object(DocumentView,'_confirm_commit',new=lambda tx:(tx.close(),(_ for _ in ()).throw(BackendError('uncertain_commit')))[1]),self.assertRaises(BackendError): obj.write()
        self.assertEqual(self.sql('SELECT next_value FROM document_sequence'),[(3,)])
        with self.assertRaisesRegex(BackendError,'uncertain_commit'): obj.write()
        fresh = self.object();fresh.write()
        self.assertEqual(fresh.get_member('Number'),'000000003')

    def test_select_order_bounds_snapshot_and_get_object(self):
        self.execute('A=Documents.Orders.CreateDocument();A.Date=Date(2026,11,10);A.Write();B=Documents.Orders.CreateDocument();B.Date=Date(2026,11,9);B.Write();S=Documents.Orders.Select();B.Text="later";B.Write();')
        self.assertEqual(self.execute('While S.Next() Do Message(S.Number);Message(S.GetObject().Text);EndDo;Message(S.Next());'),['000000002','','000000001','','Нет'])
        self.assertEqual(self.execute('S=Документы.Orders.Выбрать(Дата(2026,11,10),Дата(2026,11,10));While S.Следующий() Do Message(S.Номер);EndDo;'),['000000001'])
        view = self.context.backend.begin_document_read()
        try:
            with self.assertRaises(BackendError): view.select_documents(self.schema.identity,DocumentSelection(limit=1))
        finally: view.close()

    def test_find_missing_empty_and_custom_reference_identity(self):
        self.assertTrue(self.vm.execute('Documents.Orders.FindByNumber("absent").IsEmpty()'))
        self.assertEqual(self.vm.execute('Documents.Orders.EmptyRef().Date').ticks,0)
        self.assertIsNone(self.vm.execute('Documents.Orders.EmptyRef().GetObject()'))
        identity = str(uuid4())
        self.execute(f'R=Documents.Orders.GetRef(New UUID("{identity}"));D=Documents.Orders.CreateDocument();D.SetNewObjectRef(R);D.Write();')
        self.assertEqual(str(self.vm.execute('D.Ref.UUID()')),identity)
        self.assertEqual(self.vm.execute('D.Ref'),self.vm.execute('R'))

    def test_snapshot_type_and_cross_snapshot_reference_isolation(self):
        first = self.vm.execute('Documents.Orders.EmptyRef()')
        other = Interpreter(database_context=self.context)
        second = other.execute('Documents.Orders.EmptyRef()')
        self.assertNotEqual(first,second)
        with self.assertRaises(TypeError): self.object().set_new_object_ref(second)
        other.execute('C=Catalogs.Categories.CreateItem();C.Code="C";C.Write();')
        with self.assertRaises(TypeError): self.object().set_member('Category',other.execute('C.Ref'))

    def test_posting_and_unsupported_document_refs_are_explicit(self):
        self.object()
        for code in ('D.Posted=True','D.Write(True)','D.Post()','D.RegisterRecords','D.Category=D.Ref'):
            with self.subTest(code=code),self.assertRaises(BSLRuntimeError): self.vm.execute(code)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(0,)])

    def test_closed_database_and_busy_document_view_cleanup(self):
        view = self.context.backend.begin_document_read()
        try:
            with self.assertRaises(BackendError): self.context.backend.begin_read()
            with self.assertRaises(BackendError): self.context.backend.begin_document_write(uuid4())
        finally: view.close()
        self.assertIsNone(self.context.backend._active)
        self.context.close()
        with self.assertRaises(BackendError): view.documents()
        with self.assertRaises(BackendError): self.context.backend.begin_document_read()

    def test_document_metadata_row_changes_rejected_without_schema_version_change(self):
        old = self.sql('PRAGMA schema_version')
        self.sql('UPDATE document_schema SET name=?',('Changed',))
        self.assertEqual(self.sql('PRAGMA schema_version'),old)
        with self.assertRaises(BackendError): self.context.backend.begin_document_read()
        self.assertIsNone(self.context.backend._active)

    def test_unexpected_ddl_or_document_registry_corruption_rejected(self):
        self.context.close();self.sql('CREATE TABLE unexpected(value TEXT)')
        with self.assertRaises(BackendError): SQLiteCatalogBackend(self.path)

    def test_invalid_persisted_scalar_and_sections_never_coerced(self):
        from yadinassi.db.sqlite.sqlite_document_layout import data_table, section_table
        from yadinassi.db.sqlite.sqlite_typed_rows import attribute_column
        obj = self.object(); obj.get_member('Lines').add(); obj.write()
        data = data_table(self.schema); text = attribute_column(self.schema.fields[0])
        part = section_table(self.schema,self.schema.tabular_sections[0])
        cases = (
            (f'UPDATE "{data}" SET "{text}"=?', (b'not text',),
             f'UPDATE "{data}" SET "{text}"=?', ('',)),
            (f'UPDATE "{part}" SET row_number=2',(), f'UPDATE "{part}" SET row_number=1',()),
            ("UPDATE document_record SET date='20260230000000'",(),
             "UPDATE document_record SET date='20261109123005'",()),
            ("UPDATE document_record SET number=''",(),
             "UPDATE document_record SET number='000000001'",()),
        )
        for corrupt,args,restore,original in cases:
            self.sql(corrupt,args)
            with self.assertRaises(BackendError): obj._manager._read(obj._key.record_id)
            self.sql(restore,original)

    def test_reference_existence_and_foreign_database_rejected(self):
        draft = self.draft();tx = self.context.backend.begin_document_write(uuid4())
        try:
            with self.assertRaises(BackendError): tx.create(draft)
        finally: tx.close()
        draft = replace(draft,key=replace(draft.key,database_id=uuid4()))
        tx = self.context.backend.begin_document_write(uuid4())
        try:
            with self.assertRaises(BackendError): tx.create(draft)
        finally: tx.close()
        self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(0,)])

    def test_normalized_numbers_and_scalar_qualifiers_apply_before_unique_check(self):
        self.assertEqual(self.execute('D=Documents.Orders.CreateDocument();D.Number="123456789suffix";D.Text="1234567890123456789012345678901234567890";D.Amount=12.345;D.Write();Message(D.Number);Message(D.Text);Message(D.Amount);'),['123456789','12345678901234567890123456789012','12,35'])
        self.assertEqual(self.vm.execute('D.Ref.Amount'),Decimal('12.35'))

    def test_number_exhaustion_leaves_new_object_and_no_changes(self):
        self.sql('UPDATE document_sequence SET next_value=?',(10**9,))
        obj = self.object()
        with self.assertRaises(BackendError): obj.write()
        self.assertTrue(obj.is_new());self.assertEqual(self.sql('SELECT COUNT(*) FROM document_record'),[(0,)])

    def test_backend_sections_none_preserves_and_empty_tuple_replaces(self):
        obj = self.object();obj.get_member('Lines').add().set_member('Flag',True);obj.write()
        view = self.context.backend.begin_document_read()
        try: card = view.read_document(obj._key)
        finally:view.close()
        draft = DocumentDraft(card.key,card.number,card.date,True,card.values,None)
        tx = self.context.backend.begin_document_write(uuid4())
        try:tx.update(draft,card.revision);outcome=tx.commit()
        finally:tx.close()
        self.assertEqual(obj._manager._read(obj._key.record_id).tabular_sections,card.tabular_sections)
        tx = self.context.backend.begin_document_write(uuid4())
        try:tx.update(replace(draft,tabular_sections=()),outcome.revision);tx.commit()
        finally:tx.close()
        self.assertEqual(obj._manager._read(obj._key.record_id).tabular_sections[0].rows,())
