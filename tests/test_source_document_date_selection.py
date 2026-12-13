"""Imported source documents use an inclusive, stable date window."""
import unittest
from unittest.mock import patch

import test_source_document_records as fixture
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError


DOCS = ''.join(
    f'D=Documents.Invoice.CreateDocument(); D.Number="{number}"; D.Date=Date({date}); D.Write(); '
    for number, date in (
        ('Before', '2026,1,1,23,59,59'), ('Midnight', '2026,1,2'),
        ('Noon', '2026,1,2,12,0,0'), ('After', '2026,1,2,12,0,1'))
)


class SourceDocumentDateSelectionTests(unittest.TestCase):
    setUp = fixture.SourceDocumentRecordTests.setUp
    run_app = fixture.SourceDocumentRecordTests.run_app

    def test_two_bounds_preserve_relative_order_and_include_exact_seconds(self):
        _, out = self.run_app(DOCS +
            'All=Documents.Invoice.Select(); While All.Next() Do Message(All.Number); EndDo; '
            'Message("|"); S=Документы.Invoice.Выбрать(Дата(2026,1,2),Дата(2026,1,2,12,0,0)); '
            'While S.Next() Do Message(S.Number); EndDo;')
        separator = out.index('|')
        expected = [number for number in out[:separator] if number in ('Midnight', 'Noon')]
        self.assertEqual(set(expected), {'Midnight', 'Noon'})
        self.assertEqual(out[separator+1:], expected)

    def test_missing_start_and_exact_end(self):
        _, out = self.run_app(DOCS +
            'S=Documents.Invoice.Select(Undefined,Date(2026,1,2)); '
            'While S.Next() Do Message(S.Number); EndDo;')
        self.assertCountEqual(out, ['Before', 'Midnight'])

    def test_visible_in_transaction_then_absent_after_rollback(self):
        _, out = self.run_app('BeginTransaction(); '+ DOCS +
            'S=Documents.Invoice.Select(Date(2026,1,2)); Message(S.Next()); '
            'RollbackTransaction(); S=Documents.Invoice.Select(Date(2026,1,2)); Message(S.Next());')
        self.assertEqual(out, ['Да', 'Нет'])

    def test_invalid_windows_do_not_read_records(self):
        for i, args in enumerate(('"bad"', 'Date(2026,1,3),Date(2026,1,2)', 'Undefined,Undefined,Undefined')):
            path = self.path.with_name(f'invalid{i}.sqlite')
            app = SourceApplication(fixture.package(f'Documents.Invoice.Select({args});'),
                                    scratch_database=path, source_document_records=True)
            self.addCleanup(app.close)
            with self.subTest(args=args), patch.object(app.constant_store, 'read_documents',
                    side_effect=AssertionError('invalid range reached storage')), self.assertRaises(BSLError):
                app.start()
