"""Only query sources (and their ancestors) need a private carrier rewrite."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_source_catalog_queries
import test_source_constant_queries
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.query import query_parser as syntax
from yadinassi.db.query import source_catalog_queries, source_constant_queries


class SourceQueryRewriteSharingTests(unittest.TestCase):
    def test_public_queries_share_unchanged_syntax(self):
        counts = {}

        def watch(name, function):
            def translate(node, *args):
                before_repr = repr(node)
                result = function(node, *args)
                self.assertEqual(repr(node), before_repr)
                if type(node) in (syntax.Select, syntax.Union, tuple):
                    leaves = (syntax.Field, syntax.Parameter, syntax.EnumLiteral)
                    before = [n for n in syntax.walk_nodes(node) if type(n) in leaves]
                    after = [n for n in syntax.walk_nodes(result) if type(n) in leaves]
                    self.assertEqual(before, after)
                    if before:
                        counts.setdefault(name, []).append(
                            (len(before), sum(a is b for a, b in zip(before, after))))
                return result
            return translate

        with patch.object(source_catalog_queries, '_translate', watch('catalog', source_catalog_queries._translate)):
            case = test_source_catalog_queries.SourceCatalogQueryTests()
            case.setUp()
            self.addCleanup(case.doCleanups)
            _, out = case.run_body(
                'Q=New Query("SELECT X.Code FROM (SELECT Code FROM Catalog.Items) AS X '
                'WHERE X.Code IN (SELECT Code FROM Catalog.Items WHERE Code=&Wanted)"); '
                'Q.SetParameter("Wanted","2"); S=Q.Execute().Select(); '
                'While S.Next() Do Message(S.Code); EndDo; '
                'Q.Text="SELECT Code FROM Catalog.Items WHERE Code=&Wanted UNION ALL '
                'SELECT Code FROM Catalog.Items WHERE Code<> &Wanted ORDER BY Code"; '
                'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;')
            self.assertEqual(out, ['2', '1', '2'])
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(source_constant_queries, '_translate', watch('constant', source_constant_queries._translate)), \
                patch.object(source_constant_queries, '_translate_package', watch('package', source_constant_queries._translate_package)):
            output = []
            body = (
                'Constants.Text.Set("hello"); Q=New Query("SELECT Text AS X FROM Constants WHERE Text=&Wanted"); '
                'Q.SetParameter("Wanted","hello"); S=Q.Execute().Select(); S.Next(); Message(S.X); '
                'S=Q.ExecuteBatch()[0].Select(); S.Next(); Message(S.X); '
                'Q.SetParameter("Wanted","missing"); Message(Q.Execute().IsEmpty());')
            with closing(SourceApplication(test_source_constant_queries.package(body),
                                           scratch_database=Path(tmp)/'q.sqlite', output=output.append)) as app:
                self.assertTrue(app.start())
            self.assertEqual(output, ['hello', 'hello', 'Да'])
        self.assertEqual(set(counts), {'catalog', 'constant', 'package'})
        for route, pairs in counts.items():
            with self.subTest(route=route):
                self.assertTrue(all(total == shared for total, shared in pairs), pairs)
