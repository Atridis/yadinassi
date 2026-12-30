"""Documented string boundaries and explicitly unprobed shared UTF-16 contracts."""

from contextlib import closing
from decimal import Decimal
import sys
import unittest

from yadinassi import BSLError, Interpreter
from yadinassi.text.strings import starts_with, ends_with
from yadinassi.types.values import BSLArray


class StringBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.vm = Interpreter(output=lambda message: None)

    def test_bilingual_case_insensitive_aliases_and_boolean_type(self):
        for name in ('СтрНачинаетсяС', 'sTrStArTsWiTh', 'сТрНаЧиНаЕтСяС',
                     'СтрЗаканчиваетсяНа', 'sTrEnDsWiTh', 'сТрЗаКаНчИвАеТсЯнА'):
            with self.subTest(name=name):
                self.assertIs(self.vm.execute(f'{name}("Я", "Я")'), True)
                self.assertIs(self.vm.execute(f'{name}("Я", "я")'), False)
                self.assertTrue(self.vm.execute(f'(TypeOf({name}("A", "A")) = Type("Boolean"))'))

    def test_documented_exact_case_sensitive_boundaries(self):
        for text, needle, prefix, suffix in [
            ('abc', 'a', True, False), ('abc', 'c', False, True),
            ('abc', 'b', False, False), ('abc', 'abc', True, True),
            ('abc', 'abcd', False, False), ('', 'a', False, False),
            (' Ab ', ' ', True, True), ('Ab', 'a', False, False),
            ('ёж', 'е', False, False), ('é', 'e\u0301', False, False),
            ('абв', 'аб', True, False), ('абв', 'бв', False, True),
        ]:
            with self.subTest(text=text, needle=needle):
                self.assertIs(starts_with(text, needle), prefix)
                self.assertIs(ends_with(text, needle), suffix)

    def test_empty_search_is_an_error_even_with_empty_source(self):
        for function in (starts_with, ends_with):
            for text in ('', 'abc', '\0', '😀'):
                with self.subTest(function=function, text=text):
                    with self.assertRaisesRegex(ValueError, 'строка поиска не должна быть пустой'):
                        function(text, '')

    def test_shared_utf16_contract_not_separate_native_observations(self):
        for text, needle, prefix, suffix in [
            ('😀', '\ud83d', True, False), ('😀', '\ude00', False, True),
            ('😀', '\ud83d\ude00', True, True), ('\ud83d\ude00', '😀', True, True),
            ('\0a\0', '\0', True, True), ('a\0b', '\0', False, False),
            ('😀A', '😀', True, False), ('A😀', '😀', False, True),
            ('\ud83d', '😀', False, False), ('\ude00', '😀', False, False),
        ]:
            with self.subTest(text=repr(text), needle=repr(needle)):
                self.assertIs(starts_with(text, needle), prefix)
                self.assertIs(ends_with(text, needle), suffix)

    def test_prepared_boundaries_only_encode_requested_utf16_window(self):
        from yadinassi.text import strings

        cases = (
            ('A😀B' * 4096, 'A\ud83d', '\ude00B', False),
            ('A😀B' * 4096, 'A', 'B', True),
            ('ёжя' * 8192, 'ёж', 'жЯ', False),
            ('A😀B', 'A😀B' * 4096, 'A😀B' * 4096, True),
            ('\ud83d\ude00\0\ufeffé', '😀\0', 'é', False),
            ('e\u0301\0á', 'é', 'Á', False),
            ('abc', 'é', 'Я', True),
            ('', '😀', '\ude00', True),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('L=StrStartsWith(S,P); R=СтрЗаканчиваетсяНа(S,Q);')
                for text, prefix, suffix, no_encode in cases:
                    with self.subTest(extensions=extensions, text=text[:8],
                                      prefix=prefix[:8], suffix=suffix[:8]):
                        data, p, q = (s.encode('utf-16-le', errors='surrogatepass')
                                      for s in (text, prefix, suffix))
                        vm.variables.update(s=text, p=prefix, q=suffix)
                        encoded = []
                        joins = 0

                        def capture(frame, event, arg):
                            nonlocal joins
                            if event == 'c_call' and frame.f_code.co_filename == strings.__file__:
                                name = getattr(arg, '__name__', '')
                                if name == 'encode':
                                    encoded.append(len(arg.__self__))
                                elif name == 'join':
                                    joins += 1

                        previous = sys.getprofile()
                        try:
                            sys.setprofile(capture)
                            vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        self.assertIs(vm.variables['l'], data.startswith(p))
                        self.assertIs(vm.variables['r'], data.endswith(q))
                        self.assertEqual(joins, 0)
                        if no_encode:
                            self.assertEqual(encoded, [])
                        self.assertLessEqual(max(encoded, default=0), max(len(p), len(q)) // 2)

    def test_host_presentation_preserves_boundary_callbacks(self):
        events = []

        class HostText(str):
            def __len__(self):
                events.append('len')
                return super().__len__()

            def startswith(self, needle):
                events.append(('startswith', needle))
                return 'host-start'

            def endswith(self, needle):
                events.append(('endswith', needle))
                return 'host-end'

        class Wrapped:
            def __init__(self, text):
                self.text = text

            def __str__(self):
                events.append(('convert', self.text))
                return HostText(self.text)

        for function, name, result in (
                (starts_with, 'startswith', 'host-start'),
                (ends_with, 'endswith', 'host-end')):
            with self.subTest(function=function):
                events.clear()
                self.assertEqual(function(Wrapped('ёж'), Wrapped('😀')), result)
                self.assertEqual(events, [
                    ('convert', 'ёж'), 'len', ('convert', '😀'), 'len',
                    (name, '\ud83d\ude00'),
                ])

    def test_shared_string_conversion_contract_not_native_observations(self):
        for value, prefix, suffix in [(Decimal('1234.5'), '1\u00a0', ',5'),
                                       (True, 'Д', 'а'), (False, 'Н', 'т'),
                                       (BSLArray(), 'Мас', 'сив')]:
            self.assertTrue(starts_with(value, prefix))
            self.assertTrue(ends_with(value, suffix))
        self.assertTrue(starts_with('123', Decimal(12)))
        self.assertTrue(ends_with('123', Decimal(23)))
        for function in (starts_with, ends_with):
            self.assertFalse(function(None, 'x'))
            with self.assertRaises(ValueError):
                function('x', None)

    def test_composition_and_existing_boolean_serialization(self):
        expressions = ['StrStartsWith("😀X", Left("😀", 1))',
                       'СтрЗаканчиваетсяНа("X😀", Right("😀", 1))',
                       'StrStartsWith(Char(0) + "X", Char(0))',
                       'СтрЗаканчиваетсяНа("X" + Char(0), Char(0))']
        for expression in expressions:
            self.assertEqual(self.vm.execute(f'ValueToStringInternal({expression})'), '{"B",1}')
            self.assertIs(self.vm.execute(f'ValueFromStringInternal(ValueToStringInternal({expression}))'), True)

    def test_arity_errors_and_recovery_preserve_assignment(self):
        for name in ('StrStartsWith', 'СтрНачинаетсяС', 'StrEndsWith', 'СтрЗаканчиваетсяНа'):
            for args in ('', '"a"', '"a", "a", "a"', '"a", ""', '"", ""'):
                expression = f'{name}({args})'
                with self.subTest(expression=expression):
                    self.vm.execute('saved = 7')
                    with self.assertRaises(BSLError):
                        self.vm.execute('saved = ' + expression, 'boundaries.bsl')
                    self.assertEqual(self.vm.execute('saved'), Decimal(7))
                    self.assertIs(self.vm.execute('caught = False; Try ' + expression +
                                                 '; Except caught = True; EndTry; caught'), True)
                    self.assertIs(self.vm.execute(f'{name}("x", "x")'), True)

    def test_long_search_and_repeated_prefix(self):
        for function in (starts_with, ends_with):
            self.assertFalse(function('a', 'a' * 100000))
            self.assertTrue(function('a' * 100000, 'a' * 99999))
            self.assertFalse(function('a' * 100000, 'a' * 99999 + 'b'))


if __name__ == '__main__':
    unittest.main()
