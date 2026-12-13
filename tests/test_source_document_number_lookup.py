"""Number lookup in source document storage through the real BSL entry point."""
import unittest
from unittest.mock import patch

import test_source_document_records as fixture
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.document import source_document_store
from yadinassi.types.errors import BSLError

CREATE = 'D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2026,1,1); D.Write(); '


class SourceDocumentNumberLookupTests(unittest.TestCase):
    setUp = fixture.SourceDocumentRecordTests.setUp
    run_app = fixture.SourceDocumentRecordTests.run_app

    def test_aliases_and_misses(self):
        _, output = self.run_app(CREATE +
            'Message(Documents.Invoice.FindByNumber("A")=D.Ref); '
            'Сообщить(Документы.Invoice.НайтиПоНомеру("A")=D.Ссылка); '
            'Message(Documents.Invoice.FindByNumber("a").IsEmpty()); '
            'Message(Documents.Invoice.FindByNumber("").IsEmpty());')
        self.assertEqual(output, ['Да'] * 4)

    def test_uncommitted_row_is_visible_then_rollback_removes_it(self):
        _, output = self.run_app('BeginTransaction(); ' + CREATE +
            'Message(Documents.Invoice.FindByNumber("A")=D.Ref); '
            'RollbackTransaction(); Message(Documents.Invoice.FindByNumber("A").IsEmpty());')
        self.assertEqual(output, ['Да', 'Да'])

    def test_reopened_point_lookup_decodes_only_the_match(self):
        source = fixture.package(
            'If Documents.Invoice.FindByNumber("A").IsEmpty() Then ' + CREATE +
            'D=Documents.Invoice.CreateDocument(); D.Number="Other"; D.Date=Date(2026,1,1); D.Write(); '
            'EndIf; Message(Documents.Invoice.FindByNumber("A").IsEmpty());')
        app = SourceApplication(source, scratch_database=self.path, source_document_records=True,
                                output=lambda _: None)
        self.addCleanup(app.close)
        app.start()
        app.close()
        output = []
        reopened = SourceApplication(source, existing_scratch_database=self.path,
                                     source_document_records=True, output=output.append)
        self.addCleanup(reopened.close)
        with patch.object(reopened.constant_store, 'read_documents', side_effect=AssertionError('full document read')), \
             patch.object(source_document_store, 'decode_record', wraps=source_document_store.decode_record) as decode:
            reopened.start()
        self.assertEqual(output, ['Нет'])
        self.assertEqual(decode.call_count, 2)  # Two BSL lookups, one payload per lookup.

    def test_lookup_does_not_read_tabular_parts(self):
        import test_source_document_sections as sections
        source = sections.package(CREATE + 'Message(Documents.Invoice.FindByNumber("A")=D.Ref);')
        output = []
        app = SourceApplication(source, scratch_database=self.path, source_document_sections=True, output=output.append)
        self.addCleanup(app.close)
        with patch.object(app.constant_store, 'read_document_bundle', side_effect=AssertionError('read tabular parts')),              patch.object(app.constant_store, 'read_documents', side_effect=AssertionError('read whole documents')):
            app.start()
        self.assertEqual(output, ['Да'])

    def test_invalid_arguments_not_interpreted_as_document_numbers(self):
        for index, arguments in enumerate(('123', '"A",Date(2026,1,1)', '')):
            self.path = self.path.with_name(f'invalid{index}.sqlite')
            with self.subTest(arguments=arguments), self.assertRaises(BSLError):
                self.run_app('Documents.Invoice.FindByNumber(' + arguments + ');')
