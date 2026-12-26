from contextlib import closing
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4
from test_source_catalog_records import package
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
from yadinassi.types.errors import BSLError

class SourceCatalogQueryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'q.sqlite'
    def run_body(self,body, *, rows=True, constants=False, session_routines=''):
        source=package(body, session_routines=session_routines)
        if constants:
            from test_source_constant_store import configuration
            from yadinassi.configuration.configuration_source import import_source
            files={e.path:e.content for e in configuration().files}
            files.update({e.path:e.content for e in source.files if e.path!='Configuration.xml'})
            source=import_source(files)
        store=SourceCatalogStore.create(self.path,source)
        if constants:store.set('Flag',True)
        self.ids=[uuid4(),uuid4()]
        if rows:
            for i,key in enumerate(self.ids):store.write_record('Items',key,0,{'code':str(i+1),'description':['Alpha','Beta'][i],'deletionmark':False})
        store.close();out=[];app=SourceApplication(source,existing_scratch_database=self.path,source_catalog_records=True,output=out.append);self.addCleanup(app.close);app.start();return app,out
    def query(self,text,tail='While S.Next() Do Message(S.X); EndDo;',**kwargs):
        return self.run_body('Q=New Query("'+text.replace(chr(34),chr(34)*2)+'"); S=Q.Execute().Select(); '+tail,**kwargs)
    def test_scalar_select(self):
        _,out=self.query('SELECT Description AS X FROM Catalog.Items ORDER BY Code');self.assertEqual(out,['Alpha','Beta'])
    def test_russian_fields(self):
        _,out=self.query('ВЫБРАТЬ Наименование КАК X ИЗ Справочник.Items УПОРЯДОЧИТЬ ПО Код');self.assertEqual(out,['Alpha','Beta'])
    def test_filter(self):
        _,out=self.query("SELECT Description AS X FROM Catalog.Items WHERE Code = \"2\"");self.assertEqual(out,['Beta'])
    def test_mixed_constant_fields_do_not_repeat_storage_admission(self):
        from yadinassi.db.query import source_catalog_queries

        original=source_catalog_queries.read
        traces=[]
        def read(query,*args,**kwargs):
            connection=query._source_owner._application().constant_store._connection
            statements=[]
            connection.set_trace_callback(statements.append)
            try:
                return original(query,*args,**kwargs)
            finally:
                connection.set_trace_callback(None)
                traces.append(statements)

        with patch.object(source_catalog_queries,'read',read):
            _,out=self.run_body(
                'Q=New Query("SELECT I.Code FROM Catalog.Items AS I INNER JOIN Constants AS C ON C.Flag=TRUE '
                'WHERE C.Flag=TRUE ORDER BY I.Code"); '
                'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo; '
                'Q.Text="SELECT I.Code FROM Catalog.Items AS I INNER JOIN Constants AS C ON C.Flag=TRUE '
                'WHERE C.Flag=TRUE AND C.Flag=TRUE AND C.Flag=TRUE ORDER BY I.Code"; '
                'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;',constants=True)
        self.assertEqual(out,['1','2','1','2'])
        self.assertEqual(len(traces),2)
        # Additional references in the lexical expression must not repeat
        # the admissions for the existing shared data snapshot.
        for table in ('sqlite_master','source_binding','constant_schema'):
            with self.subTest(table=table):
                counts=[sum('FROM '+table in sql for sql in t) for t in traces]
                self.assertEqual(counts,[1,1])
        self.assertEqual([sum('FROM constant_value' in sql for sql in t) for t in traces],[1,1])

    def test_mixed_constant_data_read_failure_keeps_bsl_exception_contract(self):
        from yadinassi.db.query import source_catalog_queries
        original=source_catalog_queries.read

        def read(query,*args,**kwargs):
            connection=query._source_owner._application().constant_store._connection
            def authorize(action,table,*rest):
                if action==sqlite3.SQLITE_READ and table=='constant_value':
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            connection.set_authorizer(authorize)
            try:
                return original(query,*args,**kwargs)
            finally:
                connection.set_authorizer(None)

        with patch.object(source_catalog_queries,'read',read):
            app,out=self.run_body(
                'Q=New Query("SELECT I.Code FROM Catalog.Items AS I INNER JOIN Constants AS C ON C.Flag=TRUE"); '
                'Try Q.Execute(); Except Message("refused"); EndTry;',constants=True)
        self.assertEqual(out,['refused'])
        self.assertFalse(app.constant_store.transaction_active)
        self.assertFalse(app.constant_store._connection.in_transaction)

    def test_reference_filter_reads_only_the_matching_catalog_record(self):
        from yadinassi.db.catalog import source_catalog_store

        identities=[uuid4() for _ in range(16)]
        source=package(f"""
            Q=New Query("SELECT Description AS Name FROM Catalog.Items WHERE Ref=&Wanted");
            Q.SetParameter("Wanted",Catalogs.Items.GetRef(New UUID("{identities[2]}")));
            S=Q.Execute().Select(); S.Next(); Message(S.Name);
            Q.Text="ВЫБРАТЬ Наименование КАК Name ИЗ Справочник.Items ГДЕ &Wanted=Ссылка";
            S=Q.Execute().Select(); S.Next(); Message(S.Name);
            Q.SetParameter("Wanted",Catalogs.Items.GetRef(New UUID("{uuid4()}")));
            Message(Q.Execute().IsEmpty());
            Q.SetParameter("Wanted",Catalogs.Items.EmptyRef());
            Message(Q.Execute().IsEmpty());
        """)
        with closing(SourceCatalogStore.create(self.path,source)) as store:
            for i,identity in enumerate(identities):
                store.write_record('Items',identity,0,
                    {'code':str(i),'description':f'Item {i}','deletionmark':False})
        output=[]
        with closing(SourceApplication(source,existing_scratch_database=self.path,
                                       source_catalog_records=True,output=output.append)) as app:
            statements=[]
            app.constant_store._connection.set_trace_callback(statements.append)
            try:
                with patch.object(source_catalog_store,'decode_record',
                                  wraps=source_catalog_store.decode_record) as decode:
                    app.start()
            finally:
                app.constant_store._connection.set_trace_callback(None)
        self.assertEqual(output,['Item 2','Item 2','Да','Да'])
        self.assertEqual(decode.call_count,2)
        reads=[sql for sql in statements if 'SELECT record_identity,revision,payload' in sql]
        self.assertEqual(len(reads),4)
        self.assertTrue(all('AND record_identity=' in sql for sql in reads),reads)

    def test_reference_membership_reads_only_distinct_matching_records(self):
        from uuid import UUID
        from yadinassi.db.catalog import source_catalog_store

        identities=[UUID(int=i+1) for i in range(16)]
        source=package(f"""
            A=New Array;
            Q=New Query("SELECT Code FROM Catalog.Items WHERE Ref IN (&Wanted)");
            Q.SetParameter("Wanted",A);
            A.Add(Catalogs.Items.GetRef(New UUID("{identities[7]}")));
            A.Add(Catalogs.Items.GetRef(New UUID("{identities[1]}")));
            A.Add(Catalogs.Items.GetRef(New UUID("{identities[7]}")));
            A.Add(Catalogs.Items.EmptyRef());
            A.Add(Catalogs.Items.GetRef(New UUID("{UUID(int=999)}")));
            S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;
            Q.SetParameter("Wanted",New FixedArray(A));
            Q.Text="ВЫБРАТЬ Код КАК Code ИЗ Справочник.Items ГДЕ Ссылка В &Wanted";
            S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;
            A.Clear(); Q.SetParameter("Wanted",A); Message(Q.Execute().IsEmpty());
            Q.Text="SELECT Code FROM Catalog.Items WHERE Ref IN (NULL)";
            Message(Q.Execute().IsEmpty());
        """)
        with closing(SourceCatalogStore.create(self.path,source)) as store:
            for i,identity in enumerate(identities):
                store.write_record('Items',identity,0,
                    {'code':str(i),'description':f'Item {i}','deletionmark':False})
        output=[]
        with closing(SourceApplication(source,existing_scratch_database=self.path,
                                       source_catalog_records=True,output=output.append)) as app:
            statements=[]
            app.constant_store._connection.set_trace_callback(statements.append)
            try:
                with patch.object(source_catalog_store,'decode_record',
                                  wraps=source_catalog_store.decode_record) as decode:
                    app.start()
            finally:
                app.constant_store._connection.set_trace_callback(None)
        self.assertEqual(output,['1','7','1','7','Да','Да'])
        self.assertEqual(decode.call_count,4)
        reads=[sql for sql in statements if 'SELECT record_identity,revision,payload' in sql]
        self.assertEqual(len(reads),2)
        self.assertTrue(all('AND record_identity IN (' in sql for sql in reads),reads)

    def test_reference_membership_controls_for_null_not_in_and_shared_sources(self):
        _,out=self.run_body(
            'R=Catalogs.Items.FindByCode("1"); '
            'Q=New Query("SELECT Code FROM Catalog.Items WHERE Ref IN (NULL,&R)"); '
            'Q.SetParameter("R",R); Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Ref NOT IN (NULL,&R)"; '
            'Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Ref NOT IN (&R)"; '
            'Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Ref IN (SELECT Ref FROM Catalog.Items WHERE Code=""1"")"; '
            'Message(Q.Execute().Unload().Count()); '
            'A=New Array; Q.SetParameter("Wanted",A); A.Add(R); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Ref IN (&Wanted) OR Code=""2"""; '
            'Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Ref FROM Catalog.Items WHERE Ref IN &Wanted; SELECT Ref FROM Catalog.Items"; '
            'B=Q.ExecuteBatch(); Message(B[0].Unload().Count()); Message(B[1].Unload().Count()); '
            'A.Clear(); Q.Text="SELECT Code FROM Catalog.Items WHERE 1/0=0 AND Ref IN (&Wanted)"; '
            'Try Q.Execute(); Except Message("error"); EndTry;')
        self.assertEqual(out,['1','0','1','1','2','1','2','error'])

    def test_reference_membership_batches_at_physical_variable_limit(self):
        from uuid import UUID

        identities=[UUID(int=i+1) for i in range(8)]
        body='A=New Array; '+''.join(
            f'A.Add(Catalogs.Items.GetRef(New UUID("{identities[i]}"))); ' for i in (7,1,4,0,6,7))
        source=package(body+
            'Q=New Query("SELECT Code FROM Catalog.Items WHERE Ref IN (&Wanted)"); '
            'Q.SetParameter("Wanted",A); S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;')
        with closing(SourceCatalogStore.create(self.path,source)) as store:
            for i,identity in enumerate(identities):
                store.write_record('Items',identity,0,
                    {'code':str(i),'description':'','deletionmark':False})
        output=[]
        with closing(SourceApplication(source,existing_scratch_database=self.path,
                                       source_catalog_records=True,output=output.append)) as app:
            connection=app.constant_store._connection
            setlimit=getattr(connection,'setlimit',None)
            old=setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,3) if setlimit else None
            statements=[]
            connection.set_trace_callback(statements.append)
            try:
                app.start()
            finally:
                connection.set_trace_callback(None)
                if setlimit:
                    setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,old)
        self.assertEqual(output,['0','1','4','6','7'])
        reads=[sql for sql in statements if 'SELECT record_identity,revision,payload' in sql]
        self.assertEqual(len(reads),3 if setlimit else 1)
        self.assertTrue(all('AND record_identity IN (' in sql for sql in reads),reads)

    def test_reference_filter_controls_for_combined_predicates_and_shared_package(self):
        _,out=self.run_body(
            'Wanted=Catalogs.Items.FindByCode("1"); '
            'Q=New Query("SELECT Code FROM Catalog.Items WHERE Ref=&Wanted AND Code=""1"""); '
            'Q.SetParameter("Wanted",Wanted); Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Ref=&Wanted OR Code=""2"""; '
            'Message(Q.Execute().Unload().Count()); '
            'Q.Text="SELECT Ref FROM Catalog.Items WHERE Ref=&Wanted; SELECT Ref FROM Catalog.Items"; '
            'B=Q.ExecuteBatch(); Message(B[0].Unload().Count()); Message(B[1].Unload().Count()); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE 1/0=0 AND Ref=&Wanted"; '
            'Q.SetParameter("Wanted",Catalogs.Items.EmptyRef()); '
            'Try Q.Execute(); Except Message("error"); EndTry;')
        self.assertEqual(out,['1','2','1','2','error'])

    def test_count_empty(self):
        _,out=self.query('SELECT COUNT(*) AS X FROM Catalog.Items',rows=False);self.assertEqual(out,['0'])
    def test_count(self):
        _,out=self.query('SELECT COUNT(*) AS X FROM Catalog.Items');self.assertEqual(out,['2'])
    def test_catalog_query_and_package_include_row_after_ten_thousand(self):
        statements = (
            'SELECT Code INTO T FROM Catalog.Items; SELECT COUNT(*) AS N FROM T',
            'SELECT TOP 10001 Code FROM Catalog.Items ORDER BY Code',
        )
        body = (
            'Q=New Query("' + statements[0] + '"); S=Q.Execute().Select(); S.Next(); Message(S.N); '
            'Q.Text="' + statements[1] + '"; S=Q.Execute().Select(); '
            'While S.Next() Do Last=S.Code; EndDo; Message(Last);'
        )
        source = package(body)
        with closing(SourceCatalogStore.create(self.path, source)) as store:
            definition = store.catalog('Items')
            from yadinassi.db.catalog.source_catalog_store import encode_record
            def values(code):
                return {'code':code, 'description':'', 'deletionmark':False}
            with closing(sqlite3.connect(self.path)) as conn, conn:
                conn.executemany("INSERT INTO source_catalog_record VALUES(?,?,1,?,?)",
                    ((str(definition.identity), f'00000000-0000-4000-8000-{i:012x}',
                      encode_record(definition, values(f'{i:05d}')), f'{i:05d}')
                     for i in range(1, 10001)))
            store.write_record('Items', uuid4(), 0, values('10001'))
        output = []
        with closing(SourceApplication(source, existing_scratch_database=self.path,
                                       source_catalog_records=True, output=output.append)) as app:
            app.start()
        self.assertEqual(output, ['10\u00a0001','10001'])

    def test_direct_local_query_execute_and_package(self):
        _, out = self.run_body(
            'Q=New Query; Q.Текст="SELECT Code FROM Catalog.Items WHERE Code = &Value"; '
            'Q.УстановитьПараметр("Value","missing"); Message(Q.Выполнить().IsEmpty()); '
            'Q.SetParameter("Value","2"); Message(Q.Execute().IsEmpty()); '
            'Message(Q.ВыполнитьПакет().Count());')
        self.assertEqual(out, ['Да', 'Нет', '1'])
    def test_direct_query_rejects_extra_actuals_before_effects(self):
        _, out = self.run_body(
            'Q=New Query("SELECT Code FROM Catalog.Items"); '
            'Try Q.Execute(Effect()); Except Message("single"); EndTry; '
            'Try Q.ВыполнитьПакет(Effect()); Except Message("batch"); EndTry; '
            'Message(Q.Выполнить().IsEmpty()); Message(Q.ExecuteBatch().Count());',
            session_routines='Function Effect() Message("effect"); Return True; EndFunction')
        self.assertEqual(out, ['single', 'batch', 'Нет', '1'])
    def test_self_join(self):
        _,out=self.query('SELECT A.Description AS X FROM Catalog.Items AS A INNER JOIN Catalog.Items AS B ON A.Ref=B.Ref ORDER BY A.Code');self.assertEqual(out,['Alpha','Beta'])
    def test_union(self):
        _,out=self.query("SELECT Description AS X FROM Catalog.Items WHERE Code=\"1\" UNION ALL SELECT Description AS X FROM Catalog.Items WHERE Code=\"2\"");self.assertEqual(out,['Alpha','Beta'])
    def test_derived(self):
        _,out=self.query('SELECT D.X AS X FROM (SELECT Description AS X FROM Catalog.Items) AS D ORDER BY X');self.assertEqual(out,['Alpha','Beta'])
    def test_ref_is_typed(self):
        app,out=self.query('SELECT Ref AS X FROM Catalog.Items ORDER BY Code','S.Next(); Message(S.X.UUID()); Message(S.X.GetObject().Description);')
        self.assertEqual(out,[str(self.ids[0]),'Alpha'])
    def test_ref_unload(self):
        _,out=self.run_body('Q=New Query("SELECT Ref AS R, Description AS D FROM Catalog.Items ORDER BY Code"); T=Q.Execute().Unload(); Message(T.Get(0).R.UUID()); Message(T.Get(1).D);')
        self.assertEqual(out,[str(self.ids[0]),'Beta'])
    def test_scalar_unload(self):
        _,out=self.run_body('Q=New Query("SELECT Description AS D FROM Catalog.Items ORDER BY Code"); T=Q.Execute().Unload(); Message(T.Get(0).D);');self.assertEqual(out,['Alpha'])
    def test_transaction_query_sees_own_write_then_rollback(self):
        _,out=self.run_body('BeginTransaction(); O=Catalogs.Items.CreateItem(); O.Code="3"; O.Write(); Q=New Query("SELECT COUNT(*) AS X FROM Catalog.Items"); S=Q.Execute().Select(); S.Next(); Message(S.X); RollbackTransaction(); S=Q.Execute().Select(); S.Next(); Message(S.X);');self.assertEqual(out,['3','2'])
    def test_unknown_field(self):
        with self.assertRaises(BSLError):self.query('SELECT Missing AS X FROM Catalog.Items')
    def test_no_fake_document(self):
        with self.assertRaises(BSLError):self.query('SELECT A.Code AS X FROM Catalog.Items AS A INNER JOIN Document.Missing AS B ON A.Ref=B.Ref')
    def test_no_sections(self):
        with self.assertRaises(BSLError):self.query('SELECT Code AS X FROM Catalog.Items.Rows')
    def test_into(self):
        _,out=self.query('SELECT Code AS X INTO Temporary FROM Catalog.Items; SELECT X FROM Temporary ORDER BY X');self.assertEqual(out,['1','2'])
    def test_batch(self):
        _,out=self.run_body('Q=New Query("SELECT Code FROM Catalog.Items"); Message(Q.ExecuteBatch().Count());');self.assertEqual(out,['1'])
    def test_safe_mode(self):
        with self.assertRaises(BSLError):self.run_body('SetSafeMode(True); Q=New Query("SELECT Code FROM Catalog.Items"); Q.Execute();')
    def test_result_frozen_after_write(self):
        _,out=self.run_body('Q=New Query("SELECT Description AS D, Ref AS R FROM Catalog.Items ORDER BY Code"); S=Q.Execute().Select(); S.Next(); O=S.R.GetObject(); O.Description="Changed"; O.Write(); Message(S.D);');self.assertEqual(out,['Alpha'])
    def test_ref_report_requery(self):
        _,out=self.run_body('Q=New Query("SELECT Ref AS R FROM Catalog.Items"); T=Q.Execute().Unload(); Q=New Query("SELECT R FROM &Input"); Q.SetParameter("Input",T); Message(Q.Execute().Unload().Count());')
        self.assertEqual(out,['2'])
    def test_constants_catalog_join(self):
        _,out=self.query('SELECT A.Description AS X FROM Catalog.Items AS A INNER JOIN Constants AS C ON C.Flag=TRUE ORDER BY A.Code',constants=True);self.assertEqual(out,['Alpha','Beta'])
    def test_order_alias_does_not_read_unused_constant_in_mixed_query(self):
        calls = []
        original = SourceCatalogStore._read_constant_values

        def read(store, names):
            calls.append(names)
            return original(store, names)

        # Flag is set by the fixture, but the Number constant Amount is uninitialized.
        # An ORDER BY output alias referring to catalog Description is not a constant.
        body = """
            Q=New Query("SELECT A.Description AS Amount FROM Catalog.Items AS A
                | INNER JOIN Constants AS C ON C.Flag=TRUE ORDER BY aMOUNT DESC");
            S=Q.Execute().Select();
            While S.Next() Do Message(S.Amount); EndDo;
            S=Q.ExecuteBatch()[0].Select();
            While S.Next() Do Message(S.Amount); EndDo;
        """
        with patch.object(SourceCatalogStore, '_read_constant_values', read):
            _,out=self.run_body(body, constants=True)
        self.assertEqual(out, ['Beta', 'Alpha'] * 2)
        self.assertEqual(calls, [('Flag',)] * 2)

    def test_qualified_order_still_reads_referenced_constant(self):
        with self.assertRaisesRegex(BSLError, 'uninitialized constant'):
            self.query('SELECT A.Description AS Amount FROM Catalog.Items AS A '
                       'INNER JOIN Constants AS C ON C.Flag=TRUE ORDER BY C.Amount',
                       constants=True)

    def test_combined_transaction_snapshot(self):
        _,out=self.run_body('BeginTransaction(); Constants.Flag.Set(False); O=Catalogs.Items.CreateItem(); O.Code="3"; O.Write(); Q=New Query("SELECT COUNT(*) AS X FROM Catalog.Items AS A INNER JOIN Constants AS C ON C.Flag=FALSE"); S=Q.Execute().Select(); S.Next(); Message(S.X); RollbackTransaction(); S=Q.Execute().Select(); S.Next(); Message(S.X);',constants=True);self.assertEqual(out,['3','0'])
    def test_binding_rejects_foreign_application(self):
        from yadinassi.db.query.source_query_references import make_binding
        app,_=self.run_body('');other=SourceApplication(package());self.addCleanup(other.close)
        binding=make_binding(app,app.interpreter._catalogs,'Items')
        with self.assertRaises(TypeError):binding.value(other.references.ref('Catalog','Items',self.ids[0]))
    def test_binding_rejects_forged_callback(self):
        from dataclasses import replace
        from yadinassi.db.query.source_query_references import make_binding
        app,_=self.run_body('');binding=make_binding(app,app.interpreter._catalogs,'Items');ref=app.references.ref('Catalog','Items',self.ids[0])
        with self.assertRaises(TypeError):binding.value(replace(ref,read_member=lambda r,n:'fake'))
    def test_binding_closed_owner(self):
        from yadinassi.db.query.source_query_references import make_binding
        app,_=self.run_body('');binding=make_binding(app,app.interpreter._catalogs,'Items');ref=app.references.ref('Catalog','Items',self.ids[0]);app.close()
        with self.assertRaises(ValueError):binding.value(ref)
    def test_query_rejects_foreign_caller(self):
        from yadinassi.db.query.source_constant_queries import SourceConstantQuery
        app,_=self.run_body('');other=SourceApplication(package());self.addCleanup(other.close);other.start();other.interpreter._context_stack.append('server')
        query=SourceConstantQuery(app.interpreter,app,'SELECT Code FROM Catalog.Items')
        with self.assertRaises(ValueError):query.read(other.interpreter)
