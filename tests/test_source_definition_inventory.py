"""XML source-definition scans on an actual mixed application startup."""
import cProfile
from pathlib import Path
import tempfile
import unittest
from uuid import UUID, uuid5, NAMESPACE_URL

from test_configuration_source_runtime import source
from test_source_session_parameters import declaration
from test_source_catalog_definitions import config as catalog_config
from test_source_document_records import package as document_package
from yadinassi.configuration.configuration_source import import_source
from yadinassi.configuration.configuration_source_runtime import SourceApplication

def mixed(n):
    cfg=source().files[0].content
    children=''.join(f'<{kind}>{prefix}{i}</{kind}>' for kind,prefix in (('Constant','Value'),('Catalog','Items'),('Document','Invoice')) for i in range(n))
    cfg=cfg.replace(b'</Configuration>',('<ChildObjects>'+children+'</ChildObjects></Configuration>').encode())
    cat_raw=next(f.content for f in catalog_config().files if f.path=='Catalogs/Items.xml')
    doc_raw=next(f.content for f in document_package().files if f.path=='Documents/Invoice.xml')
    files={'Configuration.xml':cfg,'Ext/ManagedApplicationModule.bsl':b''}
    for i in range(n):
        for kind,name,raw,old in (('Catalog','Items'+str(i),cat_raw,'Items'),('Document','Invoice'+str(i),doc_raw,'Invoice')):
            uid=str(uuid5(NAMESPACE_URL,kind+'/'+name))
            flag=str(uuid5(NAMESPACE_URL,kind+'/'+name+'/Flag'))
            old_id=b'00000000-0000-0000-0000-000000000002' if kind=='Catalog' else b'00000000-0000-0000-0000-000000000003'
            updated=raw.replace(old_id,uid.encode()).replace(('<Name>'+old+'</Name>').encode(),('<Name>'+name+'</Name>').encode())
            updated=updated.replace(b'</ChildObjects>',f'<Attribute uuid="{flag}"><Properties><Name>Flag</Name><Type><v8:Type>xs:boolean</v8:Type></Type></Properties></Attribute></ChildObjects>'.encode())
            files[kind+'s/'+name+'.xml']=updated
        files['Constants/Value'+str(i)+'.xml']=declaration('Value'+str(i),'<v8:Type>xs:boolean</v8:Type>').replace(b'SessionParameter',b'Constant')
    body=('Constants.Value0.Set(True); Message(Constants.Value0.Get()); '
          'C=Catalogs.Items0.CreateItem(); C.Code="A"; C.Flag=True; C.Write(); Message(C.Ref.GetObject().Flag); '
          'D=Documents.Invoice0.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1); D.Flag=True; D.Write(); Message(D.Ref.GetObject().Flag);')
    files['Ext/SessionModule.bsl']=('Procedure SessionParametersSetting(Names) '+body+' EndProcedure').encode()
    return import_source(files)


class SourceDefinitionInventoryTests(unittest.TestCase):
    def test_module_location_and_nonempty_policy_remain_per_declared_object(self):
        from yadinassi.configuration.configuration_source_constants import source_constant_definitions
        from yadinassi.db.catalog.source_catalog_definitions import source_catalog_definitions
        from yadinassi.db.document.source_document_definitions import source_document_definitions
        configuration=mixed(2)
        files={f.path:f.content for f in configuration.files}
        files.update({
            'Constants/Value0/Other/Unused.BSL':b'not empty',
            'Constants/Value1/Other/Unused.BSL':b'  ',
            'Catalogs/Items0/Other/ObjectModule.bsl':b'not empty',
            'Catalogs/Items1/Other/ObjectModule.bsl':b'  ',
            'Catalogs/Items1/Ext/ManagerModule.bsl':b'not BSL',
            'Documents/Invoice0/Other/ObjectModule.bsl':b'not empty',
            'Documents/Invoice1/Other/ObjectModule.bsl':b'  ',
            'Documents/Invoice1/Ext/ManagerModule.bsl':b'not BSL',
        })
        configuration=import_source(files)
        constants,errors,_=source_constant_definitions(configuration)
        self.assertFalse(errors)
        blockers={d.name:d.write_blockers for d in constants}
        self.assertEqual(blockers['Value0'],('constant module execution is not supported',))
        self.assertEqual(blockers['Value1'],())
        catalogs,errors=source_catalog_definitions(configuration)
        self.assertEqual(set(catalogs),{'items1'})
        self.assertIn('location unsupported',errors['items0'])
        self.assertIsNone(catalogs['items1'].object_module)
        documents,errors=source_document_definitions(configuration,allow_sections=True)
        self.assertEqual(set(documents),{'invoice1'})
        self.assertIn('module path unsupported',errors['invoice0'])
        self.assertIsNone(documents['invoice1'].object_module)

    def test_record_fields_and_sections_cannot_reuse_another_metadata_identity(self):
        from yadinassi.db.catalog.source_catalog_definitions import source_catalog_definitions
        from yadinassi.db.document.source_document_definitions import source_document_definitions
        configuration=mixed(2)
        files={f.path:f.content for f in configuration.files}
        identity=next(m.identity for m in configuration.metadata if m.name=='Value1')
        for family,name in (('Catalog','Items0'),('Document','Invoice0')):
            path=family+'s/'+name+'.xml'
            old=uuid5(NAMESPACE_URL,family+'/'+name+'/Flag')
            files[path]=files[path].replace(str(old).encode(),str(identity).encode())
        files['Documents/Invoice1.xml']=files['Documents/Invoice1.xml'].replace(b'</ChildObjects>',
            (f'<TabularSection uuid="{identity}"><Properties><Name>Lines</Name></Properties>'
             '<ChildObjects></ChildObjects></TabularSection></ChildObjects>').encode())
        configuration=import_source(files)
        catalogs,errors=source_catalog_definitions(configuration)
        self.assertEqual(set(catalogs),{'items1'})
        self.assertIn('identity/name collision',errors['items0'])
        documents,errors=source_document_definitions(configuration,allow_sections=True)
        self.assertFalse(documents)
        self.assertIn('identity/name collision',errors['invoice0'])
        self.assertIn('section identity/name collision',errors['invoice1'])

    def test_mixed_source_admission_indexes_module_paths_and_metadata_ids_once(self):
        configuration=mixed(64)
        with tempfile.TemporaryDirectory() as tmp:
            out=[]
            profiler=cProfile.Profile()
            profiler.enable()
            try:
                app=SourceApplication(configuration,scratch_database=Path(tmp)/'db.sqlite',
                                      source_document_sections=True,output=out.append)
            finally:
                profiler.disable()
            try:
                self.assertTrue(app.start())
                self.assertEqual(out,['Да']*3)
                # Count actual parser calls, not inferred timing. Python versions
                # with inlined comprehensions attribute them to the parent.
                parser_files=('configuration_source_constants.py',
                              'source_catalog_definitions.py','source_document_definitions.py')
                parser_names=('source_constant_definitions','source_catalog_definitions',
                              'source_document_definitions','<genexpr>','<listcomp>','<setcomp>')
                path_checks=uuid_hashes=0
                for stat in profiler.getstats():
                    code=stat.code
                    if not hasattr(code,'co_filename'):
                        continue
                    parser = code.co_filename.endswith(parser_files) and code.co_name in parser_names
                    inventory = code.co_filename.endswith('configuration_source.py') and code.co_name=='source_module_paths'
                    if not (parser or inventory):
                        continue
                    for call in stat.calls or ():
                        if isinstance(call.code,str) and ('startswith' in call.code or 'endswith' in call.code):
                            path_checks+=call.callcount
                        elif call.code is UUID.__hash__.__code__:
                            uuid_hashes+=call.callcount
                # Each parser may read the inventory once during creation.
                self.assertLessEqual(path_checks,5*len(configuration.files))
                self.assertLessEqual(uuid_hashes,16*len(configuration.metadata))
            finally:
                app.close()

    def test_source_creation_prepares_each_record_definition_once(self):
        for profile in ('source_catalog_records','source_document_records','source_document_sections'):
            with self.subTest(profile=profile),tempfile.TemporaryDirectory() as tmp:
                configuration=mixed(4)
                if profile=='source_catalog_records':
                    files={f.path:f.content for f in configuration.files}
                    body=files['Ext/SessionModule.bsl'].split(b'D=Documents.')[0]
                    files['Ext/SessionModule.bsl']=body+b'EndProcedure'
                    configuration=import_source(files)
                out=[]
                path=Path(tmp)/'db.sqlite'
                profiler=cProfile.Profile()
                app=profiler.runcall(SourceApplication,configuration,scratch_database=path,
                                     output=out.append,**{profile:True})
                try:
                    self.assertTrue(app.start())
                    expected={'source_constant_definitions':1,'source_catalog_definitions':1}
                    families=['catalog']
                    if profile!='source_catalog_records':
                        expected['source_document_definitions']=1
                        families.append('document')
                    self.assertEqual(out,['Да']*(len(families)+1))
                    counts={stat.code.co_name:stat.callcount for stat in profiler.getstats()
                            if hasattr(stat.code,'co_name') and stat.code.co_name in expected}
                    self.assertEqual(counts,expected)
                    for family in families:
                        store=app.constant_store
                        self.assertEqual(tuple(store._connection.execute(
                            'SELECT identity,name,definition FROM source_'+family+'_schema ORDER BY identity')),
                            getattr(store,'_'+family+'_rows'))
                finally:
                    app.close()
                reopened=SourceApplication(configuration,existing_scratch_database=path,**{profile:True})
                try:
                    for family in families:
                        store=reopened.constant_store
                        self.assertEqual(tuple(store._connection.execute(
                            'SELECT identity,name,definition FROM source_'+family+'_schema ORDER BY identity')),
                            getattr(store,'_'+family+'_rows'))
                    self.assertTrue(reopened.constant_store.read_records('Items0')[0][2]['flag'])
                    if profile!='source_catalog_records':
                        self.assertTrue(reopened.constant_store.read_documents('Invoice0')[0][2]['flag'])
                finally:
                    reopened.close()

    def test_record_definition_failure_preserves_uncommitted_destination(self):
        import sqlite3
        from contextlib import closing
        from unittest.mock import patch
        configuration=mixed(2)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'db.sqlite'
            with patch('yadinassi.db.document.source_document_section_store._definitions',
                       side_effect=ValueError('definition preparation failed')):
                with self.assertRaisesRegex(ValueError,'definition preparation failed'):
                    SourceApplication(configuration,scratch_database=path,source_document_sections=True)
            # Creation never unlinks its destination on error. The uncommitted
            # DDL/rows must be rolled back and no writer reservation left open.
            self.assertTrue(path.is_file())
            with closing(sqlite3.connect(path,isolation_level=None,timeout=0)) as connection:
                connection.execute('BEGIN IMMEDIATE')
                self.assertEqual(connection.execute('SELECT name FROM sqlite_master').fetchall(),[])
                connection.execute('ROLLBACK')
