import unittest
from test_configuration_source_runtime import source
from yadinassi.configuration.configuration_source_metadata import SourceMetadataRoot
from yadinassi.configuration.configuration_source_runtime import SourceApplication


def package(reference='Language.English', code=b'', *, name='English', language_code='en'):
    xml = ('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"><Configuration uuid="00000000-0000-0000-0000-000000000001"><Properties><Name>Demo</Name><DefaultLanguage>'+reference+'</DefaultLanguage></Properties><ChildObjects><Language>'+name+'</Language></ChildObjects></Configuration></MetaDataObject>').encode()
    language = ('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"><Language uuid="00000000-0000-0000-0000-000000000002"><Properties><Name>'+name+'</Name><LanguageCode>'+language_code+'</LanguageCode></Properties></Language></MetaDataObject>').encode()
    return source(code, {'Configuration.xml':xml,f'Languages/{name}.xml':language})


class SourceLanguageMetadataTests(unittest.TestCase):
    def test_reference_resolves_to_existing_collection_object(self):
        metadata = SourceMetadataRoot(package())
        language = metadata.get_member('DefaultLanguage')
        self.assertIs(language, metadata.get_member('Languages').find('English'))
        self.assertEqual(language.get_member('LanguageCode'), 'en')

    def test_russian_aliases(self):
        language = SourceMetadataRoot(package()).get_member('ОсновнойЯзык')
        self.assertEqual(language.get_member('КодЯзыка'), 'en')
        self.assertEqual(language.full_name(), 'Язык.English')

    def test_missing_reference_does_not_select_first_language(self):
        with self.assertRaisesRegex(ValueError, 'not declared'):
            SourceMetadataRoot(package('Language.Absent')).get_member('DefaultLanguage')

    def test_wrong_family_empty_and_malformed_are_not_guessed(self):
        for text in ('', 'Catalog.English', 'English', 'Language.English.Other'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                SourceMetadataRoot(package(text)).get_member('DefaultLanguage')

    def test_startup_reads_source_selected_language(self):
        output = []
        app = SourceApplication(package(code=b'Procedure OnStart() Message(Metadata.DefaultLanguage.LanguageCode); EndProcedure'), output=output.append)
        try:
            self.assertTrue(app.start())
            self.assertEqual(output, ['en'])
        finally: app.close()


    def test_nstr_uses_default_language_from_this_application(self):
        output = []
        code = """Procedure OnStart()
            Message(NStr("en='Ready';ru='Готово'"));
            Message(НСтр("en='English only'"));
            Message(NStr("en='Ready';ru='Готово'", "ru"));
            Message(NStr("ru='No fallback'"));
            Message(NStr("en='Ready';ru='Готово'", ""));
        EndProcedure""".encode()
        app = SourceApplication(package(code=code), output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output, ['Ready', 'English only', 'Готово', '', 'Ready'])

    def test_current_language_exposes_the_configuration_language_object(self):
        code = """Procedure OnStart()
            Message(CurrentLanguage().LanguageCode);
            Message(ТекущийЯзык().КодЯзыка);
            Message(NStr("en='Ready';ru='Готово'"));
            Message(NStr("en='Ready';ru='Готово'", "en"));
        EndProcedure""".encode()
        english = package(code=code)
        russian = package('Language.Russian', code, name='Russian', language_code='ru')
        for files, expected in (
            (english, ['en', 'en', 'Ready', 'Ready']),
            (russian, ['ru', 'ru', 'Готово', 'Ready']),
        ):
            output = []
            app = SourceApplication(files, output=output.append)
            self.addCleanup(app.close)
            with self.subTest(expected=expected):
                self.assertTrue(app.start())
                self.assertEqual(output, expected)

    def test_explicit_language_works_without_reading_configuration_default(self):
        output = []
        code = b"""Procedure OnStart() Message(NStr("en='Ready'", "en")); EndProcedure"""
        app = SourceApplication(package('Language.Absent', code), output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output, ['Ready'])

    def test_missing_default_keeps_source_compatibility_policy(self):
        output = []
        code = """Procedure OnStart() Message(NStr("en='Ready';ru='Готово'")); EndProcedure""".encode()
        app = SourceApplication(source(code), output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output, ['Готово'])
