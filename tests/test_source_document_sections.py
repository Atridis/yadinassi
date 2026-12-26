"""v6 section aggregate persistence and owned row lifecycle."""
import unittest
from uuid import uuid4
import test_source_document_records as base
import test_source_catalog_definitions as catalog
from yadinassi.db.document.source_document_section_store import SourceDocumentSectionStore
from yadinassi.db.document.source_document_store import SourceDocumentStore
from yadinassi.db.document.source_document_definitions import source_document_definitions
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError

SECTION='<TabularSection uuid="00000000-0000-0000-0000-000000000099"><Properties><Name>Lines</Name></Properties><ChildObjects>'+catalog.attribute('Flag')+'</ChildObjects></TabularSection>'
def package(body='',children=SECTION,**kwargs):return base.package(body,children=children,**kwargs)
CREATE='D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1); '
class SourceDocumentSectionTests(unittest.TestCase):
    setUp=base.SourceDocumentRecordTests.setUp
    values=base.SourceDocumentRecordTests.values
    def store(self,source=None):
        store=SourceDocumentSectionStore.create(self.path,source or package());self.addCleanup(store.close);return store
    def run_body(self,body,children=SECTION):
        out=[];app=SourceApplication(package(CREATE+body,children=children),scratch_database=self.path,source_document_sections=True,output=out.append);self.addCleanup(app.close);app.start();return app,out
    def test_parser_v5_unchanged(self):
        definitions,errors=source_document_definitions(package());self.assertFalse(definitions);self.assertIn('invoice',errors)
    def test_parser_v6(self):
        definitions,errors=source_document_definitions(package(),allow_sections=True);self.assertFalse(errors);self.assertEqual(definitions['invoice'].sections[0].name,'Lines')
    def test_bundle_reopen(self):
        source=package();s=self.store(source);rid=uuid4();s.write_document_bundle('Invoice',rid,0,self.values(),{'lines':({'flag':True},)});s.close()
        other=SourceDocumentSectionStore.reopen(self.path,source);self.addCleanup(other.close);self.assertEqual(other.read_document_bundle('Invoice',rid)[3],{'lines':({'flag':True},)})
    def test_large_bundle_and_database_reopen(self):
        # 268k per section, 1.34M per document, 17M across the database.
        text_type = ('<v8:Type>xs:string</v8:Type><v8:StringQualifiers>'
                     '<v8:Length>2048</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength>'
                     '</v8:StringQualifiers>')
        names = [f'Part{i}' for i in range(5)]
        parts = ''.join(
            f'<TabularSection uuid="{uuid4()}"><Properties><Name>{name}</Name></Properties>'
            f'<ChildObjects>{catalog.attribute("Text" + name, text_type)}</ChildObjects></TabularSection>'
            for name in names
        )
        source = package(children=parts)
        store = self.store(source)
        sections = {name.lower(): ({('Text' + name).lower(): 'x' * 2048},) * 132
                    for name in names}
        for _ in range(13):
            rid = uuid4()
            store.write_document_bundle('Invoice', rid, 0, self.values(str(rid)[:8]), sections)
        count, total, maximum = store._connection.execute(
            'SELECT count(*), sum(length(payload)), max(length(payload)) FROM source_document_section'
        ).fetchone()
        self.assertEqual(count, 65)
        self.assertGreater(maximum, 262144)
        self.assertGreater(total, 16777216)
        store.close()
        other = SourceDocumentSectionStore.reopen(self.path, source)
        self.addCleanup(other.close)
        self.assertEqual(other.read_document_bundle('Invoice', rid)[3], sections)

    def test_more_than_16_sections_write_and_reopen(self):
        names = [f'Lines{i}' for i in range(17)]
        parts = ''.join(SECTION.replace('00000000-0000-0000-0000-000000000099',str(uuid4()))
                       .replace('<Name>Lines</Name>',f'<Name>{name}</Name>')
                        for name in names)
        # The source forms a unique field identity in every table.
        import re
        parts = re.sub(r'(<Attribute uuid=")[^"]+', lambda m: m[1]+str(uuid4()), parts)
        source=package(children=parts)
        definition,errors=source_document_definitions(source,allow_sections=True)
        self.assertFalse(errors)
        self.assertEqual([part.name for part in definition['invoice'].sections],names)
        store=self.store(source);rid=uuid4()
        expected={name.lower():({'flag':i%2==0},) for i,name in enumerate(names)}
        store.write_document_bundle('Invoice',rid,0,self.values(),expected);store.close()
        other=SourceDocumentSectionStore.reopen(self.path,source);self.addCleanup(other.close)
        self.assertEqual(other.read_document_bundle('Invoice',rid)[3],expected)

    def test_scalar_write_cannot_drop_sections(self):
        s=self.store()
        with self.assertRaises(ValueError):s.write_document('Invoice',uuid4(),0,self.values())
    def test_missing_field(self):
        s=self.store()
        with self.assertRaises(ValueError):s.write_document_bundle('Invoice',uuid4(),0,self.values(),{'lines':({},)})
        self.assertFalse(s.read_documents('Invoice'))
    def test_failed_bundle_rolls_outer(self):
        s=self.store();s.begin_transaction();s.write_document_bundle('Invoice',uuid4(),0,self.values(),{'lines':()})
        with self.assertRaises(ValueError):s.write_document_bundle('Invoice',uuid4(),0,self.values('B'),{'lines':({},)})
        self.assertFalse(s.transaction_active);self.assertFalse(s.read_documents('Invoice'))
    def test_revision(self):
        s=self.store();rid=uuid4();s.write_document_bundle('Invoice',rid,0,self.values(),{'lines':()});s.write_document_bundle('Invoice',rid,1,self.values(),{'lines':({'flag':False},)})
        with self.assertRaisesRegex(ValueError,'stale'):s.write_document_bundle('Invoice',rid,1,self.values(),{'lines':()})
        self.assertEqual(len(s.read_document_bundle('Invoice',rid)[3]['lines']),1)
    def test_bsl_cycle(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; Message(R.LineNumber); D.Write(); O=D.Ref.GetObject(); Message(O.Lines.Count()); Message(O.Lines.Get(0).Flag);');self.assertEqual(out,['1','1','Да'])
    def test_document_reads_admit_one_read_snapshot(self):
        from contextlib import ExitStack
        from unittest.mock import patch

        source=package(CREATE+
            'R=D.Lines.Add(); R.Flag=True; D.Write(); '
            'O=D.Ref.GetObject(); Message(O.Lines[0].Flag); O.Read(); Message(O.Number); '
            'Message(D.Ref.Number); S=Documents.Invoice.Select(); S.Next(); Message(S.Number); '
            'P=S.GetObject(); Message(P.Lines[0].Flag); '
            'BeginTransaction(); D.Lines[0].Flag=False; D.Write(); O.Read(); Message(O.Lines[0].Flag); '
            'S=Documents.Invoice.Select(); Message(S.Next()); '
            'Message(TransactionActive()); RollbackTransaction(); O.Read(); Message(O.Lines[0].Flag);')
        out=[]
        app=SourceApplication(source,scratch_database=self.path,source_document_sections=True,output=out.append)
        self.addCleanup(app.close)
        connection=app.constant_store._connection
        statements=[]; calls={}
        def track(fn,label):
            def read(store,*args,**kwargs):
                start=len(statements)
                active=store.transaction_active
                result=fn(store,*args,**kwargs)
                trace=statements[start:]
                checks=tuple(sum('FROM '+table in sql for sql in trace) for table in
                             ('sqlite_master','source_binding','constant_schema'))
                payloads=sum('payload' in sql and sql.startswith('SELECT ') and
                             ('SELECT record_identity,revision,payload' in sql or
                              'SELECT section_identity,payload' in sql or
                              'SELECT R.record_identity,S.section_identity,S.payload' in sql)
                             for sql in trace)
                calls.setdefault(label,[]).append((active,checks,trace.count('BEGIN'),
                                                   trace.count('BEGIN IMMEDIATE'),trace.count('ROLLBACK'),payloads))
                return result
            return read
        connection.set_trace_callback(statements.append)
        try:
            with ExitStack() as stack:
                for name in ('read_documents','read_document_bundle'):
                    stack.enter_context(patch.object(SourceDocumentSectionStore,name,
                                        track(getattr(SourceDocumentSectionStore,name),name)))
                app.start()
        finally:
            connection.set_trace_callback(None)
        self.assertEqual(out,['Да','A','A','A','Да','Нет','Да','Да','Да'])
        own=(False,(1,1,1),1,0,1,2)
        active=(True,(1,1,1),0,0,0,2)
        for label,expected in (
            ('read_document_bundle',[own,own,own,active,own]),
            ('read_documents',[own,own,active]),
        ):
            with self.subTest(operation=label):
                self.assertEqual(calls[label],expected)
        self.assertFalse(app.constant_store.transaction_active)

    def test_public_document_reads_do_not_need_a_writer_reservation(self):
        from contextlib import closing
        import sqlite3
        for sections in (False,True):
            with self.subTest(sections=sections):
                rid=uuid4()
                body=(f'R=Documents.Invoice.GetRef(New UUID("{rid}")); '
                      'O=R.GetObject(); Message(O.Number); '
                      'S=Documents.Invoice.Select(); S.Next(); Message(S.Number); O.Read(); Message(O.Number);')
                if sections:
                    body+='Message(O.Lines[0].Flag);'
                    source=package(body)
                    store_type=SourceDocumentSectionStore
                else:
                    source=base.package(body)
                    store_type=SourceDocumentStore
                path=self.path.with_name('sections.sqlite' if sections else 'headers.sqlite')
                with closing(store_type.create(path,source)) as store:
                    if sections:
                        store.write_document_bundle('Invoice',rid,0,self.values(),{'lines':({'flag':True},)})
                    else:
                        store.write_document('Invoice',rid,0,self.values())
                out=[]
                app=SourceApplication(source,existing_scratch_database=path,output=out.append,
                                      **{'source_document_sections' if sections else 'source_document_records':True})
                self.addCleanup(app.close)
                app.constant_store._connection.execute('PRAGMA busy_timeout=0')
                with closing(sqlite3.connect(path,isolation_level=None)) as competing:
                    competing.execute('BEGIN IMMEDIATE')
                    try:
                        app.start()
                        self.assertEqual(out,['A','A','A','Да'] if sections else ['A','A','A'])
                        self.assertTrue(competing.in_transaction)
                        self.assertFalse(app.constant_store.transaction_active)
                    finally:
                        competing.execute('ROLLBACK')

    def test_bundle_read_admission_and_section_integrity_rollback(self):
        store=self.store()
        rid=uuid4()
        store.write_document_bundle('Invoice',rid,0,self.values(),{'lines':({'flag':True},)})
        for statement,message in (
            ("UPDATE source_binding SET source_sha256='wrong'",'binding'),
            ("DELETE FROM source_document_section",'section inventory integrity'),
        ):
            with self.subTest(statement=statement):
                store.begin_transaction()
                store._connection.execute(statement)
                with self.assertRaisesRegex(ValueError,message):
                    store.read_document_bundle('Invoice',rid)
                self.assertFalse(store.transaction_active)
                self.assertFalse(store._connection.in_transaction)
                self.assertEqual(store.read_document_bundle('Invoice',rid)[3],{'lines':({'flag':True},)})

    def test_find_rows_returns_separate_array_of_live_rows_in_order(self):
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Flag=True;
            B=D.Lines.Add(); B.Flag=False;
            C=D.Lines.Add(); C.Flag=True;
            Hits=D.Lines.НайтиСтроки(New Structure("fLAG", True));
            Message(Hits.Count());
            For Each Row In Hits Do
                Message(Row.LineNumber);
                D.Lines.Delete(Row);
            EndDo;
            Message(D.Lines.Count());
            D.Write();
            O=D.Ref.GetObject();
            Message(O.Lines[0].Flag);
            Message(O.Lines.FindRows(New Structure("Flag", True)).Count());
        """)
        self.assertEqual(out, ['2', '1', '2', '1', 'Нет', '0'])

    def test_find_rows_compares_integral_number_after_reload(self):
        number_type = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
                       '<v8:Digits>6</v8:Digits><v8:FractionDigits>2</v8:FractionDigits>'
                       '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Amount', number_type) + '</ChildObjects>')
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Flag=True; A.Amount=7;
            B=D.Lines.Add(); B.Flag=False; B.Amount=2+5;
            C=D.Lines.Add(); C.Flag=True; C.Amount=7.5;
            D.Write(); O=D.Ref.GetObject();
            Filter=New Structure("Amount,Flag", 7, True);
            Hits=O.Lines.FindRows(Filter);
            Message(Hits.Count());
            Message(Hits[0].LineNumber);
        """, children=children)
        self.assertEqual(out, ['1', '1'])

    def test_total_uses_only_the_selected_column_before_and_after_write(self):
        number_type = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
                       '<v8:Digits>6</v8:Digits><v8:FractionDigits>2</v8:FractionDigits>'
                       '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Amount', number_type) + '</ChildObjects>')
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Amount=0.99;
            B=D.Lines.Add(); B.Amount=0.02;
            C=D.Lines.Add(); C.Amount=-0.01;
            Message(D.Lines.Total("Amount")=1);
            Message(D.Lines.Итог("aMOUNT")=1);
            A.Flag=True; B.Flag=False; C.Flag=True;
            D.Write(); O=D.Ref.GetObject();
            Message(O.Lines.Total("Amount")=1);
            A.Amount=1.00;
            Message(D.Lines.Total("Amount")=1.01);
            Message(O.Lines.Итог("Amount")=1);
        """, children=children)
        self.assertEqual(out, ['Да'] * 5)

    def test_sort_number_is_stable_and_preserves_owned_rows(self):
        number_type = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
                       '<v8:Digits>6</v8:Digits><v8:FractionDigits>2</v8:FractionDigits>'
                       '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Amount', number_type) + '</ChildObjects>')
        _, out = self.run_body("""
            B=D.Lines.Add(); B.Amount=2.25; B.Flag=True;
            A=D.Lines.Add(); A.Amount=-1.00;
            C=D.Lines.Add(); C.Amount=2.25; C.Flag=False;
            D.Lines.Sort("amount ASC");
            Message(A.LineNumber=1 And B.LineNumber=2 And C.LineNumber=3);
            D.Lines.Сортировать("Amount Убыв");
            Message(B.LineNumber=1 And C.LineNumber=2 And A.LineNumber=3);
            A.Flag=False;
            D.Write(); O=D.Ref.GetObject();
            B=O.Lines[0]; C=O.Lines[1]; A=O.Lines[2];
            Try O.Lines.Sort("Missing"); Except Message("field"); EndTry;
            Try O.Lines.Sort("Amount WRONG"); Except Message("direction"); EndTry;
            Try O.Lines.Sort("Flag"); Except Message("type"); EndTry;
            Message(B.LineNumber=1 And C.LineNumber=2 And A.LineNumber=3);
            O.Lines.Sort("Amount");
            Message(A.LineNumber=1 And B.LineNumber=2 And C.LineNumber=3);
            P=D.Ref.GetObject();
            Message(P.Lines[0].Flag And P.Lines[2].Amount=-1);
            O.Lines.Delete(C);
            Message(O.Lines.Count()=2 And O.Lines[1].Flag);
        """, children=children)
        self.assertEqual(out, ['Да', 'Да', 'field', 'direction', 'type', 'Да', 'Да', 'Да', 'Да'])

    def test_sort_string_uses_stable_project_order(self):
        text_type = ('<v8:Type>xs:string</v8:Type><v8:StringQualifiers>'
                     '<v8:Length>16</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength>'
                     '</v8:StringQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Caption', text_type) + '</ChildObjects>')
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Caption="Ё"; A.Flag=True;
            B=D.Lines.Add(); B.Caption="ж"; B.Flag=False;
            C=D.Lines.Add(); C.Caption="ё"; C.Flag=False;
            E=D.Lines.Add(); E.Caption="е"; E.Flag=True;
            D.Lines.Sort("Caption");
            Message(E.LineNumber=1 And A.LineNumber=2 And C.LineNumber=3 And B.LineNumber=4);
            D.Lines.Сортировать("caption Убыв");
            Message(B.LineNumber=1 And A.LineNumber=2 And C.LineNumber=3 And E.LineNumber=4);
            D.Write(); O=D.Ref.GetObject();
            Message(O.Lines[1].Flag And Not O.Lines[2].Flag);
        """, children=children)
        self.assertEqual(out, ['Да'] * 3)

    def test_sort_dates_chronologically_and_preserves_ties(self):
        date_type = ('<v8:Type>xs:dateTime</v8:Type><v8:DateQualifiers>'
                     '<v8:DateFractions>DateTime</v8:DateFractions></v8:DateQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Moment', date_type) + '</ChildObjects>')
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Moment=Date(2026,12,17,8,15,1); A.Flag=True;
            B=D.Lines.Add(); B.Moment=Date(2026,12,17,8,15,0); B.Flag=False;
            C=D.Lines.Add(); C.Moment=Date(2026,12,17,8,15,1); C.Flag=False;
            E=D.Lines.Add(); E.Moment=Date(2025,12,31,23,59,59); E.Flag=True;
            D.Lines.Sort("Moment");
            Message(E.LineNumber=1 And B.LineNumber=2 And A.LineNumber=3 And C.LineNumber=4);
            D.Lines.Сортировать("moment Убыв");
            Message(A.LineNumber=1 And C.LineNumber=2 And B.LineNumber=3 And E.LineNumber=4);
            D.Write(); O=D.Ref.GetObject();
            Message(O.Lines[0].Flag And Not O.Lines[1].Flag);
            Message(O.Lines[2].Moment=Date(2026,12,17,8,15,0));
            O.Lines.Sort("Moment ASC");
            Message(O.Lines[0].Moment=Date(2025,12,31,23,59,59) And O.Lines[2].Flag);
        """, children=children)
        self.assertEqual(out, ['Да'] * 5)

    def test_sort_multiple_columns_preserves_ties_and_live_rows(self):
        text_type = ('<v8:Type>xs:string</v8:Type><v8:StringQualifiers>'
                     '<v8:Length>16</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength>'
                     '</v8:StringQualifiers>')
        number_type = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
                       '<v8:Digits>6</v8:Digits><v8:FractionDigits>2</v8:FractionDigits>'
                       '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')
        children = SECTION.replace('</ChildObjects>', catalog.attribute('Caption', text_type)
                                   + catalog.attribute('Amount', number_type) + '</ChildObjects>')
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Caption="Б"; A.Amount=2.25; A.Flag=True;
            B=D.Lines.Add(); B.Caption="а"; B.Amount=1.00; B.Flag=False;
            C=D.Lines.Add(); C.Caption="А"; C.Amount=3.00; C.Flag=True;
            E=D.Lines.Add(); E.Caption="А "; E.Amount=3.00; E.Flag=False;
            F=D.Lines.Add(); F.Caption="б"; F.Amount=10.00; F.Flag=False;
            Try D.Lines.Sort("Caption, Missing DESC"); Except Message("field"); EndTry;
            Message(A.LineNumber=1 And F.LineNumber=5);
            D.Lines.Сортировать(" caption Возр, Amount DESC ");
            Message(C.LineNumber=1 And E.LineNumber=2 And B.LineNumber=3
                    And F.LineNumber=4 And A.LineNumber=5);
            C.Flag=False; E.Flag=True;
            D.Write(); O=D.Ref.GetObject();
            Message(O.Lines[0].Amount=3 And Not O.Lines[0].Flag And O.Lines[1].Flag);
            O.Lines.Sort("Caption DESC, Amount ASC");
            Message(O.Lines[0].Amount=2.25 And O.Lines[1].Amount=10
                    And O.Lines[2].Amount=1 And Not O.Lines[3].Flag And O.Lines[4].Flag);
            P=D.Ref.GetObject();
            Message(P.Lines[0].Amount=3 And P.Lines[4].Amount=2.25);
        """, children=children)
        self.assertEqual(out, ['field'] + ['Да'] * 5)

    def test_find_rows_validates_column_before_scanning(self):
        _, out = self.run_body("""
            Try
                D.Lines.FindRows(New Structure("Missing", True));
            Except
                Message("unknown column");
            EndTry;
            Message(D.Lines.FindRows(New Structure("Flag", True)).Count());
        """)
        self.assertEqual(out, ['unknown column', '0'])

    def test_index(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; Message(D.Lines[0].Flag);');self.assertEqual(out,['Да'])
    def test_iteration(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; For Each L In D.Lines Do Message(L.Flag); EndDo;');self.assertEqual(out,['Да'])
    def test_delete_invalidates(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; D.Lines.Delete(R); Try Message(R.Flag); Except Message("detached"); EndTry; Message(D.Lines.Count());');self.assertEqual(out,['detached','0'])
    def test_clear_invalidates(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; D.Lines.Clear(); Try Message(R.Flag); Except Message("detached"); EndTry;');self.assertEqual(out,['detached'])
    def test_read_invalidates(self):
        _,out=self.run_body('R=D.Lines.Add(); R.Flag=True; D.Write(); Old=D.Lines; D.Read(); Try Old.Count(); Except Message("detached"); EndTry; Try Message(R.Flag); Except Message("row"); EndTry;');self.assertEqual(out,['detached','row'])
    def test_linenumber_readonly(self):
        with self.assertRaises(BSLError):self.run_body('R=D.Lines.Add(); R.LineNumber=2;')
    def test_missing_explicit(self):
        with self.assertRaises(BSLError):self.run_body('D.Lines.Add(); D.Write();')
    def test_safe_mode(self):
        with self.assertRaises(BSLError):self.run_body('S=D.Lines; SetSafeMode(True); S.Add();')
    def test_reorder_numbers(self):
        _,out=self.run_body('A=D.Lines.Add(); A.Flag=True; B=D.Lines.Add(); B.Flag=False; D.Lines.Delete(0); Message(B.LineNumber);');self.assertEqual(out,['1'])
    def test_line_numbers_follow_loaded_and_remaining_rows(self):
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Flag=True;
            B=D.Lines.Add(); B.Flag=False;
            C=D.Lines.Add(); C.Flag=True;
            D.Write(); O=D.Ref.GetObject();
            A=O.Lines[0]; B=O.Lines[1]; C=O.Lines[2];
            Message(C.LineNumber);
            O.Lines.Delete(B);
            Message(C.НомерСтроки);
            Try Message(B.LineNumber); Except Message("detached"); EndTry;
            O.Lines.Delete(0); Message(C.LineNumber);
            O.Lines.Clear(); R=O.Lines.Add(); Message(R.LineNumber);
        """)
        self.assertEqual(out, ['3', '2', 'detached', '1', '1'])

    def test_iteration_modification(self):
        _,out=self.run_body('A=D.Lines.Add(); A.Flag=True; B=D.Lines.Add(); B.Flag=False; Try For Each R In D.Lines Do D.Lines.Clear(); EndDo; Except Message("changed"); EndTry;');self.assertEqual(out,['changed'])
    def test_empty_bundle(self):
        _,out=self.run_body('D.Write(); O=D.Ref.GetObject(); Message(O.Lines.Count());');self.assertEqual(out,['0'])
    def test_upgrade_copy(self):
        old=self.path.with_name('v5.sqlite');source=package();s=SourceDocumentStore.create(old,source);s.close();before=old.read_bytes()
        SourceDocumentSectionStore.upgrade_copy(old,self.path);self.assertEqual(old.read_bytes(),before)
        s=SourceDocumentSectionStore.reopen(self.path,source);self.addCleanup(s.close);self.assertTrue(s.document('Invoice').sections)
