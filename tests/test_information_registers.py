"""Owned register contract; fixtures are authored XML, not native evidence."""
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from yadinassi import Interpreter, BSLRuntimeError
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.registers.register_backend import RegisterDraft, RegisterKey, RegisterScanRequest, RegisterSetDraft
from yadinassi.db.sqlite.sqlite_registers import RegisterView
from yadinassi.db.sqlite.sqlite_register_layout import register_table
from yadinassi.db.sqlite.sqlite_typed_rows import attribute_column
from sqlite_catalog_fixture import configuration_files


def register_files(*, catalogs=True):
    files=configuration_files();config=files['Configuration.xml']
    if not catalogs:
        config=config.replace(b'<Catalog>Categories</Catalog><Catalog>Products</Catalog>',b'');files={}
    files['Configuration.xml']=config.replace(b'</ChildObjects>',b'<InformationRegister>Prices</InformationRegister></ChildObjects>')
    prefix=config.split(b'<Configuration ')[0].decode()
    def field(kind,name,typexml):
        return f'<{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name><Type>{typexml}</Type></Properties></{kind}>'
    text='<v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>30</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers>'
    number='<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers><v8:Digits>12</v8:Digits><v8:FractionDigits>2</v8:FractionDigits><v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>'
    children=field('Dimension','Item',text)+field('Dimension','Region',text)+field('Resource','Price',number)+field('Attribute','Enabled','<v8:Type>xs:boolean</v8:Type>')
    files['InformationRegisters/Prices.xml']=(prefix+f'<InformationRegister uuid="{uuid4()}"><Properties><Name>Prices</Name><InformationRegisterPeriodicity>Nonperiodical</InformationRegisterPeriodicity><WriteMode>Independent</WriteMode></Properties><ChildObjects>{children}</ChildObjects></InformationRegister></MetaDataObject>').encode()
    return files


class RegisterXMLTests(unittest.TestCase):
    def test_register_only_profile_and_inventory(self):
        result=import_configuration(register_files(catalogs=False))
        self.assertFalse(result.activation_issues);self.assertEqual(result.catalogs,())
        schema,=result.information_registers
        self.assertEqual(tuple(f.name for f in schema.fields),('Item','Region','Price','Enabled'))
    def test_periodic_and_recorder_fail_closed(self):
        for old,new in ((b'Nonperiodical',b'Second'),(b'Independent',b'RecorderSubordinate')):
            files=register_files();files['InformationRegisters/Prices.xml']=files['InformationRegisters/Prices.xml'].replace(old,new)
            with self.subTest(new=new),self.assertRaises(ValueError): import_configuration(files)
    def test_unknown_behavior_and_module_are_inactive(self):
        files=register_files();files['InformationRegisters/Prices.xml']=files['InformationRegisters/Prices.xml'].replace(b'<WriteMode>',b'<CustomBehavior>true</CustomBehavior><WriteMode>')
        self.assertTrue(import_configuration(files).activation_issues)
        files=register_files();files['InformationRegisters/Prices/Ext/RecordSetModule.bsl']=b'Procedure BeforeWrite() EndProcedure'
        self.assertTrue(import_configuration(files).activation_issues)
    def test_casefold_duplicate_field_and_empty_dimension_rejected(self):
        files=register_files();files['InformationRegisters/Prices.xml']=files['InformationRegisters/Prices.xml'].replace(b'<Name>Region</Name>',b'<Name>ITEM</Name>')
        with self.assertRaises(ValueError): import_configuration(files)
        files=register_files();files['InformationRegisters/Prices.xml']=files['InformationRegisters/Prices.xml'].replace(b'<Dimension ',b'<Attribute ').replace(b'</Dimension>',b'</Attribute>')
        with self.assertRaises(ValueError): import_configuration(files)
    def test_unqualified_register_semantics_rejected(self):
        for tag in ('WriteMode','InformationRegisterPeriodicity'):
            import re
            files=register_files();files['InformationRegisters/Prices.xml']=re.sub(f'<{tag}>.*?</{tag}>'.encode(),b'',files['InformationRegisters/Prices.xml'])
            with self.subTest(tag=tag),self.assertRaises(ValueError): import_configuration(files)


class InformationRegisterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'app.sqlite'
        self.imported=import_configuration(register_files());self.schema=self.imported.information_registers[0]
        self.table=register_table(self.schema)
        self.context=SQLiteDBContext.create(self.path,self.imported)
        self.lines=[];self.vm=Interpreter(database_context=self.context,output=self.lines.append)
    def tearDown(self): self.context.close();self.temp.cleanup()
    def execute(self,code): self.lines.clear();self.vm.execute(code);return self.lines[:]
    def seed(self):
        self.execute('R=InformationRegisters.Prices.CreateRecordManager();R.Item="A";R.Region="North";R.Price=12.50;R.Enabled=True;R.Write();')
    def key(self,item='A',region='North'): return RegisterKey(self.context.backend.database_id,self.schema.identity,(item,region))
    def draft(self,item='A',region='North',price='12.50'): return RegisterDraft(self.key(item,region),(Decimal(price),True))
    def sql(self,query,args=()):
        with closing(sqlite3.connect(self.path)) as c,c: return c.execute(query,args).fetchall()
    def test_record_roundtrip_update_get_and_delete(self):
        self.seed()
        self.assertEqual(self.execute('Message(R.Selected());R.Price=15;R.Write();S=InformationRegisters.Prices.Get(New Structure("Item,Region","A","North"));Message(S.Price);R.Delete();Message(R.Selected());R.Read();Message(R.Price);'),['Да','15','Нет','0'])
    def test_exact_read_is_indexed_and_checks_only_the_matching_record(self):
        self.seed()
        self.execute('Q=InformationRegisters.Prices.CreateRecordManager();'
                     'Q.Item="bad";Q.Region="South";Q.Price=3;Q.Write();')
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('PRAGMA ignore_check_constraints=ON')
            item=attribute_column(self.schema.dimensions[0])
            connection.execute(f'UPDATE {self.table} SET revision=0 WHERE "{item}"=?',('bad',))
        trace=[]
        self.context.backend._read_handle.connection.set_trace_callback(trace.append)
        try:
            self.assertEqual(self.execute('R.Read();Message(R.Price);'
                'X=InformationRegisters.Prices.Get(New Structure("Item,Region","A","North"));Message(X.Price);'
                'X=InformationRegisters.Prices.Get(New Structure("Item,Region","missing","North"));Message(X.Price);'),
                ['12,5','12,5','0'])
        finally:
            self.context.backend._read_handle.connection.set_trace_callback(None)
        reads=[sql for sql in trace if ' FROM '+self.table in sql or ' FROM "'+self.table+'"' in sql]
        self.assertEqual(len(reads),3)
        self.assertTrue(all('LIMIT 2' in sql for sql in reads))
        plan=self.context.backend._read_handle.connection.execute('EXPLAIN QUERY PLAN '+reads[0]).fetchall()
        self.assertTrue(any('SEARCH' in row[3] and '_dimensions' in row[3] for row in plan),plan)
        with self.assertRaises(BSLRuntimeError):
            self.execute('X=InformationRegisters.Prices.Get(New Structure("Item,Region","bad","South"));')
        with closing(self.context.backend.begin_register_read()) as view:
            with self.assertRaisesRegex(BackendError,'integrity'): view.read_record(self.key())

    def test_russian_aliases_and_metadata_types(self):
        self.assertEqual(self.execute('Р=РегистрыСведений.Prices.СоздатьМенеджерЗаписи();Р.Item="Б";Р.Region="В";Р.Price=4;Р.Записать();Р.Прочитать();Сообщить(Р.Выбран());Сообщить(Метаданные.РегистрыСведений.Prices.ПолноеИмя());Сообщить(ТипЗнч(Р)=Тип("РегистрСведенийМенеджерЗаписи.Prices"));'),['Да','РегистрСведений.Prices','Да'])
    def test_select_detached_filter_and_reopen(self):
        self.seed();self.execute('S=InformationRegisters.Prices.Select(New Structure("Region","North"));R.Price=22;R.Write();')
        self.assertEqual(self.execute('Message(S.Next());Message(S.Price);Message(S.Next());'),['Да','12,5','Нет'])
        self.context.close();self.context=SQLiteDBContext(self.path);self.vm=Interpreter(database_context=self.context,output=self.lines.append)
        self.assertEqual(self.execute('Message(InformationRegisters.Prices.Get(New Structure("Item,Region","A","North")).Price);'),['22'])
    def test_read_missing_preserves_key_and_clears_values(self):
        self.assertEqual(self.execute('R=InformationRegisters.Prices.CreateRecordManager();R.Item="missing";R.Price=33;R.Read();Message(R.Item);Message(R.Price);Message(R.Selected());'),['missing','0','Нет'])
    def test_duplicate_requires_explicit_read(self):
        self.seed()
        with self.assertRaises(BSLRuntimeError): self.execute('Q=InformationRegisters.Prices.CreateRecordManager();Q.Item="A";Q.Region="North";Q.Write();')
        self.assertEqual(self.execute('Q.Read();Q.Price=99;Q.Write();Message(Q.Price);'),['99'])
    def test_selected_key_immutable_until_clear(self):
        self.seed()
        with self.assertRaises(BSLRuntimeError): self.execute('R.Item="B";')
        self.execute('R.Clear();R.Item="B";R.Region="North";R.Write();')
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),2)
    def test_stale_revision_and_delete_reinsert_aba(self):
        self.seed();v=self.context.backend.begin_register_read()
        try:old=v.read_record(self.key())
        finally:v.close()
        self.execute('R.Delete();R.Write();')
        tx=self.context.backend.begin_register_write(uuid4())
        try:
            with self.assertRaises(BackendError): tx.write(self.draft(),old.revision)
        finally:tx.close()
    def test_recordset_filtered_replace_preserves_outside(self):
        self.seed();self.execute('R.Clear();R.Item="B";R.Region="South";R.Price=8;R.Write();')
        self.assertEqual(self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");X=S.Add();X.Item="C";X.Price=44;S.Write();S.Read();Message(S.Count());Message(S.Get(0).Item);Message(TypeOf(S)=Type("InformationRegisterRecordSet.Prices"));'),['1','C','Да'])
        self.assertEqual(self.execute('For Each X In S Do Message(X.Item); EndDo;'),['C'])
        with self.assertRaises(BSLRuntimeError):self.execute('S[0]=Undefined;')
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),2)
    def test_recordset_empty_replace_deletes_scope(self):
        self.seed();self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");S.Write();')
        self.assertEqual(self.sql(f'SELECT * FROM {self.table}'),[])
    def test_unfiltered_replace_requires_read(self):
        self.seed();self.execute('S=InformationRegisters.Prices.CreateRecordSet();')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        self.execute('S.Read();S.Clear();S.Write();')
        self.assertEqual(self.sql(f'SELECT * FROM {self.table}'),[])
    def test_recordset_append_and_duplicate_atomic(self):
        self.seed();self.execute('S=InformationRegisters.Prices.CreateRecordSet();X=S.Add();X.Item="B";X.Region="South";X.Price=7;S.Write(False);')
        self.execute('S.Clear();X=S.Add();X.Item="C";X.Region="South";X=S.Add();X.Item="A";X.Region="North";')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write(False);')
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),2)
    def test_writer_checks_register_integrity_once_before_and_after_mutation(self):
        self.seed()
        backend=self.context.backend; connect=backend._connect
        def capture(write):
            statements=[]
            def traced(*args,**kwargs):
                connection=connect(*args,**kwargs)
                connection.set_trace_callback(statements.append)
                return connection
            with patch.object(backend,'_connect',side_effect=traced):
                self.execute(write)
            scans=[sql for sql in statements if f'FROM "{self.table}"' in sql
                   and ('COUNT(*)' in sql or "typeof(revision)" in sql)]
            self.assertEqual(len(scans),2,scans)
            self.assertTrue(all('COUNT(*)' not in sql and 'SUM(' not in sql and 'typeof(revision)' in sql for sql in scans),scans)
            mutation=next(i for i,sql in enumerate(statements)
                          if sql.startswith((f'UPDATE "{self.table}"',f'DELETE FROM "{self.table}"')))
            self.assertLess(statements.index(scans[0]),mutation)
            self.assertGreater(len(statements)-1-statements[::-1].index(scans[1]),mutation)

        capture('R.Price=19;R.Write();')
        self.execute('S=InformationRegisters.Prices.CreateRecordSet();'
                     'S.Filter.Region.Set("North");X=S.Add();X.Item="C";X.Price=44;')
        capture('S.Write();')
        self.assertEqual(self.execute('S.Read();Message(S[0].Price);'),['44'])

    def test_register_set_post_write_storage_failure_rolls_back_sequence_and_buffer(self):
        from yadinassi.db.sqlite.sqlite_register_layout import RegisterLayout
        self.seed()
        self.execute('S=InformationRegisters.Prices.CreateRecordSet();'
                     'S.Filter.Region.Set("South");X=S.Add();X.Item="new";X.Price=44;')
        layout=RegisterLayout(self.schema)
        before=self.sql(f'SELECT {layout.columns} FROM {layout.table} ORDER BY {layout.key_order}')
        sequence=self.sql('SELECT next_value FROM information_register_sequence')
        preflight=RegisterView._preflight
        checks=[]
        def check(view,schema):
            preflight(view,schema)
            checks.append(schema.identity)
            if len(checks)==2:
                raise BackendError('integrity')
        with patch.object(RegisterView,'_preflight',check),self.assertRaises(BSLRuntimeError):
            self.execute('S.Write();')
        self.assertEqual(checks,[self.schema.identity]*2)
        self.assertEqual(self.sql(f'SELECT {layout.columns} FROM {layout.table} ORDER BY {layout.key_order}'),before)
        self.assertEqual(self.sql('SELECT next_value FROM information_register_sequence'),sequence)
        self.assertIsNone(self.context.backend._active)
        self.assertEqual(self.execute('Message(S.Count());Message(X.Price);'),['1','44'])
        self.execute('S.Write();')
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),len(before)+1)

    def test_large_register_set_public_write_read_and_selection(self):
        from yadinassi.db.sqlite.sqlite_migration_plan import prepare, apply
        self.vm.close()
        self.context.close()
        apply(self.path,prepare(self.path,maintenance=True),maintenance=True)
        self.context=SQLiteDBContext(self.path)
        self.vm=Interpreter(database_context=self.context,output=self.lines.append)
        self.execute('S=InformationRegisters.Prices.CreateRecordSet(); S.Filter.Region.Set("North");'
                     'For I=1 To 10000 Do X=S.Add(); X.Item=String(I); X.Price=I; EndDo; S.Write(False);')
        self.assertEqual(self.execute('S.Clear(); X=S.Add(); X.Item="zz-end"; X.Price=20; '
                                      'S.Write(False); S.Read(); Message(S.Count()=10001);'),['Да'])
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),10001)
        self.assertEqual(self.execute('T=InformationRegisters.Prices.Select(); N=0; '
                                      'While T.Next() Do N=N+1; EndDo; Message(N=10001);'),['Да'])
        self.assertEqual(self.execute('S.Clear(); X=S.Add(); X.Item="zz-end2"; X.Price=21; '
                                      'BeginTransaction(); S.Write(False); CommitTransaction(); '
                                      'S.Read(); Message(S.Count()=10002);'),['Да'])
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),10002)
        self.vm.close()
        self.context.close()
        with closing(SQLiteDBContext(self.path)) as context, closing(Interpreter(database_context=context)) as vm:
            self.assertEqual(vm.execute('R=InformationRegisters.Prices.CreateRecordManager(); '
                                        'R.Item="zz-end2"; R.Region="North"; R.Read(); R.Price'),Decimal(21))

    def test_point_and_record_set_refuse_corrupt_unrelated_revision_before_write(self):
        self.seed()
        self.execute('Q=InformationRegisters.Prices.CreateRecordManager();'
                     'Q.Item="bad";Q.Region="South";Q.Price=3;Q.Write();'
                     'S=InformationRegisters.Prices.CreateRecordSet();'
                     'S.Filter.Region.Set("North");X=S.Add();X.Item="replacement";')
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('PRAGMA ignore_check_constraints=ON')
            item=attribute_column(self.schema.dimensions[0])
            connection.execute(f'UPDATE {self.table} SET revision=0 WHERE "{item}"=?',('bad',))
        sequence=self.sql('SELECT next_value FROM information_register_sequence')
        for write in ('R.Price=99;R.Write();','S.Write();'):
            with self.subTest(write=write),self.assertRaises(BSLRuntimeError):
                self.execute(write)
            self.assertIsNone(self.context.backend._active)
            self.assertEqual(self.sql('SELECT next_value FROM information_register_sequence'),sequence)
        price=attribute_column(self.schema.resources[0])
        self.assertEqual(self.sql(f'SELECT "{price}" FROM {self.table} WHERE "{item}"=?',('A',)),[(1250,)])

    def test_recordset_scope_mismatch_rolls_back(self):
        self.seed();self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");X=S.Add();X.Item="B";X.Region="South";')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),1)
    def test_recordset_read_stale_conflict(self):
        self.seed();self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");S.Read();R.Price=66;R.Write();')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        self.assertEqual(self.execute('S.Read();Message(S[0].Price);'),['66'])
    def test_recordset_rows_detach_and_filter_change_guard(self):
        self.execute('S=InformationRegisters.Prices.CreateRecordSet();X=S.Add();')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Filter.Region.Set("North");')
        self.execute('S.Clear();')
        with self.assertRaises(BSLRuntimeError):self.execute('X.Price=3;')
        self.execute('S.Filter.Region.Set("North");')
    def test_read_only_can_read_but_not_write(self):
        self.seed();self.context.close();self.context._backend=__import__('yadinassi.db.sqlite.sqlite_catalog',fromlist=['SQLiteCatalogBackend']).SQLiteCatalogBackend(self.path,read_only=True);self.vm=Interpreter(database_context=self.context,output=self.lines.append)
        self.assertEqual(self.execute('R=InformationRegisters.Prices.CreateRecordManager();R.Item="A";R.Region="North";R.Read();Message(R.Price);'),['12,5'])
        with self.assertRaises(BSLRuntimeError):self.execute('R.Write();')
    def test_scan_page_tokens_and_complete_rows(self):
        self.seed();self.execute('R.Clear();R.Item="B";R.Region="North";R.Write();')
        v=self.context.backend.begin_register_read()
        try:
            first=v.scan_register(self.schema.identity,RegisterScanRequest(1))
            self.assertEqual(len(first.rows),1);self.assertIsNotNone(first.continuation)
            last=v.scan_register(self.schema.identity,RegisterScanRequest(1,first.continuation))
            self.assertEqual(len(last.rows),1);self.assertIsNone(last.continuation)
            with self.assertRaises(BackendError):v.scan_register(self.schema.identity,RegisterScanRequest(1,first.continuation))
        finally:v.close()
    def test_uncertain_record_freezes_buffer_until_fresh_read(self):
        self.execute('R=InformationRegisters.Prices.CreateRecordManager();R.Item="A";R.Region="North";R.Price=3;')
        original=RegisterView._confirm_commit
        def lost(view):original(view);raise OSError('lost acknowledgement')
        with patch.object(RegisterView,'_confirm_commit',lost),self.assertRaises(BSLRuntimeError):self.execute('R.Write();')
        with self.assertRaises(BSLRuntimeError):self.execute('R.Price=4;')
        with self.assertRaises(BSLRuntimeError):self.execute('R.Write();')
        self.assertEqual(self.execute('R.Read();Message(R.Selected());Message(R.Price);'),['Да','3'])
        self.assertEqual(len(self.sql(f'SELECT * FROM {self.table}')),1)
    def test_uncertain_set_freezes_until_fresh_read(self):
        self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");X=S.Add();X.Item="A";X.Price=5;')
        original=RegisterView._confirm_commit
        def lost(view):original(view);raise OSError('lost acknowledgement')
        with patch.object(RegisterView,'_confirm_commit',lost),self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Clear();')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        self.execute('S.Read();')
        self.assertEqual(self.execute('Message(S.Count());Message(S[0].Price);'),['1','5'])
    def test_recordset_duplicate_dimension_keys_are_rejected(self):
        self.execute('S=InformationRegisters.Prices.CreateRecordSet();S.Filter.Region.Set("North");X=S.Add();X.Item="A";X=S.Add();X.Item="A";')
        with self.assertRaises(BSLRuntimeError):self.execute('S.Write();')
        self.assertEqual(self.sql(f'SELECT * FROM {self.table}'),[])
    def test_dimension_types_and_scalar_qualifiers(self):
        self.execute('R=InformationRegisters.Prices.CreateRecordManager();')
        for code in ('R.Item=1;','R.Price="bad";','R.Enabled=1;'):
            with self.subTest(code=code),self.assertRaises(BSLRuntimeError):self.execute(code)
        self.assertEqual(self.execute('R.Item="'+('x'*40)+'";R.Price=1.236;Message(StrLen(R.Item));Message(R.Price);'),['30','1,24'])
    def test_numeric_dimension_signed_zero_has_one_identity(self):
        from yadinassi.db.catalog.catalog_backend import FieldSchema
        files=register_files();config=import_configuration(files)
        schema=config.information_registers[0]
        dimension=replace(schema.dimensions[0],kind='number',qualifiers=(12,2,'Any'))
        schema=replace(schema,dimensions=(dimension,schema.dimensions[1]))
        config=replace(config,information_registers=(schema,))
        path=Path(self.temp.name)/'numeric.sqlite';context=SQLiteDBContext.create(path,config)
        try:
            b=context.backend
            key=lambda n:RegisterKey(b.database_id,schema.identity,(Decimal(n),'North'))
            tx=b.begin_register_write(uuid4())
            try:tx.write(RegisterDraft(key('-0'),(Decimal(1),True)));tx.commit()
            finally:tx.close()
            view=b.begin_register_read()
            try:
                self.assertIsNotNone(view.read_record(key('0.00')))
                self.assertEqual(len(view.select_records(schema.identity,((dimension.identity,Decimal('0')),))),1)
                self.assertEqual(len(view.select_records(schema.identity,((dimension.identity,Decimal('-0.00')),))),1)
            finally:view.close()
            tx=b.begin_register_write(uuid4())
            try:
                with self.assertRaises(BackendError):tx.write(RegisterDraft(key('0'),(Decimal(2),True)))
            finally:tx.close()
        finally:context.close()

    def test_number_storage_is_native_integer_and_not_a_json_payload(self):
        self.seed()
        price=attribute_column(self.schema.resources[0])
        item=attribute_column(self.schema.dimensions[0])
        self.assertEqual(self.sql(f'SELECT {item},{price},typeof({price}) FROM {self.table}'), [('A',1250,'integer')])
        self.assertFalse(self.sql("SELECT name FROM sqlite_master WHERE name='information_register_record'"))

    def test_old_json_row_layout_is_refused_without_rewrite(self):
        self.context.close()
        self.sql(f'DROP TABLE {self.table}')
        self.sql('CREATE TABLE information_register_record(register_id TEXT, key_json TEXT, values_json TEXT)')
        self.sql('INSERT INTO information_register_record VALUES(?,?,?)',('retired','[]','[]'))
        before=self.path.read_bytes()
        with self.assertRaises(BackendError): SQLiteDBContext(self.path)
        self.assertEqual(self.path.read_bytes(),before)

    def test_wide_number_uses_sortable_strict_binary_storage(self):
        wide=replace(self.schema.resources[0],qualifiers=(38,2,'Any'))
        schema=replace(self.schema,resources=(wide,))
        path=Path(self.temp.name)/'wide.sqlite'
        configuration=replace(self.imported,information_registers=(schema,))
        with closing(SQLiteDBContext.create(path,configuration)) as db:
            number=Decimal('987654321098765432109876543210987654.32')
            for name,value in (('a-negative',number.copy_negate()),('b-zero',Decimal(0)),('c-positive',number)):
                key=RegisterKey(db.backend.database_id,schema.identity,(name,'North'))
                with closing(db.backend.begin_register_write(uuid4())) as tx:
                    tx.write(RegisterDraft(key,(value,True)));tx.commit()
            price=attribute_column(wide);table=register_table(schema)
            with closing(sqlite3.connect(path)) as sql:
                result=sql.execute(f'SELECT typeof({price}),length({price}) FROM {table}').fetchall()
                self.assertEqual(result,[('blob',16)]*3)
            with closing(Interpreter(database_context=db)) as vm:
                result=vm.execute('Q=New Query("SELECT TOP 2 Price FROM InformationRegister.Prices ORDER BY Price");Q.Execute()')
                self.assertEqual(result._rows,((number.copy_negate(),),(Decimal('0.00'),)))

    def test_corrupt_unselected_record_is_detected(self):
        self.seed(); column=attribute_column(self.schema.resources[0])
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('PRAGMA ignore_check_constraints=ON')  # Damaged data, not an accepted write.
            connection.execute(f'UPDATE {self.table} SET {column}=?',(10**12,))
        with self.assertRaises(BSLRuntimeError): self.execute('S=InformationRegisters.Prices.Select(New Structure("Region","absent"));')
    def test_native_dynamic_codecs_remain_closed(self):
        self.execute('R=InformationRegisters.Prices.CreateRecordManager();')
        for code in ('Message(ValueToStringInternal(R));','T=New TypeDescription("InformationRegisterRecordManager.Prices");'):
            with self.subTest(code=code),self.assertRaises(BSLRuntimeError):self.execute(code)
