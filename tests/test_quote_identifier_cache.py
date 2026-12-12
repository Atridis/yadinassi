import unittest
from yadinassi.db.sqlite import sqlite_catalog_layout as layout
from yadinassi.db.catalog.catalog_backend import BackendError

class QuoteIdentifierCacheTests(unittest.TestCase):
    def tearDown(self):layout._quote_identifier.cache_clear()

    def test_exact_type_before_cache_hash_or_equality(self):
        layout.quote_identifier('safe')
        class Evil(str):
            def __hash__(self):raise AssertionError('host hash')
            def __eq__(self,other):raise AssertionError('host equality')
        for value in (Evil('safe'),[],None,True):
            with self.subTest(value=type(value).__name__),self.assertRaises(BackendError):layout.quote_identifier(value)

    def test_invalid_identifiers_never_become_successes(self):
        for value in ('','a\x00b','a\nb','\ud800'):
            for _ in range(2):
                with self.subTest(value=repr(value)),self.assertRaises(BackendError):layout.quote_identifier(value)
        self.assertEqual(layout.quote_identifier('a"b'),'"a""b"')
        self.assertEqual(layout.quote_identifier('я'*512),'"'+'я'*512+'"')

    def test_cache_is_bounded_but_identifier_length_is_not(self):
        self.assertEqual(layout.quote_identifier('я'*513), '"'+'я'*513+'"')
        for i in range(600):layout.quote_identifier('field'+str(i))
        self.assertLessEqual(layout._quote_identifier.cache_info().currsize,512)
