"""Native 48-case checkpoint plus explicitly local policy/property tests."""
from decimal import Decimal, localcontext, ROUND_DOWN
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import sys
import unittest

from yadinassi import Interpreter, BSLError
from yadinassi.text.formatting import format_value
from yadinassi.types.values import NULL, to_string
from yadinassi.temporal.dates import BSLDate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import native_1c_format_numbers_contract as contract


class FormatNumbersRuntimeTests(unittest.TestCase):
    def test_exact_native_capture_replay(self):
        raw = (ROOT / 'tests/fixtures/format_numbers/linux-8.3.27.1508.out').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         '543fa283c906e7d430e8100cf23fdf376f4d552f8d7efd196fe87fb8a858c63b')
        self.assertEqual(len(contract.require_available(raw)), 48)
        source = (ROOT / 'integrational_tests/measurements/format_numbers.bsl').read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         'a7f8e3c6105d4a7f28ef08a0865abcf01f7465f236fffe189c2da7272df04d84')
        output = []
        Interpreter(output.append).execute(source.decode())
        self.assertEqual(('\n'.join(output) + '\n').encode('ascii'), raw)

    def test_supplement_native_cases_replay(self):
        fixture = ROOT / 'tests/fixtures/format_numbers'
        source = (fixture / 'supplement56.bsl').read_bytes()
        raw = (fixture / 'supplement56-linux-8.3.27.1508.out').read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         '604a647404ee84b5e98a07b9bad646b568ce6e8645d063b176459294377b8344')
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         'c73b57a240afa1e27852369d88d7a6d92d3be125f2888456d960f40808c67d0d')
        original = (fixture / 'linux-8.3.27.1508.out').read_bytes()
        self.assertTrue(raw.startswith(original))
        lines = raw.decode('ascii').splitlines()
        self.assertEqual(len(lines), 58)
        output = []
        Interpreter(output.append).execute(source.decode('utf-8'))
        # ND and DF are now supported by independently acquired measurements.
        self.assertEqual(output, lines)

    @unittest.skipUnless(shutil.which('git'), 'Git required for real autocrlf checkout regression')
    def test_immutable_fixtures_survive_real_autocrlf_checkout(self):
        fixture_names = [str(p.relative_to(ROOT)) for p in
                         (ROOT / 'tests/fixtures/format_numbers').iterdir() if p.is_file()]
        paths = ['.gitattributes', 'integrational_tests/measurements/format_numbers.bsl',
                 *fixture_names]
        with tempfile.TemporaryDirectory(prefix='format-autocrlf-') as temporary:
            parent = Path(temporary)
            source, checkout = parent / 'source', parent / 'checkout'
            source.mkdir()
            environment = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
            def git(*arguments, cwd=source):
                result = subprocess.run(['git', *arguments], cwd=cwd, env=environment,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            for name in paths:
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / name).read_bytes())
            git('init')
            git('-c', 'core.autocrlf=false', 'add', '.')
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                '-c', 'commit.gpgsign=false', 'commit', '-m', 'Local byte-preservation fixture')
            git('-c', 'core.autocrlf=true', 'clone', '--no-local', str(source), str(checkout), cwd=parent)
            for name in paths[1:]:
                self.assertEqual((checkout / name).read_bytes(), (ROOT / name).read_bytes(), name)

    def test_alias_arity_and_omissions(self):
        vm = Interpreter()
        for expression in ('Format(1)', 'Формат(1)', 'fOrMaT(1, 2)'):
            self.assertEqual(vm.execute(expression), '1')
        for expression in ('Format()', 'Format(1, "", 3)', 'Format(, "")', 'Format(1,)'):
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                vm.execute(expression)

    def test_bsl_numeric_format_does_not_repeat_decimal_normalization(self):
        from yadinassi.text import formatting
        for extensions in (False, True):
            vm = Interpreter(allow_extensions=extensions)
            for expression, expected, normalizations in (
                    ('Format(1234567, "NG=0")', '1234567', 0),
                    ('Формат(-12, "NFD=2;NG=0")', '-12,00', 0),
                    ('Format(12, 1)', '12', 0),
                    ('Format(12, 1.5)', '12', 0),
                    ('Format(1234, "NS=1;NFD=2;NG=0")', '123,40', 1),
                    ('Format(1234.5, "NFD=2;NG=0")', '1234,50', 1),
                    ('Format(1234.5, "NS=1;NFD=2;NG=0")', '123,45', 1)):
                with self.subTest(extensions=extensions, expression=expression):
                    prepared = vm.prepare(expression)
                    calls = []
                    def profile(frame, event, arg):
                        if event == 'call' and frame.f_code in (formatting._check_decimal.__code__, formatting._grouping.__code__):
                            calls.append(frame.f_code.co_name)
                    previous = sys.getprofile()
                    try:
                        sys.setprofile(profile)
                        result = vm.execute_prepared(prepared)
                    finally:
                        sys.setprofile(previous)
                    self.assertEqual(result, expected)
                    self.assertEqual((calls.count("_check_decimal"), calls.count("_grouping")),
                                     (normalizations, int("NG=" in expression)))

    def test_prepared_decimal_format_uses_native_coefficient_and_carry_operations(self):
        from contextlib import closing
        from yadinassi.text import formatting

        cases = (
            (Decimal('1234.56789'), 'NFD=2;NG=0', '1234,57'),
            (Decimal('-99999.99999'), 'NFD=2;NG=0', '-100000,00'),
            (Decimal('0.' + '9' * 5000), 'NFD=0;NG=0', '1'),
            (Decimal('9' * 5000 + '.5'), 'NFD=0;NG=0', '1' + '0' * 5000),
            (Decimal('123456.789'), 'NS=2;NFD=2;NG=0', '1234,57'),
            (Decimal('1000.000'), 'NG=0', '1000'),
            (Decimal('1e-999999999'), 'NFD=2;NG=0', '0,00'),
            (Decimal('-0e-999999999'), 'NZ=;NFD=2;NG=0', '0,00'),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('R=Format(V,S); Q=Формат(V,S);')
                for value, specification, expected in cases:
                    with self.subTest(extensions=extensions, specification=specification,
                                      value=str(value)[:20]):
                        vm.variables.update(v=value, s=specification)
                        joins = []

                        def profile(frame, event, arg):
                            if (event == 'c_call' and frame.f_code in
                                    (formatting._bsl_format.__code__, formatting._decimal_parts.__code__)
                                    and getattr(arg, '__name__', '') == 'join'):
                                joins.append(frame.f_code.co_name)

                        previous = sys.getprofile()
                        try:
                            sys.setprofile(profile)
                            vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        self.assertEqual(vm.variables['r'], expected)
                        self.assertEqual(vm.variables['q'], expected)
                        self.assertEqual(joins, [])

    def test_bsl_integer_formats_keep_wide_values_and_numeric_masks(self):
        vm = Interpreter()
        # Local Python integer domain, not a native 1C precision claim.
        before = sys.get_int_max_str_digits()
        vm.execute('N=1; For I=1 To 5000 Do N=N*10; EndDo; R=Format(N, "NG=0"); S=Format(-N, "NG=0");')
        self.assertEqual(vm.variables['r'], '1' + '0' * 5000)
        self.assertEqual(vm.variables['s'], '-1' + '0' * 5000)
        self.assertEqual(sys.get_int_max_str_digits(), before)
        for expression, expected in (
                ('Format(0)', ''),
                ('Format(0,"NZ=zero")', 'zero'),
                ('Format(0,"NZ=;NFD=2")', '0,00'),
                ('Format(-15,"NS=1;NFD=0;NG=0")', '-2'),
                ('Format(-4,"NS=1;NFD=0;NG=0")', '0'),
                ('Format(12,"ND=6;NFD=2;NLZ=;NG=0")', '0012,00'),
                ('Format(-12,"NN=0;NG=0")', '(12)'),
                ('Format(True,"BT=Yes")', 'Yes')):
            with self.subTest(expression=expression):
                self.assertEqual(vm.execute(expression), expected)

    def test_hostile_decimal_context_is_unchanged(self):
        with localcontext() as context:
            context.prec = 1
            context.Emax = 1
            context.Emin = -1
            context.rounding = ROUND_DOWN
            for signal in context.traps:
                context.traps[signal] = True
            context.clear_flags()
            before = context.copy()
            self.assertEqual(format_value(Decimal('-9999.995'), 'NFD=2;NG=0;NDS=.'), '-10000.00')
            self.assertEqual(format_value(Decimal('0.0001'), 'NFD=2'), '0,00')
            self.assertEqual(dict(context.flags), dict(before.flags))
            self.assertEqual(dict(context.traps), dict(before.traps))
            self.assertEqual((context.prec, context.Emax, context.Emin, context.rounding),
                             (before.prec, before.Emax, before.Emin, before.rounding))

    def test_rounding_local_properties(self):
        # Finite integer-coefficient reference, not a claimed native grid.
        for coefficient in range(-999, 1000):
            value = Decimal((int(coefficient < 0), tuple(map(int, str(abs(coefficient)))), -3))
            magnitude = (abs(coefficient) + 5) // 10
            expected = ('-' if coefficient < 0 and magnitude else '') + str(magnitude // 100) + '.' + str(magnitude % 100).zfill(2)
            self.assertEqual(format_value(value, "NFD=2;NG=0;NDS=.;NZ=''"), expected)

    def test_grouping_documented_algorithm(self):
        number = Decimal('987654321')
        for mask, expected in [('4', '98765/4321'), ('3,0', '987/654/321'),
                               ('3,2', '98/76/54/321'), ('0', '987654321')]:
            self.assertEqual(format_value(number, 'NG=' + mask + ';NGS=/'), expected)

    def test_numeric_english_locale_keeps_explicit_separators(self):
        vm = Interpreter()
        self.assertEqual(vm.execute('Format(1234.5, "NFD=1;NG=0;L=en")'), '1234.5')
        self.assertEqual(vm.execute('Format(1234.5, "NFD=1;NG=3;NGS=/;NDS=:;L=en")'), '1/234:5')
        self.assertEqual(vm.execute('Format(1234.5, "NFD=1;NG=0;l=en")'), '1234,5')
        with self.assertRaises(ValueError):
            format_value(Decimal('1234.5'), 'NFD=1;L=en')

    def test_zero_and_scale_local_boundaries(self):
        self.assertEqual(format_value(Decimal('-0')), '')
        self.assertEqual(format_value(Decimal('-0'), "NZ='';NFD=2"), '0,00')
        self.assertEqual(format_value(Decimal('1.2300'), 'NG=0'), '1,23')
        self.assertEqual(format_value(Decimal('1E3'), 'NG=0'), '1000')
        self.assertEqual(format_value(Decimal('1E-324'), 'NG=0'), '0,' + '0' * 323 + '1')
        self.assertEqual(format_value(Decimal('1'), 'NFD=500;NG=0'), '1,' + '0' * 500)
        self.assertEqual(format_value(Decimal('1E-500'), 'NG=0'), '0,' + '0' * 499 + '1')
        self.assertEqual(format_value(Decimal('1E-999999999'), 'NFD=2'), '0,00')
        self.assertEqual(format_value(Decimal('1'), 'NS=500;NFD=2'), '0,00')
        self.assertEqual(format_value(Decimal('0.005'), 'NFD=2'), '0,01')

    def test_scanner_local_policy(self):
        self.assertEqual(format_value(Decimal('1.2345'), " nfd = 1 ; ЧДЦ=3;NDS=';';NG=0;"), '1;235')
        self.assertEqual(format_value(Decimal('0'), "NZ='it''s;='"), "it's;=")
        # Generic name/value behavior is witnessed by supplemental cases49–51.
        self.assertEqual(format_value(Decimal('1'), "MYSTERY='a;b';NFD=2"), '1,00')

    def test_unsupported_or_malformed_is_not_plausible_fallback(self):
        for mask in ('NLZ=', 'NN=5', 'ND=33',
                     'DLF=TD', 'L=en_US', 'Л=ru_RU',
                     'NFD=-1', 'NFD=1.5', 'NFD=²',
                     'NDS=', 'NG=0,3', 'NG=3,2,1', 'NG=33', 'NG=-1',
                     "NZ='unterminated", "NZ='valid'junk", 'NFD', 'NFD=2;bad',
                     'NFD=bad;NFD=2', '=value', 'NＦD=2', 'ß=1'):
            with self.subTest(mask=mask), self.assertRaises(ValueError):
                format_value(Decimal(1), mask)
        for value in ('NaN', 'sNaN', 'Infinity', '-Infinity'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                format_value(Decimal(value))

    def test_long_text_mask_and_grouped_result(self):
        literal = '😀' * 4097
        self.assertEqual(format_value(Decimal(0), 'NZ=' + literal), literal)
        self.assertEqual(format_value(literal), literal)
        self.assertEqual(format_value(Decimal('1E4098')),
                         '1' + '\u00a0000' * 1366)

    def test_no_host_hooks(self):
        class Hostile:
            def __str__(self):
                raise AssertionError('must not call arbitrary string hook')
        class DecimalChild(Decimal):
            pass
        for value in (Hostile(), [], 1, 1.5, DecimalChild('1')):
            with self.subTest(kind=type(value)), self.assertRaises(TypeError):
                format_value(value)
            with self.assertRaises(TypeError):
                format_value(Decimal(1), value)

    def test_existing_string_conversion_untouched(self):
        self.assertEqual(format_value(BSLDate(0)), '')
        self.assertEqual(to_string(BSLDate(0)), '01.01.0001 0:00:00')
        self.assertEqual(to_string(Decimal(0)), '0')
        self.assertEqual(to_string(Decimal('1234567.89')), '1\u00a0234\u00a0567,89')
        for value in (True, False, 'abc', None, NULL, BSLDate(100000)):
            self.assertEqual(format_value(value, 'NFD=2;NG=0'), to_string(value))
            self.assertEqual(format_value(value, 'DF=yyyy'),
                             '0001' if type(value) is BSLDate else to_string(value))


if __name__ == '__main__':
    unittest.main()
