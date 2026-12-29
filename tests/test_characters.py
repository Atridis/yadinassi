"""Native PR30 character regressions plus explicitly broader robustness tests."""

import ast
import sys
from decimal import Decimal, Inexact, Rounded, ROUND_UP, localcontext
import unittest

from yadinassi import BSLError, Interpreter
from yadinassi.text.strings import character, character_code


class CharacterTests(unittest.TestCase):
    def setUp(self):
        self.vm = Interpreter(output=lambda message: None)

    def test_bilingual_case_insensitive_aliases(self):
        for expression, expected in [('сИмВоЛ(1103)', 'я'), ('CHAR(65)', 'A'),
                                     ('кОдСиМвОлА("Я")', Decimal(1071)),
                                     ('CHARCODE("AB", 2)', Decimal(66))]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), type(expected))
                self.assertEqual(actual, expected)

    def test_native_character_code_units(self):
        for code in [0, 1, 65, 1103, 55357, 56832, 65535]:
            with self.subTest(code=code):
                value = self.vm.execute(f'Char({code})')
                self.assertIs(type(value), str)
                self.assertEqual(value, chr(code))
                self.assertEqual(character_code(value), Decimal(code))

    def test_native_character_invalid_range_returns_empty(self):
        for code in [-1, 65536, 99999999999999999999999999999999999999]:
            with self.subTest(code=code):
                self.assertEqual(self.vm.execute(f'Символ({code})'), '')

    def test_native_character_fraction_and_conversions(self):
        for expression, expected in [('Char(65.9)', 'A'), ('Char(0.0001)', '\0'),
                                     ('Char("65")', 'A'), ('Char(True)', '\1')]:
            with self.subTest(expression=expression):
                self.assertEqual(self.vm.execute(expression), expected)
        with self.assertRaises(BSLError):
            self.vm.execute('Символ(Неопределено)')

    def test_native_code_default_and_position(self):
        for expression, expected in [('CharCode("АБ")', 1040),
                                     ('CharCode("АБ", 1.9)', 1040),
                                     ('CharCode(123)', 49),
                                     ('CharCode("АБ", "2")', 1041)]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), Decimal)
                self.assertEqual(actual, Decimal(expected))

    def test_prepared_charcode_reads_a_single_utf16_unit(self):
        from contextlib import closing
        from yadinassi.text import strings
        samples = ('A😀B' * 4096, 'ё漢' * 8192, 'abc' * 4096,
                   '\ud83d\ude00X😀\ud800\udfff\0\ufeff',
                   '\ud83dX\ude00', '', 'A', 'Я')
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('R=КодСимвола(S, P);')
                for text in samples:
                    data = text.encode('utf-16-le', errors='surrogatepass')
                    length = len(data) // 2
                    vm.variables['s'] = text
                    positions = (0, 1, 2, 3, 4, length - 1, length, length + 1,
                                 Decimal('1.9'), Decimal('0.9'), Decimal('-1.9'),
                                 Decimal('1e1000000'), Decimal('-1e1000000'), '2')
                    for position in positions:
                        with self.subTest(extensions=extensions, text=text[:8],
                                          position=position):
                            index = (int(position) if -1 <= Decimal(position) <= length + 1 else 0)
                            expected = (int.from_bytes(data[2*index-2:2*index], 'little')
                                        if 1 <= index <= length else -1)
                            vm.variables['p'] = position
                            joins = 0
                            def capture(frame, event, arg):
                                nonlocal joins
                                if (event == 'c_call' and frame.f_code.co_filename == strings.__file__
                                        and getattr(arg, '__name__', '') == 'join'):
                                    joins += 1
                            previous = sys.getprofile()
                            try:
                                sys.setprofile(capture)
                                vm.execute_prepared(plan)
                            finally:
                                sys.setprofile(previous)
                            self.assertIs(type(vm.variables['r']), Decimal)
                            self.assertEqual(vm.variables['r'], Decimal(expected))
                            result = character_code(text, position)
                            self.assertIs(type(result), Decimal)
                            self.assertEqual(result, Decimal(expected))
                            self.assertEqual(joins, 0)  # No full code-unit string for one lookup.

    def test_native_code_empty_and_bounds(self):
        for expression in ['CharCode("")', 'CharCode("АБ", 0)',
                           'CharCode("АБ", -1)', 'CharCode("АБ", 3)']:
            with self.subTest(expression=expression):
                self.assertEqual(self.vm.execute(expression), Decimal(-1))

    def test_literal_string_pairs_are_direct_python_without_losing_bsl_conversion(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('A="abc"+"def"; B="ёж"+"🙂"; C="x"+2; D=20+22;')
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[k] for k in ('a', 'b', 'c', 'd')],
                         ['abcdef', 'ёж🙂', 'x2', 42])
        tree = ast.parse(plan._plan.generated_source)
        assignments = {node.targets[0].id: node.value for node in ast.walk(tree)
                       if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
        self.assertTrue(all(isinstance(assignments[k], ast.BinOp) for k in ('a', 'b', 'd')))
        self.assertEqual(assignments['c'].func.id, '_String')

    def test_stored_plain_string_pairs_keep_direct_addition(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('A="ёж"; B="🙂"; C=A+B; Plain=C+"!"; Mixed=A+2; N=19+23;')
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[k] for k in ('plain', 'mixed', 'n')], ['ёж🙂!', 'ёж2', 42])
        source = plan._plan.generated_source
        self.assertIn('c = a + b', source)
        self.assertIn("plain = c + '!'", source)
        self.assertEqual(source.count('_String('), 1)

    def test_raw_surrogate_literals_still_rejoin(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        for script in (f'R="{chr(55357)}"+"{chr(56832)}"; R',
                       f'A="{chr(55357)}"; B="{chr(56832)}"; R=A+B; R'):
            with self.subTest(script=repr(script)):
                plan = vm.prepare(script)
                self.assertEqual(vm.execute_prepared(plan), '😀')
                self.assertIn('_String(', plan._plan.generated_source)

    def test_native_surrogate_pair(self):
        self.assertEqual(self.vm.execute('Char(55357) + Символ(56832)'), '😀')
        self.assertEqual(self.vm.execute('CharCode("😀", 1)'), Decimal(55357))
        self.assertEqual(self.vm.execute('КодСимвола("😀", 2)'), Decimal(56832))
        self.assertEqual(self.vm.execute('СтрДлина(Char(55357) + Char(56832))'), Decimal(2))

    def test_message_outputs_adjacent_utf16_units_as_one_character(self):
        output = []
        vm = Interpreter(output.append)
        self.addCleanup(vm.close)
        vm.execute('Halves=New Array; Halves.Add(Left("🙂",1)); '
                   'Halves.Add(Right("🙂",1)); Message(Halves[0]+Halves[1]);')
        self.assertEqual(output, ['🙂'])
        vm.execute('Message(Halves[0]);')
        self.assertEqual(output[-1], chr(55357))

    def test_concat_joins_utf16_across_runtime_and_static_values(self):
        for prepared in (False, True):
            for expression in (
                'Char(55357) + Char(56832)',
                'Left("😀", 1) + Right("😀", 1)',
                'Mid("A😀B", 2, 1) + Сред("A😀B", 3, 1)',
                'A + B',
            ):
                with self.subTest(prepared=prepared, expression=expression):
                    vm = Interpreter()
                    self.addCleanup(vm.close)
                    vm.execute('A = Char(55357); B = Char(56832);')
                    source = 'Result = ' + expression + ';'
                    if prepared:
                        vm.execute_prepared(vm.prepare(source))
                    else:
                        vm.execute(source)
                    self.assertEqual(vm.variables['result'], '😀')
                    self.assertEqual(vm.execute('Char(56832) + Char(55357)'), '\ude00\ud83d')

    def test_stored_utf16_builtin_results_rejoin_in_the_same_block(self):
        for left, right in (('Char(55357)', 'Символ(56832)'),
                            ('Left("😀", 1)', 'Right("😀", 1)')):
            with self.subTest(left=left, right=right):
                vm = Interpreter()
                self.addCleanup(vm.close)
                plan = vm.prepare(f'A={left}; B={right}; Alias=A; R=Alias+B; N=19+23;')
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'], '😀')
                self.assertEqual(vm.variables['n'], 42)
                source = plan._plan.generated_source
                self.assertIn('n = 19 + 23', source)
                self.assertEqual(source.count('_String('), 1)

    def test_stored_text_composes_at_each_addition_in_a_chain(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('A=Left("😀",1); B=Right("😀",1); '
                          'R=(A+B)+2; N=(19+23)+1; '
                          'P="ab"; Q="cd"; Plain=(P+Q)+"!";')
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[k] for k in ('r', 'n', 'plain')],
                         ['😀2', 43, 'abcd!'])
        generated = plan._plan.generated_source
        self.assertIn('n = 19 + 23 + 1', generated)
        self.assertIn("plain = p + q + '!'", generated)
        self.assertIn('r = _String(_String(a, b), 2)', generated)

    def test_stored_text_uses_the_same_rule_in_return_and_tail_expression(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        for program, expected in (
                ('A=Left("😀",1); B=Right("😀",1); A+B', '😀'),
                ('Function F() A="value: "; Return A+2; EndFunction F()', 'value: 2'),
                ('Function F() A="left"; B="right"; Return A+B; EndFunction F()', 'leftright')):
            with self.subTest(program=program):
                plan = vm.prepare(program)
                self.assertEqual(vm.execute_prepared(plan), expected)
                self.assertIn('return a + b' if expected == 'leftright' else 'return _String(',
                              plan._plan.generated_source)

    def test_builtin_string_with_numeric_suffix_needs_only_the_text_adapter(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('A=Строка(2); Stored=A+4; Inline=String(2)+4; '
                          'Plain=String(2)+"!"; Pair=String(2)+Строка(4); '
                          'B=Строка(4); StoredPair=A+B; N=19+23;')
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[k] for k in ('stored','inline','plain','pair','storedpair','n')],
                         ['24', '24', '2!', '24', '24', 42])
        self.assertEqual(plan._plan.generated_source.count('_String('), 2)

    def test_string_with_scalar_literal_preserves_direct_neighboring_additions(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        source = ('N=19+23; B=String(2); '
                  'Empty=B+Undefined; Stored=B+2.25; Text=B+"!"; '
                  'Flag=Строка(2)+Истина; Fraction=String(2)+(-1.5); '
                  'Number=1.5+2.5;')
        plan = vm.prepare(source)
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[key] for key in
                          ('n', 'flag', 'empty', 'fraction', 'stored', 'text', 'number')],
                         [42, '2Да', '2', '2-1,5', '22,25', '2!', Decimal(4)])
        generated = plan._plan.generated_source
        self.assertEqual(generated.count('_String('), 4)
        self.assertIn('n = 19 + 23', generated)
        self.assertIn("text = b + '!'", generated)
        self.assertRegex(generated, r'number = _K\[\d+\] \+ _K\[\d+\]')

    def test_builtin_utf16_join_does_not_wrap_numeric_addition_or_shadowed_names(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare(
            'Text = ЛеВ("😀", 1) + ПраВ("😀", 1); '
            'N = 19 + 23; '
            'Function Char(Val Code) Return Code; EndFunction '
            'Shadowed = Char(2) + 3;'
        )
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['text'], '😀')
        self.assertEqual(vm.variables['n'], Decimal(42))
        self.assertEqual(vm.variables['shadowed'], Decimal(5))
        tree = ast.parse(plan._plan.generated_source)
        sums = [node for node in ast.walk(tree)
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)]
        self.assertEqual(len(sums), 2)
        self.assertTrue(any(isinstance(node.left, ast.Call) for node in sums))
        self.assertEqual(sum(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                             and node.func.id == '_String' for node in ast.walk(tree)), 1)

    def test_dynamic_add_evaluates_operands_once_in_order(self):
        for prepared in (False, True):
            with self.subTest(prepared=prepared):
                output = []
                vm = Interpreter(output.append)
                self.addCleanup(vm.close)
                source = (
                    'Function First(Val Input) Message("left"); Return Input; EndFunction '
                    'Function Second(Val Input) Message("right"); Return Input; EndFunction '
                    'Joined = First(Char(55357)) + Second(Char(56832)); '
                    'Mixed = First("x") + 2; Numeric = First(19) + Second(23);'
                )
                if prepared:
                    vm.execute_prepared(vm.prepare(source))
                else:
                    vm.execute(source)
                self.assertEqual(output, ['left', 'right', 'left', 'left', 'right'])
                self.assertEqual(vm.variables['joined'], '😀')
                self.assertEqual(vm.variables['mixed'], 'x2')
                self.assertEqual(vm.variables['numeric'], Decimal(42))

    def test_forwarded_string_adapts_addition_not_the_routine_or_numeric_loop(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare(
            'Function Pass(Val X) Return X; EndFunction '
            'Function Changed(Val X) X=7; Return X; EndFunction '
            'Text=Pass("x")+2+3; ChangedValue=Changed("x")+2; '
            'L=0; R=0; For I=1 To 4 Do L=Pass(I)+L; R=R+Pass(I); EndDo;')
        source = plan._plan.generated_source
        tree = ast.parse(source)
        loop = next(node for node in ast.walk(tree) if isinstance(node, ast.While))
        self.assertNotIn('_ExtensionAdd', ast.unparse(loop))
        self.assertEqual(sum(isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
                             for node in ast.walk(loop)), 2)
        vm.execute_prepared(plan)
        self.assertEqual([vm.variables[name] for name in ('text', 'changedvalue', 'l', 'r')],
                         ['x23', Decimal(9), Decimal(10), Decimal(10)])

    def test_direct_routine_string_defaults_and_literal_returns_keep_string_addition(self):
        cases = (
            ('Function Pass(Val X="d") Return X; EndFunction', 'Pass()', 'd2'),
            ('Function Pass(Val X="d", Val Y=0) Return X; EndFunction', 'Pass(,5)', 'd2'),
            ('Function Pass(Val X) Return "d"; EndFunction', 'Pass(4)', 'd2'),
            ('Function Pass(Val X) X="d"; Return X; EndFunction', 'Pass(4)', 'd2'),
            ('Function Pass(Val X=3) Return X; EndFunction', 'Pass()', Decimal(5)),
            ('Function Pass(Val X="d") Return X; EndFunction', 'Pass(4)', Decimal(6)),
        )
        for declaration, expression, expected in cases:
            for prepared in (False, True):
                with self.subTest(expression=expression, declaration=declaration, prepared=prepared):
                    vm = Interpreter()
                    try:
                        source = declaration + ' R=' + expression + '+2;'
                        plan = vm.prepare(source)
                        if isinstance(expected, Decimal):
                            self.assertNotIn('_ExtensionAdd', plan._plan.generated_source)
                        if prepared:
                            vm.execute_prepared(plan)
                        else:
                            vm.execute(source)
                        self.assertEqual(vm.variables['r'], expected)
                    finally:
                        vm.close()

    def test_default_string_return_is_adapted_in_call_arguments_and_conditions(self):
        seen = []
        vm = Interpreter(output=seen.append)
        self.addCleanup(vm.close)
        plan = vm.prepare(
            'Function Pass(Val X="d") Return X; EndFunction '
            'Message(Pass()+2+3); A=New Array; A.Add(Pass()+3); '
            'If Pass()+4="d4" Then R=1; EndIf;')
        vm.execute_prepared(plan)
        self.assertEqual(seen, ['d23'])
        self.assertEqual(vm.execute('A[0]'), 'd3')
        self.assertEqual(vm.variables['r'], Decimal(1))

    def test_known_numeric_loop_uses_direct_add(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        source = (
            'Function Inc(Val X) Return X + 1; EndFunction '
            'R = 0; For I = 1 To 4 Do R = R + Inc(I); EndDo;'
        )
        plan = vm.prepare(source)
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], Decimal(14))
        tree = ast.parse(plan._plan.generated_source)
        routine_adds = [node.value for node in ast.walk(tree) if isinstance(node, ast.Return)
                        and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Add)]
        self.assertTrue(any(isinstance(add.left, ast.Name) and isinstance(add.right, ast.Constant)
                            and add.right.value == 1 for add in routine_adds))
        loop = next(node for node in ast.walk(tree) if isinstance(node, ast.While))
        self.assertTrue(any(isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp)
                            and isinstance(node.value.op, ast.Add)
                            and isinstance(node.value.right, ast.Call) for node in loop.body))
        self.assertFalse(any(isinstance(node, ast.Name) and node.id in ('_String', '_concatenate')
                             for node in ast.walk(loop)))

    def test_concat_keeps_existing_reassembly_inside_an_operand(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.variables["value"] = "a\ud83d\ude00b"
        self.assertEqual(vm.execute('Value + "!"'), "a😀b!")

    def test_character_composes_with_utf16_string_operations(self):
        self.assertEqual(self.vm.execute('CharCode("A😀B", 4)'), Decimal(66))
        self.assertEqual(self.vm.execute('CharCode(Left("😀", 1))'), Decimal(55357))
        self.assertEqual(self.vm.execute('CharCode(Right("😀", 1))'), Decimal(56832))
        self.assertEqual(self.vm.execute('Find("a" + Char(0) + "b", Char(0))'), Decimal(2))
        self.assertEqual(self.vm.execute('StrLen(Char(0) + Char(0))'), Decimal(2))

    def test_existing_internal_serialization_preserves_units(self):
        for expression in ['Char(0)', 'Char(55357)', 'Char(56832)',
                           'Char(65535)', 'Char(55357) + Char(56832)']:
            with self.subTest(expression=expression):
                self.vm.execute('Value = ' + expression)
                self.assertTrue(self.vm.execute(
                    '(ValueFromStringInternal(ValueToStringInternal(Value)) = Value)'))
        self.assertEqual(self.vm.execute('ValueToStringInternal(Char(55357))'),
                         '{"S",""\\d83d"}')

    def test_truncate_then_range_is_the_interpreter_boundary_contract(self):
        # These fractional boundaries are not separate native observations.
        for value, expected in [('-0.9', '\0'), ('65535.9', '\uffff'),
                                ('65536.1', ''), ('-1.9', '')]:
            self.assertEqual(character(Decimal(value)), expected)
        for value, expected in [('0.9', -1), ('1.9', 65), ('2.9', 66), ('3.1', -1)]:
            self.assertEqual(character_code('AB', Decimal(value)), Decimal(expected))

    def test_huge_exponents_are_bounded_without_expanding_integers(self):
        # Python-host robustness, not a claim about native numeric limits.
        self.assertEqual(character(Decimal('1e1000000')), '')
        self.assertEqual(character(Decimal('-1e1000000')), '')
        self.assertEqual(character(Decimal('1e-1000000')), '\0')
        self.assertEqual(character_code('AB', Decimal('1e1000000')), Decimal(-1))
        self.assertEqual(character_code('AB', Decimal('-1e1000000')), Decimal(-1))

    def test_host_decimal_context_cannot_change_results(self):
        with localcontext() as context:
            context.prec = 1
            context.rounding = ROUND_UP
            context.Emax = 9
            context.Emin = -9
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            context.clear_flags()
            self.assertEqual(character(Decimal('55357.9')), '\ud83d')
            self.assertEqual(character_code('😀', Decimal('1.9')), Decimal(55357))
            self.assertEqual(character(Decimal('1e1000000')), '')
            self.assertFalse(any(context.flags.values()))

    def test_arity_and_conversion_errors_are_catchable(self):
        expressions = ['Char()', 'Char(65, 1)', 'CharCode()', 'CharCode("A", 1, 2)',
                       'Char("bad")', 'Char(New Array)', 'CharCode("A", Undefined)',
                       'CharCode("A", "bad")', 'CharCode("A", New Array)']
        for expression in expressions:
            with self.subTest(expression=expression):
                with self.assertRaises(BSLError):
                    self.vm.execute(expression, 'characters.bsl')
                self.assertTrue(self.vm.execute(
                    'Caught = False; Try ' + expression +
                    '; Except Caught = True; EndTry; Caught'))
                self.assertEqual(self.vm.execute('CharCode(Char(65))'), Decimal(65))

    def test_nonfinite_python_inputs_rejected(self):
        for value in ['NaN', 'sNaN', 'Infinity', '-Infinity']:
            with self.subTest(value=value):
                with self.assertRaises((ValueError, ArithmeticError)):
                    character(Decimal(value))
                with self.assertRaises((ValueError, ArithmeticError)):
                    character_code('A', Decimal(value))


if __name__ == '__main__':
    unittest.main()
