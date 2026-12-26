"""Typed source queries over the existing imported-record store."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import test_source_record_enums as fixture
from yadinassi.types.errors import BSLError

ITEMS = '''
A=Catalogs.Items.CreateItem(); A.Code="A"; A.Choice=Enums.State.Active; A.Write();
B=Catalogs.Items.CreateItem(); B.Code="B"; B.Choice=Enums.State.Inactive; B.Write();
E=Catalogs.Items.CreateItem(); E.Code="E"; E.Choice=Enums.State.EmptyRef(); E.Write();
'''


class SourceEnumQueryTests(unittest.TestCase):
    app = fixture.SourceRecordEnumTests.app
    run_body = fixture.SourceRecordEnumTests.run_body

    def query(self, text, rest, prefix=ITEMS, where='catalog'):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "source.sqlite"
        _, out = self.run_body(prefix + 'Q=New Query("' + text.replace('"', '""') + '");' + rest, where)
        return out

    def test_scalar_projection(self):
        out = self.query('SELECT Code AS Result FROM Catalog.Items ORDER BY Code',
                         'S=Q.Execute().Select(); While S.Next() Do Message(S.Result); EndDo;')
        self.assertEqual(out, ['A', 'B', 'E'])

    def test_count(self):
        self.assertEqual(self.query(
            'SELECT COUNT(*) AS N FROM Catalog.Items',
            'S=Q.Execute().Select(); S.Next(); Message(S.N);'), ['3'])

    def test_filter_and_project_canonical_enum_by_parameter(self):
        self.assertEqual(self.query(
            'SELECT Code, Choice AS Result FROM Catalog.Items WHERE Choice=&Wanted',
            'Q.SetParameter("Wanted",Enums.State.Active); S=Q.Execute().Select(); S.Next();'
            'Message(S.Code); Message(S.Result=Enums.State.Active); Message(S.Next());'),
            ['A', 'Да', 'Нет'])

    def test_empty_and_other_enum_domain(self):
        q = 'SELECT Code FROM Catalog.Items WHERE Choice=&Wanted'
        self.assertEqual(self.query(q,
            'Q.SetParameter("Wanted",Enums.State.EmptyRef()); S=Q.Execute().Select(); S.Next(); Message(S.Code);'
            'Q.SetParameter("Wanted",Enums.Mode.Auto); Message(Q.Execute().Select().Next());'),
            ['E', 'Нет'])

    def test_text_is_not_enum(self):
        with self.assertRaisesRegex(BSLError, 'exact field type'):
            self.query('SELECT Code FROM Catalog.Items WHERE Choice=&Wanted',
                       'Q.SetParameter("Wanted","Active"); Q.Execute();')

    def test_named_enum_literal_in_both_query_languages(self):
        for token in ('VALUE(Enum.State.Active)', 'ЗНАЧЕНИЕ(Перечисление.State.Active)'):
            with self.subTest(token=token):
                # All three records pass the scalar condition, but only one matches the enum.
                self.assertEqual(self.query(
                    'SELECT COUNT(*) AS N FROM Catalog.Items WHERE Code<>"missing" AND Choice='+token,
                    'S=Q.Execute().Select(); S.Next(); Message(S.N);'),
                    ['1'])

    def test_empty_enum_literal_in_both_query_languages(self):
        for token in ('VALUE(Enum.State.EmptyRef)', 'ЗНАЧЕНИЕ(Перечисление.State.пУсТаЯсСыЛкА)'):
            with self.subTest(token=token):
                self.assertEqual(self.query(
                    'SELECT Code, Choice AS Result FROM Catalog.Items '
                    'WHERE Choice='+token,
                    'S=Q.Execute().Select(); S.Next(); Message(S.Code);'
                    'Message(S.Result=Enums.State.EmptyRef()); Message(S.Next());'),
                    ['E', 'Да', 'Нет'])

    def test_empty_enum_literal_does_not_match_null_from_left_join(self):
        source = ('SELECT A.Code FROM Catalog.Items AS A '
                  'LEFT JOIN Catalog.Items AS B ON A.Code=B.Code AND B.Code<>"A" WHERE ')
        scan = 'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;'
        self.assertEqual(self.query(source+'B.Choice IS NULL', scan), ['A'])
        self.assertEqual(self.query(source+'B.Choice=VALUE(Enum.State.EmptyRef)', scan), ['E'])

    def test_enum_membership_with_explicit_literal_and_parameter(self):
        for token in ('IN (VALUE(Enum.State.EmptyRef), &Wanted)',
                      'В (ЗНАЧЕНИЕ(Перечисление.State.ПустаяСсылка), &Wanted)'):
            with self.subTest(token=token):
                self.assertEqual(self.query(
                    'SELECT Code FROM Catalog.Items WHERE Choice '+token+' ORDER BY Code',
                    'Q.SetParameter("Wanted",Enums.State.Active);'
                    'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;'),
                    ['A', 'E'])

    def test_enum_membership_preserves_unknown_for_unmatched_join(self):
        source = ('SELECT A.Code FROM Catalog.Items AS A '
                  'LEFT JOIN Catalog.Items AS B ON A.Code=B.Code AND B.Code<>"A" WHERE ')
        self.assertEqual(self.query(
            source+'B.Choice NOT IN (VALUE(Enum.State.EmptyRef), &Wanted)',
            'Q.SetParameter("Wanted",Enums.State.Active);'
            'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;'),
            ['B'])

    def test_enum_array_membership_snapshots_at_execute(self):
        for token in ('IN', 'В'):
            with self.subTest(token=token):
                self.assertEqual(self.query(
                    'SELECT Code FROM Catalog.Items WHERE Choice '+token+' (&Wanted) ORDER BY Code',
                    'Values=New Array; Values.Add(Enums.State.Active);'
                    'Q.SetParameter("Wanted",Values); Values.Add(Enums.State.EmptyRef());'
                    'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;'),
                    ['A', 'E'])

    def test_enum_array_not_in_keeps_null_distinct_from_empty_ref(self):
        self.assertEqual(self.query(
            'SELECT A.Code FROM Catalog.Items AS A '
            'LEFT JOIN Catalog.Items AS B ON A.Code=B.Code AND B.Code<>"A" '
            'WHERE B.Choice NOT IN (&Wanted)',
            'Values=New Array; Values.Add(Enums.State.Active); Values.Add(Enums.State.EmptyRef());'
            'Q.SetParameter("Wanted",New FixedArray(Values));'
            'S=Q.Execute().Select(); While S.Next() Do Message(S.Code); EndDo;'),
            ['B'])

    def test_enum_array_rejects_non_enum_members(self):
        with self.assertRaisesRegex(BSLError, 'IN requires exact operand types'):
            self.query('SELECT Code FROM Catalog.Items WHERE Choice IN (&Wanted)',
                       'Values=New Array; Values.Add("Active");'
                       'Q.SetParameter("Wanted",Values); Q.Execute();')

    def test_enum_membership_rejects_string_parameter(self):
        query = 'SELECT Code FROM Catalog.Items WHERE Choice IN (VALUE(Enum.State.Active), &Wanted)'
        with self.assertRaisesRegex(BSLError, 'IN requires exact operand types'):
            self.query(query, 'Q.SetParameter("Wanted","Inactive"); Q.Execute();')

    def test_document_and_section_use_the_same_typed_projection(self):
        for where, table, assign in (
            ('document', 'Document.Invoice', 'D.Choice=Enums.State.Active;'),
            ('section', 'Document.Invoice.Lines', 'R=D.Lines.Add(); R.Choice=Enums.State.Active;'),
        ):
            with self.subTest(where=where):
                prefix = ('D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1);'
                          + assign + 'D.Write();')
                self.assertEqual(self.query(
                    'SELECT Choice AS Result FROM '+table+' WHERE Choice=VALUE(Enum.State.Active)',
                    'S=Q.Execute().Select(); S.Next(); Message(S.Result=Enums.State.Active);',
                    prefix, where), ['Да'])

    def test_report_keeps_owned_enum_type_and_null_distinct_from_empty(self):
        self.assertEqual(self.query(
            'SELECT B.Choice AS Result FROM Catalog.Items AS A '
            'LEFT JOIN Catalog.Items AS B ON A.Code<>B.Code AND B.Code="missing"',
            'T=Q.Execute().Unload(); Message(T.Get(0).Result=NULL);'), ['Да'])
        self.assertEqual(self.query(
            'SELECT Choice AS Result FROM Catalog.Items WHERE Code="E"',
            'T=Q.Execute().Unload(); Message(T.Get(0).Result.IsEmpty());'), ['Да'])

    def test_unknown_enum_literal_is_not_a_string_or_empty_reference(self):
        with self.assertRaisesRegex(BSLError, 'Unknown enum query literal'):
            self.query('SELECT Code FROM Catalog.Items WHERE Choice=VALUE(Enum.State.Missing)',
                       'Q.Execute();')

    def test_canonical_identity_and_foreign_parameter_before_read(self):
        from dataclasses import replace
        from unittest.mock import patch
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
        from yadinassi.db.query.source_constant_queries import SourceConstantQuery

        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'source.sqlite'
        source = fixture.package(ITEMS)
        app, _ = self.app(source)
        app.start()
        other = SourceApplication(source)
        self.addCleanup(other.close)
        store = app.constant_store
        app.interpreter._context_stack.append('server')
        self.addCleanup(app.interpreter._context_stack.pop)
        canonical = app.enumerations.get_index('State')._named['active']
        for condition, parameter in (
            ('Choice=&Wanted', lambda value: value),
            ('Choice IN (&Wanted)', lambda value: [value]),
        ):
            with self.subTest(condition=condition):
                query = SourceConstantQuery(app.interpreter, app,
                    'SELECT Choice FROM Catalog.Items WHERE '+condition)
                for value in (other.enumerations.get_index('State')._named['active'], replace(canonical)):
                    query.set_parameter('Wanted', parameter(value))
                    with patch.object(SourceCatalogStore, '_read_catalog_rows', side_effect=AssertionError('unexpected read')):
                        with self.assertRaisesRegex(TypeError, 'canonical owned enum'):
                            query.read(app.interpreter)
                    # Package binding runs against the already frozen snapshot,
                    # but must enforce the same canonical owner contract.
                    with self.assertRaises(TypeError):
                        query.read(app.interpreter, batch=True)
                query.set_parameter('Wanted', parameter(canonical))
                self.assertIs(query.read(app.interpreter)._rows[0][0], canonical)
                self.assertIs(query.read(app.interpreter, batch=True).items[0]._rows[0][0], canonical)
        self.assertFalse(store.transaction_active)

    def test_enum_parameter_and_literal_keep_single_and_batch_results(self):
        self.assertEqual(self.query(
            'SELECT Code, Choice AS Result FROM Catalog.Items WHERE Choice=&Wanted',
            'Q.SetParameter("Wanted",Enums.State.Active); '
            'S=Q.Execute().Select(); S.Next(); Message(S.Code); '
            'Message(S.Result=Enums.State.Active); '
            'S=Q.ExecuteBatch()[0].Select(); S.Next(); Message(S.Code); '
            'Message(S.Result=Enums.State.Active); '
            'Q.Text="SELECT Code FROM Catalog.Items WHERE Choice=VALUE(Enum.State.EmptyRef)"; '
            'S=Q.ExecuteBatch()[0].Select(); S.Next(); Message(S.Code);'),
            ['A', 'Да', 'A', 'Да', 'E'])

    def test_enum_array_membership_in_shared_temporary_table(self):
        self.assertEqual(self.query(
            'SELECT Code, Choice INTO Saved FROM Catalog.Items; '
            'SELECT Code FROM Saved WHERE Choice IN (&Wanted) ORDER BY Code; '
            'SELECT Code FROM Saved WHERE Choice NOT IN (&Wanted) ORDER BY Code',
            'A=New Array; A.Add(Enums.State.Active); A.Add(Enums.State.EmptyRef()); '
            'Q.SetParameter("Wanted",New FixedArray(A)); R=Q.ExecuteBatch(); '
            'For I=1 To 2 Do S=R[I].Select(); While S.Next() Do Message(S.Code); EndDo; EndDo;'),
            ['A','E','B'])

    def test_enum_external_report_requery_with_parameter(self):
        self.assertEqual(self.query(
            'SELECT Code, Choice FROM Catalog.Items',
            'T=Q.Execute().Unload(); Q.Text="SELECT Code FROM &Input WHERE Choice=&Wanted"; '
            'Q.SetParameter("Input",T); Q.SetParameter("Wanted",Enums.State.Inactive); '
            'S=Q.Execute().Select(); S.Next(); Message(S.Code); Message(S.Next());'),
            ['B','Нет'])

    def test_enum_package_with_document_and_section_uses_same_context(self):
        for where, table, assign in (
            ('document', 'Document.Invoice', 'D.Choice=Enums.State.Active;'),
            ('section', 'Document.Invoice.Lines', 'R=D.Lines.Add(); R.Choice=Enums.State.Active;'),
        ):
            with self.subTest(where=where):
                prefix = ('D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1);'
                          + assign + 'D.Write();')
                self.assertEqual(self.query(
                    'SELECT Choice FROM '+table+' WHERE Choice=VALUE(Enum.State.Active)',
                    'S=Q.ExecuteBatch()[0].Select(); S.Next(); Message(S.Choice=Enums.State.Active);',
                    prefix, where), ['Да'])

    def test_invalid_enum_package_does_not_publish_temporary_table(self):
        self.assertEqual(self.query(
            'SELECT Code, Choice INTO Saved FROM Catalog.Items; '
            'SELECT Code FROM Saved WHERE Choice=&Wanted',
            'M=New TempTablesManager; Q.TempTablesManager=M; Q.SetParameter("Wanted","Active"); '
            'Try Q.Execute(); Except Message("refused"); EndTry; '
            'Q.Text="SELECT Code FROM Saved"; '
            'Try Q.Execute(); Except Message("absent"); EndTry;'), ['refused','absent'])

    def test_scalar_package_from_enum_bearing_table(self):
        out = self.query('SELECT Code INTO T FROM Catalog.Items; SELECT COUNT(*) AS N FROM T',
                         'S=Q.Execute().Select(); S.Next(); Message(S.N);')
        self.assertEqual(out, ['3'])

    def test_exists_shape_with_reference_exclusion(self):
        out = self.query(
            'SELECT TOP 1 TRUE AS Found FROM Catalog.Items AS I '
            'WHERE I.Ref<> &Excluded AND I.Choice=VALUE(Enum.State.Active)',
            'Q.SetParameter("Excluded",B.Ref); Message(Q.Execute().IsEmpty()); '
            'Q.SetParameter("Excluded",A.Ref); Message(Q.Execute().IsEmpty());')
        self.assertEqual(out, ['Нет', 'Да'])
