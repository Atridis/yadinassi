"""Record identity decoding is shared by ordinary source object/query reads."""
import cProfile
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from uuid import UUID

from test_source_definition_inventory import mixed
from yadinassi.configuration.configuration_source import import_source
from yadinassi.configuration.configuration_source_runtime import SourceApplication

def fixture(n):
    files={f.path:f.content for f in mixed(1).files}
    body=('BeginTransaction(); For I=1 To '+str(n)+' Do '
          'C=Catalogs.Items0.CreateItem(); C.Code=String(I); C.Flag=True; C.Write(); '
          'D=Documents.Invoice0.CreateDocument(); D.Number=String(I); D.Date=Date(2026,1,1); D.Flag=True; D.Write(); '
          'EndDo; CommitTransaction(); '
          'Q=New Query("SELECT Flag FROM Catalog.Items0"); S=Q.Execute().Select(); R=0; '
          'While S.Next() Do If S.Flag Then R=R+1; EndIf; EndDo; Message(R); '
          'Q=New Query("SELECT Flag FROM Document.Invoice0"); S=Q.Execute().Select(); R=0; '
          'While S.Next() Do If S.Flag Then R=R+1; EndIf; EndDo; Message(R);')
    files['Ext/SessionModule.bsl']=('Procedure SessionParametersSetting(Names) '+body+' EndProcedure').encode()
    return import_source(files)


class SourceRecordUUIDReadTests(unittest.TestCase):
    def test_query_read_decodes_each_persisted_uuid_once(self):
        rows=64
        for flags in ({'source_document_records':True},{'source_document_sections':True}):
            with self.subTest(flags=flags),tempfile.TemporaryDirectory() as tmp:
                out=[]
                with closing(SourceApplication(fixture(rows),scratch_database=Path(tmp)/'db.sqlite',
                                               output=out.append,**flags)) as app:
                    profiler=cProfile.Profile()
                    self.assertTrue(profiler.runcall(app.start))
                    self.assertEqual(out,[str(rows)]*2)
                    counts={}
                    for stat in profiler.getstats():
                        code=stat.code
                        if hasattr(code,'co_name') and code.co_name in ('_read_catalog_rows','_read_document_rows'):
                            calls=sum(call.callcount for call in (stat.calls or ()) if call.code is UUID.__init__.__code__)
                            if calls:
                                counts[code.co_name]=counts.get(code.co_name,0)+calls
                    self.assertEqual(counts,{'_read_catalog_rows':rows,'_read_document_rows':rows})

    def test_query_returns_live_reference_and_rejects_noncanonical_identity(self):
        import sqlite3
        from yadinassi.temporal.dates import BSLDate

        identity=UUID('abcdefab-1234-1234-1234-123456789abc')
        for family,table,flags in (
            ('Catalog.Items0','source_catalog_record',{'source_catalog_records':True}),
            ('Document.Invoice0','source_document_record',{'source_document_records':True}),
            ('Document.Invoice0','source_document_record',{'source_document_sections':True}),
        ):
            files={f.path:f.content for f in mixed(1).files}
            files['Ext/SessionModule.bsl']=(
                'Procedure SessionParametersSetting(Names) Try '
                'Q=New Query("SELECT Ref, Flag FROM '+family+'"); S=Q.Execute().Select(); '
                'S.Next(); Message(S.Ref.IsEmpty()); Message(S.Flag); '
                'Except Message("refused"); EndTry; EndProcedure').encode()
            config=import_source(files)
            for stored in (str(identity),str(identity).upper(),str(UUID(int=0)),'g'*36):
                with self.subTest(family=family,flags=flags,stored=stored),tempfile.TemporaryDirectory() as tmp:
                    path=Path(tmp)/'db.sqlite';out=[]
                    with closing(SourceApplication(config,scratch_database=path,output=out.append,**flags)) as app:
                        store=app.constant_store
                        if family.startswith('Catalog'):
                            store.write_record('Items0',identity,0,dict(code='A',description='',deletionmark=False,flag=True))
                        elif 'source_document_sections' in flags:
                            store.write_document_bundle('Invoice0',identity,0,dict(number='A',date=BSLDate(0),deletionmark=False,posted=False,flag=True),{})
                        else:
                            store.write_document('Invoice0',identity,0,dict(number='A',date=BSLDate(0),deletionmark=False,posted=False,flag=True))
                        if stored!=str(identity):
                            with closing(sqlite3.connect(path)) as db,db:
                                db.execute('UPDATE '+table+' SET record_identity=?',(stored,))
                        self.assertTrue(app.start())
                        self.assertEqual(out,['Нет','Да'] if stored==str(identity) else ['refused'])
