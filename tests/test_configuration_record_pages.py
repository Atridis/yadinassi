"""Сквозные страницы списков: реальные backend/replicas, не browser evidence."""
from contextlib import closing
from uuid import uuid4
import unittest
import test_configuration_inventory_app as helpers
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.catalog.catalog_backend import CatalogDraft,CatalogKey

class ConfigurationRecordPagesTests(unittest.TestCase):
    setUp=helpers.InventoryApplicationTests.setUp
    rpc=helpers.InventoryApplicationTests.rpc
    open=helpers.InventoryApplicationTests.open
    event=helpers.InventoryApplicationTests.event
    def seed(self,count,prefix='X'):
        with closing(SQLiteDBContext(self.path)) as context:
            schema=next(s for s in self.config.catalogs if s.name=='Warehouses')
            with closing(context.backend.begin_write(uuid4())) as view:
                for n in range(count):
                    view.create(CatalogDraft(CatalogKey(context.backend.database_id,schema.identity,uuid4()),
                        prefix+str(n).zfill(4),prefix+' warehouse '+str(n),False,(),()))
                view.commit()
    def listing(self):
        entry=self.app.names['catalog.warehouses.form.card']
        return self.rpc('catalog',entry=entry)['state']['catalog']
    def next_page(self,catalog):
        return self.rpc('catalogPage',entry=catalog['entry'],snapshot=catalog['navigation']['snapshot'],
            cursor=catalog['navigation']['next'])['state']['catalog']
    def test_large_list_pages_revoke_old_keys_without_reuse(self):
        self.seed(260);first=self.listing();self.assertEqual(first['navigation']['total'],261)
        self.assertEqual(len(first['rows']),50)
        second=self.next_page(first);self.assertEqual(second['navigation']['page'],2)
        self.assertEqual(len(self.broker.records),50)
        self.assertFalse(set(r['key'] for r in first['rows'])&set(r['key'] for r in second['rows']))
        denied=self.broker.exchange({'operation':'create','session':'','payload':{'entry':first['entry'],
            'parameters':{},'record':first['rows'][0]['key']}})
        self.assertEqual(denied,{'error':'invalid_record'})
    def test_list_above_old_limit_can_filter_and_open_last_record(self):
        self.seed(8192)
        first=self.listing()
        self.assertEqual(first['navigation']['total'],8193)
        self.assertEqual(first['navigation']['pages'],164)
        self.assertEqual(len(first['rows']),50)
        entry=first['entry'];nav=first['navigation']
        selected=self.rpc('catalogFilter',entry=entry,snapshot=nav['snapshot'],
                          query='X8191',order='code')['state']['catalog']
        self.assertEqual([row['code'] for row in selected['rows']],['X8191'])
        sid=self.open('Catalog.Warehouses.Form.Card',record=selected['rows'][0]['key'],request='large-list')
        self.assertEqual(self.broker.objects[sid].object.get_member('Code'),'X8191')
        answer=self.broker.exchange({'operation':'catalogPage','session':'','payload':{'entry':entry,
            'snapshot':nav['snapshot'],'cursor':nav['next']}})
        self.assertEqual(answer,{'error':'catalog_unavailable'})

    def test_catalog_and_document_filters_reuse_admitted_immutable_rows(self):
        from datetime import datetime
        from uuid import UUID
        from unittest.mock import patch
        from yadinassi.db.document.document_backend import DocumentDraft, DocumentKey
        from yadinassi.ui import record_pages

        self.seed(63)
        with closing(SQLiteDBContext(self.path)) as context:
            schema=next(s for s in self.config.documents if s.name=='Receipt')
            values=tuple(CatalogKey(context.backend.database_id,f.target_catalog_id,UUID(int=0))
                         for f in schema.fields)
            for n in range(64):
                with closing(context.backend.begin_document_write(uuid4())) as view:
                    view.create(DocumentDraft(DocumentKey(context.backend.database_id,schema.identity,uuid4()),
                        'R'+str(n).zfill(4),datetime(2024,1,1+n%3),False,values,()))
                    view.commit()

        for form, query, order, column in (
                ('catalog.warehouses.form.card','X0062','code','code'),
                ('document.receipt.form.card','R0063','number','number')):
            with self.subTest(form=form):
                entry=self.app.names[form]
                with patch.object(record_pages,'_row',wraps=record_pages._row) as validate, \
                        patch.object(self.broker.record_pages,'_project',
                                     wraps=self.broker.record_pages._project) as project:
                    first=self.rpc('catalog',entry=entry)['state']['catalog']
                    self.assertEqual(first['navigation']['total'],64)
                    capture_checks=validate.call_count
                    capture_projections=project.call_count
                    validate.reset_mock()
                    filtered=self.rpc('catalogFilter',entry=entry,snapshot=first['navigation']['snapshot'],
                                      query=query,order=order)['state']['catalog']
                    self.assertEqual(filtered['navigation']['total'],1)
                    self.assertEqual([row[column] for row in filtered['rows']],[query])
                    if column=='number':
                        filtered=self.rpc('catalogFilter',entry=entry,snapshot=filtered['navigation']['snapshot'],
                            query='',order=order,filters={'deletion':'unmarked','posting':'unposted',
                                'dateFrom':'2024-01-02','dateTo':'2024-01-02','descending':True})['state']['catalog']
                        self.assertEqual(filtered['navigation']['total'],21)
                        self.assertEqual([row['number'] for row in filtered['rows']],
                                         ['R'+str(n).zfill(4) for n in range(61,0,-3)])
                    self.assertEqual((capture_checks,validate.call_count,capture_projections),(64,0,1))
                self.assertIsNone(self.broker.record_context.backend._active)

    def test_saved_second_page_refresh_preserves_other_draft(self):
        self.seed(60);second=self.next_page(self.listing());record=second['rows'][0]['key']
        sid=self.open('Catalog.Warehouses.Form.Card',record=record,request='edit-page2')
        other=self.open('Catalog.Products.Form.Card',request='retained-draft')
        self.event(other,'change',control='DescriptionInput',value='unsaved draft')
        self.event(sid,'change',control='DescriptionInput',value='updated second-page warehouse')
        self.event(sid,control='SaveButton')
        self.assertFalse(self.broker.objects[sid].pending_refresh)
        self.assertEqual(self.app.catalog['navigation']['page'],2)
        self.assertTrue(any(r['description']=='updated second-page warehouse' for r in self.app.catalog['rows']))
        self.assertIn(other,self.app.sessions)
        self.assertIn('unsaved draft',str(self.app.sessions[other][0]._snapshot()))
    def test_search_snapshot_is_stable_until_explicit_refresh(self):
        self.seed(60);first=self.listing();nav=first['navigation']
        filtered=self.rpc('catalogFilter',entry=first['entry'],snapshot=nav['snapshot'],query='X warehouse 5',order='description')['state']['catalog']
        self.assertEqual(filtered['navigation']['total'],11)
        self.seed(1,prefix='X warehouse 5')
        self.assertEqual(self.app.catalog['navigation']['total'],11)
        refreshed=self.listing();self.assertEqual(refreshed['navigation']['total'],12)
        self.assertEqual(refreshed['navigation']['query'],'X warehouse 5')
    def test_retired_page_cursor_is_bounded_refusal(self):
        self.seed(60);first=self.listing();self.next_page(first)
        answer=self.broker.exchange({'operation':'catalogPage','session':'','payload':{'entry':first['entry'],
            'snapshot':first['navigation']['snapshot'],'cursor':first['navigation']['next']}})
        self.assertEqual(answer,{'error':'catalog_unavailable'})
    def test_document_pages_search_and_open_use_current_storage(self):
        from datetime import datetime
        from yadinassi.db.document.document_backend import DocumentDraft,DocumentKey
        from uuid import UUID
        with closing(SQLiteDBContext(self.path)) as context:
            schema=next(s for s in self.config.documents if s.name=='Receipt')
            values=tuple(CatalogKey(context.backend.database_id,f.target_catalog_id,UUID(int=0)) for f in schema.fields)
            for n in range(51):
                with closing(context.backend.begin_document_write(uuid4())) as view:
                    view.create(DocumentDraft(DocumentKey(context.backend.database_id,schema.identity,uuid4()),
                        'R'+str(n).zfill(4),datetime(2024,1,1),False,values,()))
                    view.commit()
        entry=self.app.names['document.receipt.form.card']
        first=self.rpc('catalog',entry=entry)['state']['catalog'];self.assertEqual(first['navigation']['total'],51)
        page=self.next_page(first);self.assertEqual(page['navigation']['page'],2);self.assertEqual(len(page['rows']),1)
        sid=self.open('Document.Receipt.Form.Card',record=page['rows'][0]['key'],request='document-page2')
        self.assertEqual(self.broker.objects[sid].object.get_member('Number'),'R0050')
        filtered=self.rpc('catalogFilter',entry=entry,snapshot=page['navigation']['snapshot'],query='R000',order='number')['state']['catalog']
        self.assertEqual(filtered['navigation']['total'],10)
        bounded=self.rpc('catalogFilter',entry=entry,snapshot=filtered['navigation']['snapshot'],
            query='',order='date',filters={'deletion':'unmarked','posting':'unposted',
                'dateFrom':'2024-01-02','dateTo':'2024-01-31','descending':True})['state']['catalog']
        self.assertEqual(bounded['navigation']['total'],0)
        refreshed=self.rpc('catalog',entry=entry)['state']['catalog']
        self.assertEqual(refreshed['navigation']['filters'],bounded['navigation']['filters'])
        self.assertEqual(refreshed['navigation']['total'],0)

    def test_filters_survive_save_refresh_and_reset_revokes_old_targets(self):
        self.seed(2)
        first=self.listing()
        filters={'deletion':'unmarked','posting':'all','dateFrom':'','dateTo':'','descending':True}
        selected=self.rpc('catalogFilter',entry=first['entry'],snapshot=first['navigation']['snapshot'],
            query='X',order='code',filters=filters)['state']['catalog']
        self.assertEqual([r['code'] for r in selected['rows']],['X0001','X0000'])
        sid=self.open('Catalog.Warehouses.Form.Card',record=selected['rows'][0]['key'],request='filtered-save')
        self.event(sid,'change',control='DescriptionInput',value='changed under filter')
        self.event(sid,control='SaveButton')
        self.assertEqual(self.app.catalog['navigation']['filters'],filters)
        self.assertEqual(self.app.catalog['navigation']['query'],'X')
        self.assertTrue(any(r['description']=='changed under filter' for r in self.app.catalog['rows']))
        refreshed=self.listing()
        self.assertEqual(refreshed['navigation']['filters'],filters)
        old=refreshed['navigation']['snapshot']
        reset=self.rpc('catalogFilter',entry=first['entry'],snapshot=old,query='',order='code')['state']['catalog']
        self.assertNotIn('filters',reset['navigation'])
        self.assertEqual(reset['navigation']['total'],3)
        denied=self.broker.exchange({'operation':'catalogFilter','session':'','payload':{
            'entry':first['entry'],'snapshot':old,'query':'','order':'code','filters':filters}})
        self.assertEqual(denied,{'error':'catalog_unavailable'})

    def test_external_delete_before_open_is_safe_refusal(self):
        import sqlite3
        from yadinassi.db.sqlite.sqlite_catalog import quote_identifier
        self.seed(1);listing=self.listing()
        row=next(r for r in listing['rows'] if r['code']=='X0000')
        with closing(SQLiteDBContext(self.path)) as context:
            schema=next(s for s in self.config.catalogs if s.name=='Warehouses')
            table=quote_identifier(context.backend._layout.table_name(schema.identity))
        # A separate writer edits only this test's freshly generated database.
        from yadinassi.db.sqlite.sqlite_query_indexes import register_query_collations
        with closing(sqlite3.connect(self.path)) as writer, writer:
            register_query_collations(writer)
            writer.execute('DELETE FROM '+table+' WHERE code=?',('X0000',))
        result=self.app.exchange({'jsonrpc':'2.0','id':1,'method':'application.openRecord',
            'params':{'entry':listing['entry'],'record':row['key'],'request':'deleted-record'}})['result']
        self.assertEqual(result['error'],'invalid_record')
        self.assertIsNone(result['session']);self.assertFalse(self.app.uncertain)

    def test_http_page_filter_and_transport_guards(self):
        from http.client import HTTPConnection
        from threading import Thread
        from yadinassi.ui.configuration_app import ConfigurationHandler
        from yadinassi.ui.local_app import LocalUIServer
        from yadinassi.ui.protocol import encode_line, decode_line
        self.seed(50)
        server=LocalUIServer(self.app,handler=ConfigurationHandler)
        thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            def call(method,params,*,origin=None,status=200,body=None):
                connection=HTTPConnection(*server.server_address,timeout=10)
                try:
                    if body is None:
                        body=encode_line({'jsonrpc':'2.0','id':1,'method':'application.'+method,'params':params})
                    connection.request('POST','/rpc',body,
                        {'Origin':origin or server.origin,'Content-Type':'application/x-ndjson','X-Yadinassi-Session':server.token})
                    response=connection.getresponse();raw=response.read();self.assertEqual(response.status,status)
                    return decode_line(raw)['result'] if status==200 else None
                finally:connection.close()
            entry=self.app.names['catalog.warehouses.form.card']
            first=call('catalog',{'entry':entry})['state']['catalog'];nav=first['navigation']
            page_params={'entry':entry,'snapshot':nav['snapshot'],'cursor':nav['next']}
            call('catalogPage',page_params,origin='https://untrusted.invalid',status=403,body=b'')
            call('catalogUnknown',page_params,status=400)
            page=call('catalogPage',page_params)['state']['catalog'];self.assertEqual(page['navigation']['page'],2)
            filtered=call('catalogFilter',{'entry':entry,'snapshot':page['navigation']['snapshot'],'query':'X0049','order':'code'})
            self.assertIsNone(filtered['error']);self.assertEqual(filtered['state']['catalog']['navigation']['total'],1)
            self.assertEqual(filtered['state']['catalog']['rows'][0]['code'],'X0049')
        finally:
            server.shutdown();server.server_close();thread.join(10)
