"""Numeric helpers: owner-derived cases and separately identified resource guards."""

from decimal import Decimal, Inexact, Rounded, ROUND_UP, localcontext
from pathlib import Path
import unittest

from scripts.native_historical_replay import historical_numbers_source
from yadinassi import BSLError, Interpreter
from yadinassi.numeric.numbers import integer_part, minimum, maximum


class NumericHelperTests(unittest.TestCase):
    def setUp(self):
        self.vm = Interpreter(output=lambda message: None)

    def test_owner_native_numeric_subset(self):
        # Both owner uploads are compared without filtering pending strings.
        root = Path(__file__).resolve().parents[1] / 'integrational_tests'
        output = []
        source = (root / 'tests/numbers.bsl').read_bytes()
        native = (root.parent / 'tests/fixtures/native_windows/numbers.out').read_bytes()
        Interpreter(output=output.append).execute(historical_numbers_source(source, native).decode('utf-8-sig'))
        expected = (root.parent / 'tests/fixtures/native_windows/numbers.out').read_text(encoding='utf-8').splitlines()
        self.assertEqual(output, expected)

    def test_integer_part_bilingual_and_toward_zero(self):
        for expression, expected in [
            ('Цел(1.99)', '1'), ('Int(-1.99)', '-1'),
            ('цЕл(0.99)', '0'), ('INT(-0.99)', '0'),
            ('Цел(0)', '0'), ('Int(-12)', '-12'),
            ('Int(12.000)', '12'), ('Цел(1 / 3)', '0'),
        ]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), Decimal)
                self.assertEqual(actual, Decimal(expected))

    def test_integer_part_and_radix_conversions_keep_native_integer_results(self):
        import sys

        source = """
        Whole=Int(42); Truncated=Цел(19.9); Negative=Int(-19.9);
        Converted=Int("12.75"); Flag=Int(True);
        Binary=NumberFromBinaryString("0b0011001");
        Hex=ЧислоИзШестнадцатеричнойСтроки("0xAbCdEf");
        Wide=NumberFromHexString("0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF");
        SignedZero=Int(-0.99); Compact=Int(CompactNumber);
        Mixed=Whole+0.5;
        """
        integers = {'whole': 42, 'truncated': 19, 'negative': -19, 'converted': 12,
                    'flag': 1, 'binary': 25, 'hex': 11259375, 'wide': 2**128-1}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                vm.variables['compactnumber'] = Decimal('1E+1000000')
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in integers.items():
                    with self.subTest(key=key):
                        self.assertEqual(observed[key], value)
                        self.assertIs(type(observed[key]), int)
                        self.assertEqual(vm.variables[key], Decimal(value))
                        self.assertIs(type(vm.variables[key]), Decimal)
                self.assertEqual(observed['signedzero'].as_tuple(), Decimal('-0').as_tuple())
                self.assertEqual(observed['compact'].as_tuple(), Decimal('1E+1000000').as_tuple())
                self.assertIs(type(observed['mixed']), Decimal)
                self.assertEqual(observed['mixed'], Decimal('42.5'))

    def test_radix_wide_integer_arithmetic_matches_literal_integer_lane(self):
        # Project-local exact integer arithmetic, not a new native 1C oracle.
        for extensions in (False, True):
            vm = Interpreter(allow_extensions=extensions)
            self.addCleanup(vm.close)
            vm.execute('Parsed=NumberFromHexString("0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF")+1; '
                       'Literal=340282366920938463463374607431768211455+1;')
            self.assertEqual(vm.variables['parsed'], vm.variables['literal'])
            self.assertEqual(vm.variables['literal'], Decimal(2**128))

    def test_source_startup_keeps_integer_conversion_results_native(self):
        import sys
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication

        source = b"""Procedure OnStart()
            Whole=Int(19.9);
            RadixBinary=NumberFromBinaryString("0b101");
            RadixHex=NumberFromHexString("0xF");
            Message(Whole+RadixBinary+RadixHex=39);
        EndProcedure"""
        log, observed = [], {}
        app = SourceApplication(package(code=source), output=log.append)
        self.addCleanup(app.close)
        expected = {'whole': 19, 'radixbinary': 5, 'radixhex': 15}

        def capture(frame, event, result):
            if (event == 'return'
                    and frame.f_code.co_filename == '<configuration:Ext/ManagedApplicationModule.bsl>'
                    and expected.keys() <= frame.f_locals.keys()):
                observed.update({key: frame.f_locals[key] for key in expected})

        previous = sys.getprofile()
        sys.setprofile(capture)
        try:
            self.assertTrue(app.start())
        finally:
            sys.setprofile(previous)
        self.assertEqual(log, ['Да'])
        self.assertEqual(observed, expected)
        self.assertTrue(all(type(value) is int for value in observed.values()))

    def test_python_integer_conversion_helpers_keep_decimal_contract(self):
        from yadinassi.numeric.numbers import number_from_binary_string, number_from_hex_string

        cases = ((integer_part, 42, Decimal(42)),
                 (integer_part, Decimal('-0.99'), Decimal('-0')),
                 (integer_part, Decimal('1E+1000000'), Decimal('1E+1000000')),
                 (number_from_binary_string, '0b101', Decimal(5)),
                 (number_from_hex_string, '0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF', Decimal(2**128-1)))
        for function, value, expected in cases:
            with self.subTest(function=function.__name__, value=value):
                result = function(value)
                self.assertIs(type(result), Decimal)
                self.assertEqual(result.as_tuple(), expected.as_tuple())

    def test_integer_part_preserves_long_coefficient(self):
        digits = '1234567890' * 12
        for sign in ('', '-'):
            value = Decimal(sign + digits + '.987654321')
            expected = Decimal(sign + digits)
            self.assertEqual(integer_part(value), expected)
            self.vm.variables['value'] = value
            self.assertEqual(self.vm.execute('Int(value)'), expected)

    def test_integer_part_does_not_apply_host_context(self):
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_UP
            context.Emax = 9
            context.Emin = -9
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            context.clear_flags()
            self.assertEqual(integer_part(Decimal('12345678901234567890.9')),
                             Decimal('12345678901234567890'))
            self.assertEqual(integer_part(Decimal('-1e-1000000')), Decimal(0))
            self.assertEqual(integer_part(Decimal('1e1000000')), Decimal('1e1000000'))
            self.assertFalse(any(context.flags.values()))

    def test_integer_part_arity_errors_are_bsl_errors(self):
        for expression in ('Int()', 'Цел(1, 2)'):
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.vm.execute(expression, 'numeric_helpers.bsl')

    def test_integer_part_numeric_conversion(self):
        for expression, expected in [('Int(True)', 1), ('Int(False)', 0),
                                     ('Цел("12.75")', 12), ('Int("-12.75")', -12)]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), Decimal)
                self.assertEqual(actual, Decimal(expected))
        for expression in ('Int(Undefined)', 'Int("not a number")', 'Int(New Array)'):
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.vm.execute(expression)

    def test_extrema_bilingual_variadic_numeric_results(self):
        for expression, expected in [('Мин(2, -3)', -3), ('Max(2, -3)', 2),
                                     ('мИн(7, -2, 0, -1)', -2), ('MAX(-7, 2, 0, 1)', 2),
                                     ('Min(7)', 7), ('Макс(7)', 7)]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), Decimal)
                self.assertEqual(actual, Decimal(expected))

    def test_prepared_numeric_extrema_use_native_selection(self):
        from contextlib import closing
        import sys
        from yadinassi.numeric import numbers
        cases = (
            ((19, 23, -1, 7), (Decimal(-1), Decimal(23))),
            ((True, Decimal('1.00'), 1, True), (True, True)),
            ((Decimal('-0.00'), False, 0, Decimal('0.000')),
             (Decimal('-0.00'), Decimal('-0.00'))),
            ((Decimal('4.25'), 2, True, Decimal('-3.125')),
             (Decimal('-3.125'), Decimal('4.25'))),
            ((True, False, True, False), (False, True)),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('L=Мин(A,B,C,D); R=Max(A,B,C,D);')
                for values, expected in cases:
                    with self.subTest(extensions=extensions, values=values):
                        vm.variables.update(zip(('a', 'b', 'c', 'd'), values))
                        observed = []
                        def capture(frame, event, arg):
                            if (event == 'c_call' and frame.f_code.co_filename == numbers.__file__
                                    and (arg is min or arg is max)):
                                observed.append(arg.__name__)
                        previous = sys.getprofile()
                        try:
                            sys.setprofile(capture)
                            vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        actual = (vm.variables['l'], vm.variables['r'])
                        for value, wanted in zip(actual, expected):
                            self.assertIs(type(value), type(wanted))
                            self.assertEqual(value, wanted)
                            if type(value) is Decimal:
                                self.assertEqual(value.as_tuple(), wanted.as_tuple())
                        self.assertEqual(observed, ['min', 'max'])
        for function in (minimum, maximum):
            for arguments in ((Decimal('NaN'), None), (None, Decimal('Infinity'))):
                with self.assertRaises(TypeError):
                    function(*arguments)
            with self.assertRaises(ValueError):
                function(Decimal('NaN'), 1)

    def test_extrema_keep_winning_type_and_first_tie(self):
        for function in (minimum, maximum):
            for value in (Decimal(0), Decimal(1), False, True):
                with self.subTest(function=function.__name__, value=value):
                    self.assertIs(function(value), value)
                    other = bool(value) if type(value) is Decimal else Decimal(int(value))
                    self.assertIs(function(value, other), value)
                    self.assertIs(function(other, value), other)
        for values in ((Decimal(2), True), (True, Decimal(2))):
            self.assertIs(minimum(*values), True)
            self.assertIs(type(maximum(*values)), Decimal)
            self.assertEqual(maximum(*values), Decimal(2))

    def test_extrema_reject_invalid_types_and_mixed_numeric_strings(self):
        for expression in ('Min(2, "10")', 'Max("2", 10)', 'Min(Undefined)',
                           'Max(New Array)', 'Min(2, Undefined)', 'Max(Undefined, 2)',
                           'Min()', 'Max()'):
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.vm.execute(expression)

    def test_string_extrema(self):
        for lower, upper in [('a', 'A'), ('Aa', 'az'), ('A', 'b'),
                             ('е', 'ё'), ('я', 'Я'), ('a', 'aa'), ('10', '2')]:
            for values in ((lower, upper), (upper, lower)):
                self.assertEqual(minimum(*values), lower)
                self.assertEqual(maximum(*values), upper)
        self.assertEqual(minimum('value'), 'value')
        self.assertEqual(maximum('a', 'A', 'b'), 'b')

    def test_extrema_numeric_boolean_multivalue_selection_and_omissions(self):
        for expression, expected in [('Min(True, False)', False), ('Max(False, True)', True),
                                     ('Min(0, False, -1)', Decimal(-1)),
                                     ('Max(1, True, 0)', Decimal(1))]:
            actual = self.vm.execute(expression)
            self.assertIs(type(actual), type(expected))
            self.assertEqual(actual, expected)
        for expression in ('Min(, 1)', 'Max(1, , 2)'):
            with self.subTest(expression=expression), self.assertRaisesRegex(BSLError, "Пропуск аргументов"):
                self.vm.execute(expression)

    def test_extrema_do_not_round_long_numbers_or_use_host_context(self):
        lower = Decimal('1234567890' * 12 + '.1')
        upper = Decimal('1234567890' * 12 + '.2')
        with localcontext() as context:
            context.prec = 2
            context.traps[Inexact] = context.traps[Rounded] = True
            self.assertIs(minimum(upper, lower), lower)
            self.assertIs(maximum(lower, upper), upper)
        for function in (minimum, maximum):
            for value in ('NaN', 'sNaN', 'Infinity', '-Infinity'):
                with self.subTest(function=function.__name__, value=value), self.assertRaises(ValueError):
                    function(Decimal(value))

    def test_integer_part_omitted_argument_uses_existing_guard(self):
        with self.assertRaisesRegex(BSLError, "Пропуск аргументов"):
            self.vm.execute("Int(, 1)")

    def test_integer_part_nonfinite_host_values_are_rejected(self):
        for text in ('NaN', 'sNaN', 'Infinity', '-Infinity'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                integer_part(Decimal(text))


if __name__ == '__main__':
    unittest.main()
