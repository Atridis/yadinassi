"""Header-only source queries validate section storage without detached row construction."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_source_document_sections import package
from yadinassi.configuration.configuration_source_runtime import SourceApplication
import yadinassi.db.document.source_document_section_store as storage
from yadinassi.temporal.dates import BSLDate


class SourceSectionQueryMaterializationTests(unittest.TestCase):
    def test_header_query_does_not_materialize_unused_section_rows(self):
        body=('A=New Array; BeginTransaction(); For I=1 To 4 Do '
              'D=Documents.Invoice.CreateDocument(); D.Number=String(I); D.Date=Date(2026,1,1); '
              'For J=1 To 16 Do D.Lines.Add().Flag=True; EndDo; D.Write(); A.Add(D.Ref); EndDo; CommitTransaction(); '
              'Message("header"); Q=New Query("SELECT Number FROM Document.Invoice"); '
              'S=Q.Execute().Select(); R=0; While S.Next() Do R=R+Number(S.Number); EndDo; Message(R); '
              'Message("point"); Q=New Query("SELECT Number FROM Document.Invoice WHERE Ref=&Wanted"); '
              'Q.SetParameter("Wanted",D.Ref); S=Q.Execute().Select(); S.Next(); Message(S.Number); '
              'Message("batch"); Q=New Query("SELECT Number FROM Document.Invoice WHERE Ref IN (&Wanted)"); '
              'Q.SetParameter("Wanted",A); S=Q.Execute().Select(); R=0; While S.Next() Do R=R+Number(S.Number); EndDo; Message(R); '
              'BeginTransaction(); Message("section"); Q=New Query("SELECT Flag, LineNumber FROM Document.Invoice.Lines"); '
              'S=Q.Execute().Select(); R=0; While S.Next() Do If S.Flag Then R=R+S.LineNumber; EndIf; EndDo; '
              'Message(R); Message(TransactionActive()); RollbackTransaction(); Message("done");')
        original=storage.decode_section
        with tempfile.TemporaryDirectory() as tmp:
            phase=None;out=[];observed={}
            def output(message):
                nonlocal phase
                if message in ('header','point','batch','section','done'):
                    phase=message;observed[phase]=[]
                else:out.append(message)
            def decode(*args,**kwargs):
                result=original(*args,**kwargs)
                if phase in ('header','point','batch','section'):
                    observed[phase].append(None if result is None else len(result))
                return result
            with closing(SourceApplication(package(body),scratch_database=Path(tmp)/'db.sqlite',
                                           source_document_sections=True,output=output)) as app:
                with patch.object(storage,'decode_section',decode):
                    self.assertTrue(app.start())
                self.assertEqual(out,['10','4','10','544','Да'])
                self.assertEqual(observed['section'],[16]*4)
                self.assertEqual(observed['header'],[None]*4)
                self.assertEqual(observed['point'],[None])
                self.assertEqual(observed['batch'],[None]*4)
                self.assertFalse(app.constant_store.transaction_active)

    def test_both_query_shapes_reject_bad_sections_and_rollback_transaction(self):
        for damage,expected in (('missing','section inventory integrity'),
                                ('canonical','section canonical integrity'),
                                ('type','constant storage integrity')):
            for query in ('SELECT Number FROM Document.Invoice','SELECT Flag FROM Document.Invoice.Lines'):
                with self.subTest(damage=damage,query=query),tempfile.TemporaryDirectory() as tmp:
                    body=('BeginTransaction(); D=Documents.Invoice.CreateDocument(); D.Number="B"; '
                          'D.Date=Date(2026,1,1); D.Lines.Add().Flag=True; D.Write(); '
                          'Try Q=New Query("'+query+'"); Q.Execute(); Message("incorrect-success"); '
                          'Except Message(ErrorDescription()); Message(TransactionActive()); EndTry;')
                    out=[];path=Path(tmp)/'db.sqlite'
                    with closing(SourceApplication(package(body),scratch_database=path,
                                                   source_document_sections=True,output=out.append)) as app:
                        store=app.constant_store
                        store.write_document_bundle('Invoice',uuid4(),0,
                            dict(number='A',date=BSLDate(0),deletionmark=False,posted=False),
                            {'lines':({'flag':True},)})
                        with closing(sqlite3.connect(path)) as db,db:
                            if damage=='missing':db.execute('DELETE FROM source_document_section')
                            elif damage=='canonical':db.execute("UPDATE source_document_section SET payload=payload||' '")
                            else:db.execute('UPDATE source_document_section SET payload=?',('[[["boolean",7]]]',))
                        self.assertTrue(app.start())
                        self.assertEqual(len(out),2)
                        self.assertIn(expected,out[0])
                        self.assertEqual(out[1],'Нет')
                        self.assertFalse(store._connection.in_transaction)
                        self.assertEqual(store._connection.execute('SELECT number FROM source_document_record').fetchall(),[('A',)])
