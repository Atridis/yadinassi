"""Operation-local existence batching preserves snapshot and error contracts."""
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
import sqlite3
import unittest
from uuid import uuid4

import test_inventory_reference_profile as fixtures
from yadinassi.db.catalog.catalog_backend import BackendError, CatalogKey
from yadinassi.db.document.document_backend import DocumentSelection, DocumentScanRequest
from yadinassi.db.sqlite.sqlite_catalog_layout import reference_presence, quote_identifier
from yadinassi.db.sqlite.sqlite_transactions import _accumulation_port


class InventoryReferenceBatchTests(unittest.TestCase):
    setUp = fixtures.InventoryRuntimeTests.setUp
    seed = fixtures.InventoryRuntimeTests.seed
    sql = fixtures.InventoryRuntimeTests.sql

    def document(self, count=64):
        self.seed()
        self.vm.execute('D=Documents.Receipt.CreateDocument(); D.Number="1"; '
            'D.Date=Date(2024,1,1); D.Warehouse=W.Ref; '
            f'For I=1 To {count} Do L=D.Lines.Add(); L.Product=P.Ref; '
            'L.Quantity=1; L.Amount=2; EndDo; D.Write(DocumentWriteMode.Posting);')
        return self.vm.execute('D')._key

    @staticmethod
    def lookups(trace):
        return [sql for sql in trace if sql.startswith(
            ('SELECT 1 FROM "catalog_', 'SELECT record_id FROM "catalog_'))
            and 'record_id' in sql]

    def test_movement_and_document_read_deduplicate_occurrences(self):
        key = self.document(256)
        with closing(self.backend.begin_read()) as base:
            port = _accumulation_port(base)
            trace = []; base._connection.set_trace_callback(trace.append)
            self.assertEqual(len(port.read(self.config.registers[0].identity,key).rows),256)
            self.assertEqual(len(self.lookups(trace)),2)  # Product + Warehouse, not 512.
        with closing(self.backend.begin_document_read()) as view:
            trace = []; view._connection.set_trace_callback(trace.append)
            self.assertEqual(len(view.read_document(key).tabular_sections[0].rows),256)
            self.assertEqual(len(self.lookups(trace)),2)

    def test_public_document_read_batches_distinct_references_to_sqlite_capacity(self):
        from unittest.mock import patch
        from yadinassi.db.sqlite import sqlite_catalog_layout

        self.seed()
        self.vm.execute(
            'D=Documents.Receipt.CreateDocument(); D.Number="1"; D.Date=Date(2024,1,1); D.Warehouse=W.Ref; '
            'BeginTransaction(); For I=1 To 300 Do P=Catalogs.Products.CreateItem(); '
            'P.Code="P"+String(I); P.Description="Product"; P.Write(); '
            'L=D.Lines.Add(); L.Product=P.Ref; L.Quantity=1; L.Amount=2; EndDo; CommitTransaction(); D.Write();')
        original=sqlite_catalog_layout.reference_presence
        for cap, expected in ((None,2),(65,6)):
            if cap is not None and not hasattr(sqlite3.Connection,'setlimit'):
                continue
            with self.subTest(sqlite_limit=cap):
                trace=[]
                def observe(connection,keys,source):
                    old_limit=None
                    if cap is not None:
                        old_limit=connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,cap)
                    connection.set_trace_callback(trace.append)
                    try:
                        return original(connection,keys,source)
                    finally:
                        connection.set_trace_callback(None)
                        if old_limit is not None:
                            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,old_limit)
                with patch.object(sqlite_catalog_layout,'reference_presence',observe):
                    self.vm.execute('Saved=D.Ref.GetObject();')
                self.assertEqual(self.vm.execute('Saved.Lines.Count()'),300)
                self.vm.execute('N=0; For Each L In Saved.Lines Do N=N+L.Quantity; EndDo;')
                self.assertEqual(self.vm.execute('N'),300)
                self.assertEqual(len(self.lookups(trace)),expected)

    def test_document_section_projection_does_not_reintroduce_per_line_queries(self):
        key = self.document(64)
        schema = next(s for s in self.config.documents if s.identity == key.document_id)
        section = schema.tabular_sections[0]
        with closing(self.backend.begin_document_read()) as view:
            view._validate_query_source(schema)
            trace = []; view._connection.set_trace_callback(trace.append)
            page = view.scan_document_values(schema.identity,DocumentScanRequest(),
                (section.fields[0].identity,),section.identity)
            self.assertEqual(len(page.rows),64)
            self.assertEqual(len(self.lookups(trace)),1)

    def test_prepared_query_presence_converts_only_distinct_reference_identities(self):
        import cProfile
        from types import CodeType
        from uuid import UUID

        self.document(256)
        self.vm.execute('Q=New Query("SELECT Product,Quantity FROM Document.Receipt.Lines");')
        prepared = self.vm.prepare('Q.Execute()')
        expected = self.vm.execute_prepared(prepared)._rows
        self.assertEqual(expected, ((self.vm.execute('P.Ref'), Decimal(1)),)*256)
        trace = []
        connection = self.backend._read_handle.connection
        connection.set_trace_callback(trace.append)
        profile = cProfile.Profile()
        try:
            actual = profile.runcall(self.vm.execute_prepared, prepared)._rows
        finally:
            connection.set_trace_callback(None)
        self.assertEqual(actual, expected)
        lookups = self.lookups(trace)
        self.assertEqual(len(lookups), 3, trace)
        self.assertIn(str(self.vm.execute('P.Ref').reference_uuid), lookups[-1])

        def lexical_codes(code):
            yield code
            for value in code.co_consts:
                if isinstance(value, CodeType):
                    yield from lexical_codes(value)
        codes = set(lexical_codes(reference_presence.__code__))
        uuid_calls = {code: sum(call.callcount
                      for entry in profile.getstats() if entry.code in codes
                      for call in entry.calls or () if call.code is code)
                      for code in (UUID.__str__.__code__, UUID.__init__.__code__)}
        self.assertEqual(uuid_calls[UUID.__str__.__code__], len(lookups))
        self.assertEqual(uuid_calls[UUID.__init__.__code__], 0)

    def test_document_write_batches_section_values(self):
        key = self.document(128)
        with closing(self.backend.begin_document_read()) as view:
            card = view.read_document(key)
        with closing(self.backend.begin_document_write(uuid4())) as view:
            trace = []; view._connection.set_trace_callback(trace.append)
            view._sections(next(s for s in self.config.documents if s.identity == key.document_id),
                           card.tabular_sections,writing=True)
            self.assertEqual(len(self.lookups(trace)),1)

    def test_no_positive_cache_survives_same_transaction_mutation(self):
        key = self.document(16)
        with closing(self.backend.begin_document_write(uuid4())) as view:
            self.assertIsNotNone(view.read_document(key))
            product = self.vm.execute('P')._key
            table = quote_identifier(self.backend._layout.table_name(product.catalog_id))
            view._connection.execute('DELETE FROM '+table+' WHERE record_id=?',(str(product.record_id),))
            with self.assertRaisesRegex(BackendError,'integrity'): view.read_document(key)
            view.rollback()
        with closing(self.backend.begin_document_read()) as view:
            self.assertIsNotNone(view.read_document(key))

    def test_movement_missing_reference_keeps_read_write_error_codes(self):
        key = self.document(16)
        with closing(self.backend.begin_read()) as base:
            port = _accumulation_port(base)
            rows = port.read(self.config.registers[0].identity,key).rows
            missing = replace(rows[0].dimensions[0], record_id=uuid4())
            bad = (replace(rows[0],dimensions=(missing,rows[0].dimensions[1])),)
            for writing, code in ((True,'not_found'),(False,'integrity')):
                with self.assertRaisesRegex(BackendError,code): port._references(bad,writing=writing)

    def test_missing_reference_and_malformed_section_fail_closed(self):
        key = self.document(16)
        with closing(self.backend.begin_document_write(uuid4())) as view:
            from yadinassi.db.sqlite.sqlite_document_layout import data_table, section_table
            from yadinassi.db.sqlite.sqlite_typed_rows import attribute_column
            schema = view.document_schema(key.document_id)
            view._connection.execute(
                f'UPDATE "{data_table(schema)}" SET "{attribute_column(schema.fields[0])}"=?',
                (str(uuid4()),))
            view._connection.execute(
                f'UPDATE "{section_table(schema,schema.tabular_sections[0])}" SET row_number=row_number+100')
            with self.assertRaisesRegex(BackendError,'integrity'): view.read_document(key)

    def test_selection_limit_precedes_later_malformed_physical_part(self):
        self.seed()
        self.vm.execute('For I=1 To 3 Do D=Documents.Receipt.CreateDocument(); '
            'D.Number=String(I); D.Date=Date(2024,1,1); D.Warehouse=W.Ref; L=D.Lines.Add(); L.Product=P.Ref; D.Write(); EndDo;')
        schema = next(s for s in self.config.documents if s.name == 'Receipt')
        with closing(self.backend.begin_document_write(uuid4())) as view:
            from sqlite_document_physical_fixture import corrupt_part_order
            corrupt_part_order(view._connection.execute,schema,'3')
            with self.assertRaisesRegex(BackendError, 'unsupported'):
                view.select_documents(schema.identity,DocumentSelection(limit=1))
            with self.assertRaisesRegex(BackendError, 'integrity'):
                view.select_documents(schema.identity,DocumentSelection(limit=3))


class ReferencePresenceChunkTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(sqlite3.Connection, "setlimit"), "Python 3.11+ limit API")
    def test_distinct_keys_chunked_below_connection_limit_and_scoped_by_catalog(self):
        with closing(sqlite3.connect(':memory:')) as connection:
            connection.execute('CREATE TABLE refs(catalog_id TEXT, record_id TEXT)')
            db, first, second = uuid4(), uuid4(), uuid4()
            ids = [uuid4() for _ in range(600)]
            connection.executemany('INSERT INTO refs VALUES(?,?)',[(str(first),str(v)) for v in ids])
            keys = [CatalogKey(db,first,v) for v in ids]*2 + [CatalogKey(db,second,ids[0])]
            trace = []; connection.set_trace_callback(trace.append)
            result = reference_presence(connection,keys,lambda cid:('refs','catalog_id=?',(str(cid),)))
            self.assertTrue(all(result[(first,v)] for v in ids))
            self.assertFalse(result[(second,ids[0])])
            self.assertEqual(len(trace),2)  # Both catalogs, one filtered SELECT each.
            trace.clear()
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,65)
            result = reference_presence(connection,keys,lambda cid:('refs','catalog_id=?',(str(cid),)))
            self.assertTrue(all(result[(first,v)] for v in ids))
            self.assertFalse(result[(second,ids[0])])
            self.assertEqual(len(trace),11)  # ceil(600/64) plus a different catalog.
            connection.execute('INSERT INTO refs VALUES(?,?)',(str(second),str(ids[0])))
            result = reference_presence(connection,[keys[-1]],lambda cid:('refs','catalog_id=?',(str(cid),)))
            self.assertTrue(result[(second,ids[0])])
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,1)
            with self.assertRaisesRegex(BackendError,'unsupported'):
                reference_presence(connection,[keys[-1]],lambda cid:('refs','catalog_id=?',(str(cid),)))
