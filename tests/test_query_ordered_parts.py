"""Native bounded read for owned SQLite tabular parts, not raw scans."""
import cProfile
from contextlib import closing
from decimal import Decimal
import sqlite3
from uuid import uuid4
import unittest
from unittest.mock import patch

import test_catalog_section_queries as catalog
import test_document_queries as document
import test_query_ordered_top_pushdown as trace_fixture
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.db.sqlite.sqlite_catalog import _View, _encode
from yadinassi.db.sqlite.sqlite_catalog_layout import quote_identifier
from yadinassi.db.sqlite.sqlite_documents import DocumentView


def assert_exact_number_codec(case, source, floor, expected):
    case.seed()
    case.vm.variables['floor'] = floor
    case.vm.execute(f'Q=New Query("SELECT TOP 3 Amount FROM {source} '
                    'WHERE Amount>=&Floor ORDER BY Amount");Q.SetParameter("Floor",Floor);')
    prepared = case.vm.prepare('Q.Execute()')
    case.vm.execute_prepared(prepared)
    trace, traced = case.actual_trace()
    profile = cProfile.Profile()
    with traced:
        result = profile.runcall(case.vm.execute_prepared, prepared)
    case.assertEqual(tuple(row[0].as_tuple() for row in result._rows),
                     tuple(Decimal(value).as_tuple() for value in expected))
    case.assertEqual(len(trace), 1, trace)
    case.assertIn(f'>= {int(floor*100)}', trace[0])
    case.assertTrue(trace[0].endswith('LIMIT 3'), trace)
    quantizations = sum(call.callcount for entry in profile.getstats()
                        if entry.code is _encode.__code__
                        for call in entry.calls or ()
                        if type(call.code) is str and "'quantize'" in call.code)
    case.assertEqual(quantizations, 0, 'exact numeric storage needs no rounding context')
    from yadinassi.db.sqlite.sqlite_typed_rows import decode_number
    # Canonical storage tags are fixed-point text. Do not construct a Decimal
    # merely to convert it back to text before constructing the result Decimal.
    case.assertEqual(sum(entry.callcount for entry in profile.getstats()
                         if entry.code is decode_number.__code__), 0)


def assert_exact_reference_codec(case, source, expected):
    from yadinassi.db.sqlite import sqlite_catalog as storage

    case.seed()
    case.vm.execute(f'Q=New Query("SELECT TOP 3 Category FROM {source} ORDER BY Amount");')
    prepared = case.vm.prepare('Q.Execute()')
    case.vm.execute_prepared(prepared)
    trace, traced = case.actual_trace()
    with traced, patch.object(storage, '_encode', wraps=storage._encode) as encode:
        result = case.vm.execute_prepared(prepared)
    reference = case.vm.execute('C.Ref')
    case.assertEqual(tuple(row[0] for row in result._rows),
                     tuple(reference if present else case.vm.execute('Catalogs.Categories.EmptyRef()')
                           for present in expected))
    case.assertEqual(len(trace),1,trace)
    case.assertTrue(trace[0].endswith('LIMIT 3'),trace)
    case.assertEqual(sum(call.args[1].kind == 'catalog_ref' for call in encode.call_args_list),0)


def assert_exact_text_boolean_codec(case, text, expected):
    from yadinassi.db.sqlite import sqlite_catalog as storage

    case.vm.variables['sql'] = text
    case.vm.execute('Q=New Query(Sql);')
    prepared = case.vm.prepare('Q.Execute()')
    case.vm.execute_prepared(prepared)
    trace, traced = case.actual_trace()
    with traced, patch.object(storage,'_encode',wraps=storage._encode) as encode:
        result = case.vm.execute_prepared(prepared)
    case.assertEqual(result._rows,expected)
    case.assertEqual(len(trace),1,trace)
    case.assertTrue(trace[0].endswith('LIMIT 3'),trace)
    case.assertEqual(sum(call.args[1].kind in ('string','boolean')
                          for call in encode.call_args_list),0)


class OrderedCatalogPartTests(unittest.TestCase):
    setUp = catalog.CatalogSectionQueryTests.setUp
    seed = catalog.CatalogSectionQueryTests.seed
    query = catalog.CatalogSectionQueryTests.query
    actual_trace = trace_fixture.OrderedTopMainDemoTests.actual_trace

    def test_prepared_catalog_part_text_boolean_codec(self):
        self.seed()
        self.vm.execute('O=O.Ref.GetObject(); O.Lines[0].Active=True; O.Lines[0].Text="Я😀"; O.Write();')
        assert_exact_text_boolean_codec(self,
            'SELECT TOP 3 Text,Active FROM Catalog.Products.Lines ORDER BY Amount',
            (('low',False),('Я😀',True),('other owner',False)))

    def test_prepared_catalog_part_reference_codec(self):
        assert_exact_reference_codec(self, 'Catalog.Products.Lines', (False, True, False))

    def test_prepared_catalog_part_numeric_codec(self):
        assert_exact_number_codec(self, 'Catalog.Products.Lines', Decimal('2.25'),
                                  ('2.25', '20.10', '99.00'))

    def test_bounded_catalog_part_with_literal_projection(self):
        self.seed()
        text='SELECT TOP 1 Text, 7 AS Marker FROM Catalog.Products.Lines WHERE Active=FALSE ORDER BY Amount DESC'
        with patch.object(_View,'ordered_catalog_part',return_value=None) as decline:
            expected=self.query(text).execute()._rows
        decline.assert_called_once()
        self.assertEqual(len(expected),1)
        trace,traced=self.actual_trace()
        with traced, patch.object(_View,'scan_catalog_section',side_effect=AssertionError('full part')):
            self.assertEqual(self.query(text).execute()._rows,expected)
        self.assertEqual(len(trace),1,trace)
        self.assertTrue(trace[0].endswith('LIMIT 1'),trace)

    def test_computed_projection_uses_same_typed_part_page(self):
        self.seed()
        text='SELECT TOP 1 Text, -(1.20+0.05) AS Marker FROM Catalog.Products.Lines ORDER BY Amount DESC'
        with patch.object(_View,'ordered_catalog_part',return_value=None):
            expected=self.query(text).execute()
        trace,traced=self.actual_trace()
        with traced, patch.object(_View,'scan_catalog_section',side_effect=AssertionError('full part')):
            got=self.query(text).execute()
        self.assertEqual(got._rows,expected._rows)
        self.assertEqual(got._columns,expected._columns)
        self.assertEqual(got._rows[0][1].as_tuple(),Decimal('-1.25').as_tuple())
        self.assertEqual(len(trace),1,trace)
        self.assertTrue(trace[0].endswith('LIMIT 1'),trace)

    def test_exact_filter_order_and_owner_one_select(self):
        self.seed()
        text = ('SELECT TOP 2 L.Ref AS Owner, L.Text AS Caption, L.Amount FROM Catalog.Products.Lines AS L '
                'WHERE (L.Amount > 30.001 OR L.Text = "HIGH") AND L.Active=FALSE ORDER BY L.Amount DESC, L.Text')
        with patch.object(_View,'ordered_catalog_part',return_value=None) as decline:
            expected = self.query(text).execute()._rows
        decline.assert_called_once()
        self.assertEqual(tuple(row[1] for row in expected),('other owner','high'))
        trace,traced = self.actual_trace()
        with traced, patch.object(_View,'scan_catalog_section',side_effect=AssertionError('full typed part')):
            self.assertEqual(self.query(text).execute()._rows,expected)
        self.assertEqual(len(trace),1,trace)
        self.assertIn(' ORDER BY ',trace[0])
        self.assertTrue(trace[0].endswith('LIMIT 2'),trace)

    def test_winner_with_invalid_row_identity_rejected(self):
        self.seed()
        backend = self.context.backend
        schema = self.vm._catalogs.get_index('Products')._schema
        part = next(p for p in schema.tabular_sections if p.name=='Lines')
        table = quote_identifier(backend._section_layout.table_name(schema.identity,part.identity))
        with closing(sqlite3.connect(backend.path)) as connection, connection:
            connection.execute(f'UPDATE {table} SET row_id=? WHERE owner_id=? AND row_number=1',
                ('00000000-0000-0000-0000-000000000000',str(self.vm.variables['p']._key.record_id)))
        with self.assertRaisesRegex(BackendError,'integrity'):
            self.query('SELECT TOP 1 Amount FROM Catalog.Products.Lines ORDER BY Amount DESC').execute()


    def test_winner_with_dangling_unprojected_reference_rejected(self):
        self.seed()
        backend = self.context.backend
        schema = self.vm._catalogs.get_index('Products')._schema
        part = next(p for p in schema.tabular_sections if p.name=='Lines')
        field = next(field for field in part.fields if field.name=='Category')
        table = quote_identifier(backend._section_layout.table_name(schema.identity,part.identity))
        column = quote_identifier(backend._section_layout.field_name(schema.identity,part.identity,field.identity))
        with closing(sqlite3.connect(backend.path)) as connection, connection:
            connection.execute(f'UPDATE {table} SET {column}=? WHERE owner_id=? AND row_number=1',
                               (str(uuid4()),str(self.vm.variables['o']._key.record_id)))
        with self.assertRaisesRegex(BackendError,'integrity'):
            self.query('SELECT TOP 1 L.Amount FROM Catalog.Products.Lines AS L '
                       'WHERE L.Amount < 99 ORDER BY L.Amount DESC').execute()


class OrderedDocumentPartTests(unittest.TestCase):
    setUp = document.DocumentQueryTests.setUp
    tearDown = document.DocumentQueryTests.tearDown
    seed = document.DocumentQueryTests.seed
    query = document.DocumentQueryTests.query
    actual_trace = trace_fixture.OrderedTopMainDemoTests.actual_trace

    def test_prepared_document_part_text_boolean_codec(self):
        self.seed()
        assert_exact_text_boolean_codec(self,
            'SELECT TOP 3 L.Ref.Text AS HeaderText,L.Flag AS Flag '
            'FROM Document.Orders.Lines AS L ORDER BY L.Amount',
            (('order',True),('order',False),('order',True)))

    def test_prepared_document_part_reference_codec(self):
        assert_exact_reference_codec(self, 'Document.Orders.Lines', (True, True, True))

    def test_prepared_document_part_numeric_codec(self):
        assert_exact_number_codec(self, 'Document.Orders.Lines', Decimal('3'),
                                  ('3.00', '4.00', '6.00'))

    def test_document_native_projection_and_stable_line_order(self):
        self.seed()
        text = ('SELECT TOP 4 L.Ref AS Owner, L.LineNumber, L.Amount FROM Document.Orders.Lines AS L '
                'WHERE L.LineNumber >= 1.001 OR L.Amount >= 5 ORDER BY L.Amount DESC')
        with patch.object(DocumentView,'ordered_document_part',return_value=None) as decline:
            expected = self.query(text).execute()._rows
        decline.assert_called_once()
        self.assertEqual(tuple(row[1:] for row in expected),((Decimal(2),Decimal(9)),
            (Decimal(2),Decimal(6)),(Decimal(1),Decimal(6)),(Decimal(2),Decimal(3))))
        trace,traced = self.actual_trace()
        with traced, patch.object(DocumentView,'scan_document_values',side_effect=AssertionError('full typed part')):
            self.assertEqual(self.query(text).execute()._rows,expected)
        self.assertEqual(len(trace),1,trace)
        self.assertIn('FROM "document_part_',trace[0])
        self.assertTrue(trace[0].endswith('LIMIT 4'),trace)

    def test_reference_filter_remains_residual(self):
        self.seed()
        text = ('SELECT TOP 1 L.Amount FROM Document.Orders.Lines AS L '
                'WHERE L.Category = &Owner ORDER BY L.Amount DESC')
        query = self.query(text)
        query.set_parameter('Owner',self.vm.variables['c'].get_member('Ref'))
        with patch.object(DocumentView,'ordered_document_part',side_effect=AssertionError('reference pushdown')):
            self.assertEqual(query.execute()._rows,((Decimal(9),),))
