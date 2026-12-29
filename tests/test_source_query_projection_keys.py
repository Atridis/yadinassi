"""Source SQL result projection keys belong to the schema, not each data row."""
import cProfile
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from uuid import NAMESPACE_URL,uuid5

from test_source_definition_inventory import mixed
from yadinassi.configuration.configuration_source import import_source
from yadinassi.configuration.configuration_source_runtime import SourceApplication

def fixture(rows,width):
    files={f.path:f.content for f in mixed(1).files}
    def attrs(owner):
        return ''.join(f'<Attribute uuid="{uuid5(NAMESPACE_URL,owner+"/F"+str(i))}"><Properties><Name>F{i}</Name><Type><v8:Type>xs:boolean</v8:Type></Type></Properties></Attribute>' for i in range(width))
    for path in ('Catalogs/Items0.xml','Documents/Invoice0.xml'):
        files[path]=files[path].replace(b'</ChildObjects>',attrs(path).encode()+b'</ChildObjects>')
    section=f'<TabularSection uuid="{uuid5(NAMESPACE_URL,"Invoice/Lines")}"><Properties><Name>Lines</Name></Properties><ChildObjects>{attrs("Lines")}</ChildObjects></TabularSection>'
    files['Documents/Invoice0.xml']=files['Documents/Invoice0.xml'].replace(b'</ChildObjects>',section.encode()+b'</ChildObjects>')
    assignment=lambda name:''.join(f'{name}.F{i}={"True" if i%2==0 else "False"}; ' for i in range(width))
    body=('BeginTransaction(); For I=1 To '+str(rows)+' Do '
          'C=Catalogs.Items0.CreateItem(); C.Code=String(I); C.Description="cat"; C.Flag=True; '+assignment('C')+'C.Write(); '
          'D=Documents.Invoice0.CreateDocument(); D.Number=String(I); D.Date=Date(2026,1,1); D.Flag=True; '+assignment('D')+
          'L=D.Lines.Add(); '+assignment('L')+'L=D.Lines.Add(); '+assignment('L')+'D.Write(); EndDo; CommitTransaction(); ')
    fields=', '.join(f'F{i}' for i in range(width))
    predicate=' And '.join(f'({"S.F"+str(i) if i%2==0 else "Not S.F"+str(i)})' for i in range(width)) or 'True'
    def scan(table,extra,control):
        return ('Q=New Query("SELECT '+fields+', '+extra+' FROM '+table+'"); S=Q.Execute().Select(); R=0; '
                'While S.Next() Do If '+predicate+' And ('+control+') Then R=R+1; EndIf; EndDo; Message(R); ')
    body+=scan('Catalog.Items0','Code AS A, Код AS B, Description AS C, Наименование AS D, Ref AS E, Ссылка AS G',
               'S.A=S.B And S.C=S.D And S.C="cat" And S.E=S.G')
    body+=scan('Document.Invoice0','Number AS A, Номер AS B, Date AS C, Дата AS D, Ref AS E, Ссылка AS G',
               'S.A=S.B And S.C=S.D And S.E=S.G')
    body+=scan('Document.Invoice0.Lines','LineNumber AS A, НомерСтроки AS B, Ref AS E, Ссылка AS G',
               'S.A=S.B And S.E=S.G And (S.A=1 Or S.A=2)')
    files['Ext/SessionModule.bsl']=('Procedure SessionParametersSetting(Names) '+body+' EndProcedure').encode()
    return import_source(files)


class SourceQueryProjectionKeysTests(unittest.TestCase):
    def test_schema_name_resolution_is_independent_of_result_row_count(self):
        counts=[]
        for rows in (1,32):
            with self.subTest(rows=rows),tempfile.TemporaryDirectory() as tmp:
                out=[]
                with closing(SourceApplication(fixture(rows,16),scratch_database=Path(tmp)/'db.sqlite',
                                               source_document_sections=True,output=out.append)) as app:
                    profile=cProfile.Profile()
                    self.assertTrue(profile.runcall(app.start))
                    self.assertEqual(out,[str(rows),str(rows),str(2*rows)])
                    counts.append(sum(call.callcount for stat in profile.getstats()
                                      if hasattr(stat.code,'co_name') and stat.code.co_name=='read'
                                      and stat.code.co_filename.endswith('source_catalog_queries.py')
                                      for call in stat.calls or () if isinstance(call.code,str)
                                      and ('casefold' in call.code or 'title' in call.code)))
        self.assertEqual(len(counts),2)
        self.assertEqual(counts[0],counts[1])

    def test_output_alias_shadowing_and_empty_section_keep_original_projection(self):
        from test_source_document_sections import package
        body=(
            'D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1); D.Write(); '
            'D=Documents.Invoice.CreateDocument(); D.Number="B"; D.Date=Date(2026,1,2); D.Lines.Add().Flag=True; D.Write(); '
            'Q=New Query("SELECT Number AS Date, Date AS Number FROM Document.Invoice ORDER BY Date"); '
            'S=Q.Execute().Select(); S.Next(); Message(S.Date); Message(S.Number=Date(2026,1,1)); '
            'S.Next(); Message(S.Date); Message(S.Number=Date(2026,1,2)); Message(S.Next()); '
            'Q=New Query("SELECT Ref, LineNumber AS A, НомерСтроки AS B, Flag FROM Document.Invoice.Lines"); '
            'S=Q.Execute().Select(); S.Next(); Message(S.Ref=D.Ref); Message(S.A=S.B); Message(S.Flag); Message(S.Next());')
        with tempfile.TemporaryDirectory() as tmp:
            out=[]
            with closing(SourceApplication(package(body),scratch_database=Path(tmp)/'db.sqlite',
                                           source_document_sections=True,output=out.append)) as app:
                self.assertTrue(app.start())
                self.assertEqual(out,['A','Да','B','Да','Нет','Да','Да','Да','Нет'])
