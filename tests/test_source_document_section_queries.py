"""Real section records flatten inside one authorized source snapshot."""
import unittest
from unittest.mock import patch
import test_source_document_sections as support
from yadinassi.db.query import source_catalog_queries
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.document import source_document_section_store
from yadinassi.db.document.source_document_section_store import SourceDocumentSectionStore
from yadinassi.types.errors import BSLError
SEED=support.CREATE+'R=D.Lines.Add(); R.Flag=True; R=D.Lines.Add(); R.Flag=False; D.Write(); '
class SourceDocumentSectionQueryTests(unittest.TestCase):
    setUp=support.SourceDocumentSectionTests.setUp
    def run_body(self,body,children=support.SECTION):
        out=[];app=SourceApplication(support.package(SEED+body,children=children),scratch_database=self.path,source_document_sections=True,output=out.append);self.addCleanup(app.close);app.start();return app,out
    def test_public_queries_use_one_read_snapshot_without_writer_reservation(self):
        from contextlib import closing
        import sqlite3
        from uuid import uuid4
        from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
        from yadinassi.db.document.source_document_store import SourceDocumentStore
        from yadinassi.temporal.dates import BSLDate
        import test_source_catalog_queries as catalog
        import test_source_document_records as document

        for mode,store_type,source_factory,text,expected in (
            ('catalog',SourceCatalogStore,catalog.package,
             'SELECT Code AS V FROM Catalog.Items',['C']),
            ('document',SourceDocumentStore,document.package,
             'SELECT Number AS V FROM Document.Invoice',['A']),
            ('section',SourceDocumentSectionStore,support.package,
             'SELECT Flag AS V FROM Document.Invoice.Lines',['Да']),
        ):
            with self.subTest(mode=mode):
                source=source_factory('Q=New Query("'+text+'"); S=Q.Execute().Select(); '
                                      'While S.Next() Do Message(S.V); EndDo;')
                path=self.path.with_name(mode+'.sqlite')
                with closing(store_type.create(path,source)) as store:
                    if mode=='catalog':
                        store.write_record('Items',uuid4(),0,{'code':'C','description':'','deletionmark':False})
                    else:
                        values={'number':'A','date':BSLDate(0),'deletionmark':False,'posted':False}
                        if mode=='section':
                            store.write_document_bundle('Invoice',uuid4(),0,values,{'lines':({'flag':True},)})
                        else:
                            store.write_document('Invoice',uuid4(),0,values)
                out=[]
                flag={'catalog':'source_catalog_records','document':'source_document_records','section':'source_document_sections'}[mode]
                app=SourceApplication(source,existing_scratch_database=path,output=out.append,**{flag:True})
                self.addCleanup(app.close)
                app.constant_store._connection.execute('PRAGMA busy_timeout=0')
                with closing(sqlite3.connect(path,isolation_level=None)) as competing:
                    competing.execute('BEGIN IMMEDIATE')
                    try:
                        app.start()
                        self.assertEqual(out,expected)
                        self.assertFalse(app.constant_store.transaction_active)
                        self.assertFalse(app.constant_store._connection.in_transaction)
                        self.assertTrue(competing.in_transaction)
                    finally:
                        competing.execute('ROLLBACK')

    def test_mixed_package_uses_one_admission_in_owned_and_explicit_snapshots(self):
        original=source_catalog_queries.read
        traces=[]
        def read(query,*args,**kwargs):
            store=query._source_owner._application().constant_store
            active=store.transaction_active
            trace=[]
            store._connection.set_trace_callback(trace.append)
            try:
                return original(query,*args,**kwargs)
            finally:
                store._connection.set_trace_callback(None)
                traces.append((active,trace))

        with patch.object(source_catalog_queries,'read',read):
            _,out=self.run_body(
                'C=Catalogs.Items.CreateItem(); C.Code="C"; C.Write(); '
                'Q=New Query("SELECT Code AS V FROM Catalog.Items; '
                'SELECT Number AS V FROM Document.Invoice; '
                'SELECT Flag AS V FROM Document.Invoice.Lines ORDER BY LineNumber"); '
                'B=Q.ExecuteBatch(); For Each T In B Do S=T.Select(); '
                'While S.Next() Do Message(S.V); EndDo; EndDo; '
                'BeginTransaction(); D.Lines[0].Flag=False; D.Write(); '
                'B=Q.ExecuteBatch(); For Each T In B Do S=T.Select(); '
                'While S.Next() Do Message(S.V); EndDo; EndDo; '
                'Message(TransactionActive()); RollbackTransaction();')
        self.assertEqual(out,['C','A','Да','Нет','C','A','Нет','Нет','Да'])
        self.assertEqual(len(traces),2)
        for (active,trace),expected_active in zip(traces,(False,True)):
            with self.subTest(active=active):
                self.assertEqual(active,expected_active)
                self.assertEqual([sum('FROM '+table in sql for sql in trace) for table in
                                  ('sqlite_master','source_binding','constant_schema')],[1]*3)
                self.assertEqual(trace.count('BEGIN'),int(not active))
                self.assertEqual(trace.count('BEGIN IMMEDIATE'),0)
                self.assertEqual(trace.count('ROLLBACK'),int(not active))
                reads=[sql for sql in trace if sql.startswith('SELECT ') and
                       ('SELECT record_identity,revision,payload' in sql or
                        'SELECT R.record_identity,S.section_identity,S.payload' in sql)]
                self.assertEqual(len(reads),3,reads)

    def test_rows(self):
        _,out=self.run_body('Q=New Query("SELECT LineNumber AS N, Flag FROM Document.Invoice.Lines ORDER BY LineNumber"); S=Q.Execute().Select(); While S.Next() Do Message(S.N); Message(S.Flag); EndDo;');self.assertEqual(out,['1','Да','2','Нет'])
    def test_owner_join(self):
        _,out=self.run_body('Q=New Query("SELECT D.Number AS N, L.Flag FROM Document.Invoice.Lines AS L INNER JOIN Document.Invoice AS D ON L.Ref=D.Ref ORDER BY L.LineNumber"); S=Q.Execute().Select(); S.Next(); Message(S.N);');self.assertEqual(out,['A'])
    def test_typed_owner(self):
        _,out=self.run_body('Q=New Query("SELECT Ref AS R FROM Document.Invoice.Lines"); S=Q.Execute().Select(); S.Next(); Message(S.R.Number);');self.assertEqual(out,['A'])
    def test_unload_requery(self):
        _,out=self.run_body('Q=New Query("SELECT Ref AS R, LineNumber AS N FROM Document.Invoice.Lines"); T=Q.Execute().Unload(); Q.Text="SELECT R FROM &Input ORDER BY N"; Q.SetParameter("Input",T); S=Q.Execute().Select(); S.Next(); Message(S.R.Number);');self.assertEqual(out,['A'])
    def test_packages(self):
        _,out=self.run_body('Q=New Query("SELECT Ref AS R, LineNumber AS N INTO T FROM Document.Invoice.Lines; SELECT R FROM T ORDER BY N"); Message(Q.Execute().Unload().Count());');self.assertEqual(out,['2'])
    def test_temp_reuse(self):
        _,out=self.run_body('M=New TempTablesManager; Q=New Query("SELECT Ref AS R INTO T FROM Document.Invoice.Lines"); Q.TempTablesManager=M; Q.Execute(); Q.Text="SELECT R FROM T"; Message(Q.Execute().Unload().Count());');self.assertEqual(out,['2'])
    def test_union(self):
        _,out=self.run_body('Q=New Query("SELECT LineNumber AS N FROM Document.Invoice.Lines UNION ALL SELECT LineNumber AS N FROM Document.Invoice.Lines"); Message(Q.Execute().Unload().Count());');self.assertEqual(out,['4'])
    def test_derived(self):
        _,out=self.run_body('Q=New Query("SELECT T.N FROM (SELECT LineNumber AS N FROM Document.Invoice.Lines) AS T"); Message(Q.Execute().Unload().Count());');self.assertEqual(out,['2'])
    def test_same_record_read_once(self):
        original=SourceDocumentSectionStore._read_document_rows;calls=[]
        def read(store,definition,identity=None,**kwargs):
            calls.append((definition.name,store._connection.in_transaction))
            return original(store,definition,identity,**kwargs)
        with patch.object(SourceDocumentSectionStore,'_read_document_rows',read):
            _,out=self.run_body('Q=New Query("SELECT Ref FROM Document.Invoice; SELECT Ref FROM Document.Invoice.Lines"); '
                                'R=Q.ExecuteBatch(); Message(R[0].Unload().Count()); Message(R[1].Unload().Count());')
        self.assertEqual(out,['1','2'])
        self.assertEqual(calls,[('Invoice',True)])
    def test_query_checks_each_catalog_document_and_section_cell_once(self):
        from yadinassi.db.catalog import source_catalog_store
        from yadinassi.db.document import source_document_store
        from yadinassi.db.metadata import source_constant_store

        execute=source_catalog_queries.read
        calls=[]
        def observe(query,*args,**kwargs):
            connection=query._source_owner._application().constant_store._connection
            statements=[]
            connection.set_trace_callback(statements.append)
            try:
                with patch.object(source_constant_store,'_encode_value',wraps=source_constant_store._encode_value) as validated, \
                     patch.object(source_catalog_store,'_encode_value',wraps=source_catalog_store._encode_value) as cat_again, \
                     patch.object(source_document_store,'_encode_value',wraps=source_document_store._encode_value) as doc_again, \
                     patch.object(source_document_section_store,'_encode_value',wraps=source_document_section_store._encode_value) as sec_again:
                    result=execute(query,*args,**kwargs)
                    calls.append((validated.call_count,cat_again.call_count,doc_again.call_count,sec_again.call_count))
            finally:
                connection.set_trace_callback(None)
            reads=[sql for sql in statements if sql.startswith('SELECT ') and
                   ('SELECT record_identity,revision,payload' in sql or 'SELECT R.record_identity,S.section_identity,S.payload' in sql)]
            self.assertEqual(len(reads),3,reads)
            return result

        with patch.object(source_catalog_queries,'read',observe):
            _,out=self.run_body(
                'C=Catalogs.Items.CreateItem(); C.Code="C"; C.Description="Product"; C.Write(); '
                'Q=New Query("SELECT Description AS V FROM Catalog.Items; '
                'SELECT Number AS V FROM Document.Invoice; '
                'SELECT Flag AS V FROM Document.Invoice.Lines ORDER BY LineNumber"); '
                'B=Q.ExecuteBatch(); For Each T In B Do '
                'S=T.Select(); While S.Next() Do Message(S.V); EndDo; EndDo;')
        self.assertEqual(out,['Product','A','Да','Нет'])
        # 3 catalog + 4 document header + 2 section values; no second
        # encode of already validated scalar cells by the record codec.
        self.assertEqual(calls,[(9,0,0,0)])

    def test_json_serialization_only_at_record_and_section_boundaries(self):
        import json
        from contextlib import ExitStack
        from yadinassi.db.catalog import source_catalog_store
        from yadinassi.db.document import source_document_store

        calls={}
        def observe(label,fn):
            def call(*args,**kwargs):
                with patch.object(json,'loads',wraps=json.loads) as loads, \
                     patch.object(json,'dumps',wraps=json.dumps) as dumps:
                    result=fn(*args,**kwargs)
                calls.setdefault(label,[]).append((loads.call_count,dumps.call_count))
                return result
            return call

        with ExitStack() as stack:
            for label,module in (('catalog',source_catalog_store),
                                 ('document',source_document_store),
                                 ('section',source_document_section_store)):
                suffix='section' if label=='section' else 'record'
                for operation in ('encode','decode'):
                    name=operation+'_'+suffix
                    stack.enter_context(patch.object(module,name,observe(label+'_'+operation,getattr(module,name))))
            _,out=self.run_body(
                'C=Catalogs.Items.CreateItem(); C.Code="C"; C.Description="Product"; C.Write(); '
                'Q=New Query("SELECT Description AS V FROM Catalog.Items; '
                'SELECT Number AS V FROM Document.Invoice; '
                'SELECT Flag AS V FROM Document.Invoice.Lines ORDER BY LineNumber"); '
                'B=Q.ExecuteBatch(); For Each T In B Do '
                'S=T.Select(); While S.Next() Do Message(S.V); EndDo; EndDo;')
        self.assertEqual(out,['Product','A','Да','Нет'])
        for family in ('catalog','document','section'):
            for operation,expected in (('encode',(0,1)),('decode',(1,1))):
                with self.subTest(family=family,operation=operation):
                    self.assertEqual(set(calls[family+'_'+operation]),{expected})

    def test_record_canonical_validation_and_required_values_remain(self):
        import json
        from yadinassi.db.catalog import source_catalog_store
        from yadinassi.db.document import source_document_store
        from yadinassi.db.metadata.source_constant_store import _json

        app,_=self.run_body('C=Catalogs.Items.CreateItem(); C.Code="C"; C.Write();')
        store=app.constant_store
        for family,definition,decode,changes in (
            ('catalog',store.catalog('Items'),source_catalog_store.decode_record,
             {'Code':['string',''], 'DeletionMark':['boolean',1]}),
            ('document',store.document('Invoice'),source_document_store.decode_record,
             {'Number':['string',''], 'Posted':['boolean',True]}),
        ):
            raw,=store._connection.execute('SELECT payload FROM source_'+family+'_record').fetchone()
            self.assertTrue(decode(definition,raw))
            invalid=[' '+raw,_json(json.loads(raw)[1:])]
            for name,cell in changes.items():
                rows=json.loads(raw)
                index=next(i for i,f in enumerate(definition.fields) if f.name==name)
                rows[index][1]=cell
                invalid.append(_json(rows))
            rows=json.loads(raw); rows[0][0]='not-a-field-id'; invalid.append(_json(rows))
            for malformed in invalid:
                with self.subTest(family=family,malformed=malformed), self.assertRaises(ValueError):
                    decode(definition,malformed)

        section=store.document('Invoice').sections[0]
        raw,=store._connection.execute('SELECT payload FROM source_document_section').fetchone()
        decode=source_document_section_store.decode_section
        self.assertEqual(decode(section,raw),({'flag':True},{'flag':False}))
        for malformed in (' '+raw, '[[]]', '[[["boolean",1]]]', '[[["string","True"]]]'):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                decode(section,malformed)

    def test_batch_decodes_sections_once_per_owner(self):
        calls=[]
        original=SourceDocumentSectionStore._all_sections
        def read(store,definition,*args,**kwargs):
            for identity,bundle in original(store,definition,*args,**kwargs):
                calls.append((str(identity),store._connection.in_transaction))
                yield identity,bundle
        children=support.SECTION+support.SECTION.replace(support.catalog.attribute('Flag'),support.catalog.attribute('OtherFlag')).replace('000099','000098').replace('Lines','Other')
        execute=source_catalog_queries.read
        def observe(*args,**kwargs):
            with patch.object(SourceDocumentSectionStore,'_all_sections',read):
                return execute(*args,**kwargs)
        with patch.object(source_catalog_queries,'read',observe):
            _,out=self.run_body(
                support.CREATE.replace('"A"','"B"')+'D.Write(); '
                'Q=New Query("SELECT Ref FROM Document.Invoice; '
                'SELECT Flag FROM Document.Invoice.Lines; SELECT Flag FROM Document.Invoice.Lines"); '
                'B=Q.ExecuteBatch(); Message(B[0].Unload().Count()); '
                'Message(B[1].Unload().Count()); Message(B[2].Unload().Count());', children=children)
        self.assertEqual(out,['2','2','2'])
        self.assertEqual(len({identity for identity,_ in calls}),2)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(active for _,active in calls))
    def test_batch_uses_one_section_read_for_all_document_owners(self):
        statements=[]
        execute=source_catalog_queries.read

        def observe(query,*args,**kwargs):
            connection=query._source_owner._application().constant_store._connection
            connection.set_trace_callback(statements.append)
            try:
                return execute(query,*args,**kwargs)
            finally:
                connection.set_trace_callback(None)

        with patch.object(source_catalog_queries,'read',observe):
            _,out=self.run_body(
                support.CREATE.replace('"A"','"B"')+'D.Lines.Add().Flag=True; D.Write(); '
                + support.CREATE.replace('"A"','"C"')+'D.Write(); '
                'Q=New Query("SELECT Number FROM Document.Invoice; '
                'SELECT D.Number AS N,L.Flag FROM Document.Invoice.Lines AS L '
                'INNER JOIN Document.Invoice AS D ON L.Ref=D.Ref ORDER BY D.Number,L.LineNumber; '
                'SELECT Flag FROM Document.Invoice.Lines"); '
                'B=Q.ExecuteBatch(); Message(B[0].Unload().Count()); '
                'S=B[1].Select(); While S.Next() Do Message(S.N); Message(S.Flag); EndDo; '
                'Message(B[2].Unload().Count());')
        self.assertEqual(out,['3','A','Да','A','Нет','B','Да','3'])
        reads=[sql for sql in statements
               if sql.startswith('SELECT ') and not sql.startswith('SELECT 1 ')
               and 'source_document_section' in sql and 'payload' in sql]
        self.assertEqual(len(reads),1,reads)

    def test_no_section_payload_read_when_document_table_is_empty(self):
        source=support.package(
            'Q=New Query("SELECT Flag FROM Document.Invoice.Lines"); '
            'Message(Q.Execute().Unload().Count());')
        output=[]
        app=SourceApplication(source,scratch_database=self.path,
                              source_document_sections=True,output=output.append)
        self.addCleanup(app.close)
        statements=[]
        app.constant_store._connection.set_trace_callback(statements.append)
        try:
            app.start()
        finally:
            app.constant_store._connection.set_trace_callback(None)
        self.assertEqual(output,['0'])
        self.assertFalse(any(sql.startswith('SELECT ') and not sql.startswith('SELECT 1 ')
                             and 'source_document_section' in sql and 'payload' in sql
                             for sql in statements))

    def test_missing_section_inventory_is_still_rejected(self):
        app,_=self.run_body('')
        store=app.constant_store
        store._connection.execute('DELETE FROM source_document_section')
        with self.assertRaisesRegex(ValueError,'section inventory integrity'):
            store.read_documents('Invoice')
        self.assertFalse(store.transaction_active)
        source=app.source
        app.close()
        with self.assertRaisesRegex(ValueError,'section inventory integrity'):
            SourceDocumentSectionStore.reopen(self.path,source)

    def test_bad_unselected_sibling_keeps_temp(self):
        children=support.SECTION+support.SECTION.replace(
            support.catalog.attribute('Flag'),support.catalog.attribute('OtherFlag')
        ).replace('000099','000098').replace('Lines','Other')
        execute=source_catalog_queries.read
        decode=source_document_section_store.decode_section
        def corrupted(section,raw):
            return decode(section,'not JSON' if section.name=='Other' else raw)
        def read(query,*args,**kwargs):
            if 'DESTROY T' in query._text:
                with patch.object(source_document_section_store,'decode_section',corrupted):
                    return execute(query,*args,**kwargs)
            return execute(query,*args,**kwargs)
        with patch.object(source_catalog_queries,'read',read):
            _,out=self.run_body(
                'M=New TempTablesManager; Q=New Query("SELECT Ref AS R INTO T FROM Document.Invoice.Lines"); '
                'Q.TempTablesManager=M; Q.Execute(); '
                'Q.Text="DESTROY T; SELECT Ref AS R INTO U FROM Document.Invoice.Lines"; '
                'Try Q.ExecuteBatch(); Except Message("rejected"); EndTry; '
                'Q.Text="SELECT R FROM T"; Message(Q.Execute().Unload().Count()); '
                'Q.Text="SELECT R FROM U"; Try Q.Execute(); Except Message("not published"); EndTry;',
                children=children)
        self.assertEqual(out,['rejected','2','not published'])
    def test_reference_filter_reads_only_matching_document_and_owner_sections(self):
        from yadinassi.db.document import source_document_store

        calls=[]
        execute=source_catalog_queries.read

        def observe(*args,**kwargs):
            with patch.object(source_document_store,'decode_record',
                              wraps=source_document_store.decode_record) as headers, \
                 patch.object(source_document_section_store,'decode_section',
                              wraps=source_document_section_store.decode_section) as sections:
                result=execute(*args,**kwargs)
            calls.append((headers.call_count,sections.call_count))
            return result

        with patch.object(source_catalog_queries,'read',observe):
            _,out=self.run_body(
                'Wanted=D.Ref; '+support.CREATE.replace('"A"','"B"')+
                'D.Lines.Add().Flag=True; D.Write(); '
                'Q=New Query("SELECT Number FROM Document.Invoice WHERE Ref=&Wanted"); '
                'Q.SetParameter("Wanted",Wanted); S=Q.Execute().Select(); S.Next(); Message(S.Number); '
                'Q.Text="SELECT Flag FROM Document.Invoice.Lines WHERE Ref=&Wanted"; '
                'Message(Q.Execute().Unload().Count()); '
                'Q.SetParameter("Wanted",D.Ref); Message(Q.Execute().Unload().Count()); '
                'Q.SetParameter("Wanted",Documents.Invoice.EmptyRef()); Message(Q.Execute().IsEmpty());')
        self.assertEqual(out,['A','2','1','Да'])
        self.assertEqual(calls,[(1,1),(1,1),(1,1),(0,0)])

    def test_reference_membership_batches_matching_owner_sections(self):
        from yadinassi.db.document import source_document_store

        calls=[]
        reads=[]
        execute=source_catalog_queries.read

        def observe(query,*args,**kwargs):
            connection=query._source_owner._application().constant_store._connection
            statements=[]
            connection.set_trace_callback(statements.append)
            try:
                with patch.object(source_document_store,'decode_record',
                                  wraps=source_document_store.decode_record) as headers, \
                     patch.object(source_document_section_store,'decode_section',
                                  wraps=source_document_section_store.decode_section) as sections:
                    result=execute(query,*args,**kwargs)
                calls.append((headers.call_count,sections.call_count))
                reads.append([sql for sql in statements if sql.startswith('SELECT ')
                    and not sql.startswith('SELECT 1 ') and 'payload' in sql
                    and 'source_document_section' in sql])
                return result
            finally:
                connection.set_trace_callback(None)

        with patch.object(source_catalog_queries,'read',observe):
            _,out=self.run_body(
                'A=New Array; A.Add(D.Ref); '+support.CREATE.replace('"A"','"B"')+
                'D.Lines.Add().Flag=True; D.Write(); A.Add(D.Ref); A.Add(D.Ref); '
                +support.CREATE.replace('"A"','"C"')+'D.Lines.Add().Flag=False; D.Write(); '
                'Q=New Query("SELECT Number FROM Document.Invoice WHERE Ref IN (&Wanted) ORDER BY Number"); '
                'Q.SetParameter("Wanted",A); S=Q.Execute().Select(); While S.Next() Do Message(S.Number); EndDo; '
                'Q.Text="SELECT Flag FROM Document.Invoice.Lines WHERE Ref IN (&Wanted)"; '
                'Q.SetParameter("Wanted",New FixedArray(A)); Message(Q.Execute().Unload().Count()); '
                'A.Clear(); Q.SetParameter("Wanted",A); Message(Q.Execute().IsEmpty());')
        self.assertEqual(out,['A','B','3','Да'])
        self.assertEqual(calls,[(2,2),(2,2),(0,0)])
        self.assertEqual([len(sql) for sql in reads],[1,1,0])
        self.assertTrue(all('AND R.record_identity IN (' in sql for statements in reads for sql in statements))

    def test_unknown_section(self):
        with self.assertRaises(BSLError):self.run_body('Q=New Query("SELECT Ref FROM Document.Invoice.Missing"); Q.Execute();')
    def test_catalog_section_unsupported(self):
        with self.assertRaises(BSLError):self.run_body('Q=New Query("SELECT Ref FROM Catalog.Items.Lines"); Q.Execute();')
    def test_safe(self):
        with self.assertRaises(BSLError):self.run_body('Q=New Query("SELECT Ref FROM Document.Invoice.Lines"); SetSafeMode(True); Q.Execute();')
    def test_empty_section(self):
        _,out=self.run_body('D.Lines.Clear(); D.Write(); Q=New Query("SELECT Ref FROM Document.Invoice.Lines"); Message(Q.Execute().Unload().Count());');self.assertEqual(out,['0'])
    def test_russian(self):
        _,out=self.run_body('Q=New Query("ВЫБРАТЬ НомерСтроки КАК N ИЗ Документ.Invoice.Lines УПОРЯДОЧИТЬ ПО НомерСтроки"); S=Q.Execute().Select(); S.Next(); Message(S.N);');self.assertEqual(out,['1'])
    def test_transaction_not_committed(self):
        _,out=self.run_body('BeginTransaction(); D.Lines.Clear(); D.Write(); Q=New Query("SELECT COUNT(*) AS N FROM Document.Invoice.Lines"); S=Q.Execute().Select(); S.Next(); Message(S.N); RollbackTransaction(); S=Q.Execute().Select(); S.Next(); Message(S.N);');self.assertEqual(out,['0','2'])
    def test_failed_package_keeps_temp(self):
        _,out=self.run_body('M=New TempTablesManager; Q=New Query("SELECT Ref AS R INTO T FROM Document.Invoice.Lines"); Q.TempTablesManager=M; Q.Execute(); Q.Text="DESTROY T; SELECT Missing FROM Document.Invoice.Lines"; Try Q.Execute(); Except EndTry; Q.Text="SELECT R FROM T"; Message(Q.Execute().Unload().Count());');self.assertEqual(out,['2'])
