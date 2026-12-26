"""Round: owner-observed numeric rules plus explicit context/resource defenses."""

from decimal import Decimal, Inexact, Rounded, ROUND_UP, ROUND_HALF_UP, ROUND_HALF_DOWN, localcontext
import unittest

from yadinassi import BSLError, Interpreter
from yadinassi.numeric.numbers import round_number
from yadinassi.numeric.round_modes import BSLRoundMode


class RoundingTests(unittest.TestCase):
    def setUp(self):
        self.vm = Interpreter(output=lambda text: None)

    def test_native_defaults_and_bilingual_names(self):
        for expression, expected in [
            ('Окр(1.5)', '2'), ('Round(-1.5)', '-2'),
            ('оКр(2.5)', '3'), ('ROUND(-2.5)', '-3'),
            ('Окр(-0.5)', '-1'), ('Round(12.345, 2)', '12.35'),
            ('Round(Истина)', '1'), ('Round("12.75")', '13'),
            ('Round(123456789012345678901234567890.5)', '123456789012345678901234567891'),
        ]:
            with self.subTest(expression=expression):
                actual = self.vm.execute(expression)
                self.assertIs(type(actual), Decimal)
                self.assertEqual(actual, Decimal(expected))

    def test_native_integer_rounding_inside_bsl_and_public_decimal_result(self):
        import sys
        from contextlib import closing

        wide=2**128-1  # Project-local exact int, not a 1C precision claim.
        source=f"""
        Whole=Round({wide})+1;
        Explicit=Окр({wide},0)+1;
        Rounded=Round({wide},-1)+1;
        High=Round(1250,-2,1); Low=Окр(-1250,-2,0);
        FracPrecision=Round(1250,-1.9,1);
        TextPrecision=Round(1250,"-2",1);
        FracInput=Round(1.5); Negative=Окр(-1.5,0,0);
        Zero=Round(-0.5,0,0); BoolValue=Round(True);
        TextValue=Round("12.75"); Huge=Round(123,BigNegativePrecision);
        Fraction=Round(12.345,2); Scale=Round(1.0,2);
        Compact=Round(CompactNumber);
        """
        expected={'whole':wide+1,'explicit':wide+1,'rounded':wide+6,
                  'high':1300,'low':-1200,'fracprecision':1250,'textprecision':1300,
                  'fracinput':2,'negative':-1,'zero':0,'boolvalue':1,'textvalue':13,
                  'huge':0}
        for extensions in (False,True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['bignegativeprecision']=Decimal('-1e1000000')
                vm.variables['compactnumber']=Decimal('1e1000000')
                plan=vm.prepare(source);observed={}
                def capture(frame,event,result):
                    if event=='return' and frame.f_code.co_name=='naked_module' and type(result) is dict:
                        observed.update(result)
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                for key,value in expected.items():
                    with self.subTest(key=key):
                        self.assertEqual(observed[key],value)
                        self.assertIs(type(observed[key]),int)
                        self.assertEqual(vm.variables[key],Decimal(value))
                        self.assertIs(type(vm.variables[key]),Decimal)
                for key,value in (('fraction','12.35'),('scale','1.0'),('compact','1e1000000')):
                    self.assertIs(type(observed[key]),Decimal)
                    self.assertEqual(observed[key].as_tuple(),Decimal(value).as_tuple())

    def test_integer_round_does_not_convert_value_or_precision_to_decimal(self):
        import sys
        from yadinassi.types.values import number
        vm=Interpreter(); self.addCleanup(vm.close)
        plan=vm.prepare('R=Round(7); S=Round(1250,-2,1);')
        conversions=[]
        def capture(frame,event,result):
            if event=='call' and frame.f_code is number.__code__:
                conversions.append(frame.f_locals['value'])
        previous=sys.getprofile();sys.setprofile(capture)
        try:vm.execute_prepared(plan)
        finally:sys.setprofile(previous)
        self.assertEqual(conversions,[])
        self.assertEqual((vm.variables['r'],vm.variables['s']),(Decimal(7),Decimal(1300)))
        # Invalid modes still fail even when rounding would be a no-op.
        for source in ('Round(7,0,True)', 'Round(7,0,"1")', 'Round(0,0,Undefined)',
                       'Round(7,Undefined)', 'Round(7,"no")'):
            with self.subTest(source=source), self.assertRaises(BSLError):
                vm.execute(source)

    def test_native_integer_rounding_matches_independent_quantize_and_large_inputs(self):
        from yadinassi.numeric.numbers import _round_number
        with localcontext() as context:
            context.prec=50
            for value in range(-1050,1051,7):
                for precision in (-5,-3,-2,-1,0,1,4):
                    quantum=Decimal((0,(1,),-precision))
                    for mode,rounding in ((0,ROUND_HALF_DOWN),(1,ROUND_HALF_UP)):
                        self.assertEqual(_round_number(value,precision,mode),
                                         Decimal(value).quantize(quantum,rounding=rounding))
            for value in (50,-50,150,-150,999,-999):
                for mode,rounding in ((0,ROUND_HALF_DOWN),(1,ROUND_HALF_UP)):
                    self.assertEqual(_round_number(value,-2,mode),
                                     Decimal(value).quantize(Decimal('1E+2'),rounding=rounding))
        with localcontext() as context:
            context.prec=2;context.Emax=9;context.Emin=-9
            context.traps[Inexact]=True;context.traps[Rounded]=True
            context.clear_flags()
            self.assertEqual(_round_number(10**5000-1,-1),10**5000)
            self.assertEqual(_round_number(123,Decimal('-1e1000000')),0)
            self.assertEqual(_round_number(-123,Decimal('1e1000000')),-123)
            self.assertFalse(any(context.flags.values()))

    def test_python_rounding_keeps_decimal_quantum_and_signed_zero_policy(self):
        for value,precision,expected in (
                (1250,-2,'1.3E+3'), (7,0,'7'), (Decimal('1.0'),2,'1.0'),
                (Decimal('-0.1'),0,'0'), (Decimal('1e1000000'),0,'1e1000000')):
            result=round_number(value,precision)
            self.assertIs(type(result),Decimal)
            self.assertEqual(result.as_tuple(),Decimal(expected).as_tuple())

    def test_source_rounding_preserves_native_integer_lane(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        wide=2**128-1
        source=f"""Procedure OnStart()
        Message(Round({wide})+1={wide+1});
        Message(Окр({wide},-1)+1={wide+6});
        Message(Round(12.345,2)=12.35);
        EndProcedure""".encode()
        output=[]
        app=SourceApplication(package(code=source),output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['Да']*3)

    def test_native_modes_and_precision(self):
        for value, precision, mode, expected in [
            ('1.5', '0', '0', '1'), ('-1.5', '0', '0', '-1'),
            ('1.5', '0', '1', '2'), ('-1.5', '0', '1', '-2'),
            ('-1.5001', '0', '0', '-2'), ('-1.4999', '0', '1', '-1'),
            ('12.345', '2', '1', '12.35'), ('1250', '-2', '1', '1300'),
            ('-1250', '-2', '0', '-1200'), ('12.345', '1.9', '1', '12.3'),
            ('1250', '-1.9', '1', '1250'), ('12.345', '100', '1', '12.345'),
            ('12.345', '-100', '1', '0'), ('1.5', '0', '2', '2'),
            ('1.5', '0', '-1', '2'), ('1.5', '0', '0.9', '1'),
        ]:
            with self.subTest(value=value, precision=precision, mode=mode):
                self.assertEqual(round_number(Decimal(value), Decimal(precision), Decimal(mode)),
                                 Decimal(expected))
        self.assertEqual(round_number(Decimal('12.345'), '2'), Decimal('12.35'))
        self.assertEqual(round_number(Decimal('12.345'), True), Decimal('12.3'))

    def test_native_enum_modes(self):
        for namespace, low, high in [('РежимОкругления', 'Окр15как10', 'Окр15как20'),
                                     ('RoundMode', 'Round15as10', 'Round15as20')]:
            for sign in ('', '-'):
                self.assertEqual(self.vm.execute(f'Round({sign}1.5, 0, {namespace}.{low})'),
                                 Decimal(sign + '1'))
                self.assertEqual(self.vm.execute(f'Round({sign}1.5, 0, {namespace}.{high})'),
                                 Decimal(sign + '2'))

    def test_native_rejections(self):
        for expression in ['Round("не число")', 'Round(Неопределено)',
                           'Round(12.345, Неопределено)', 'Round(12.345, "x")',
                           'Round(1.5, 0, "1")', 'Round(1.5, 0, Истина)',
                           'Round(1.5, 0, Неопределено)']:
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.vm.execute(expression)

    def test_arity_and_errors_remain_catchable(self):
        for expression in ['Round()', 'Round(1, 0, 1, 2)', 'Round(Новый Массив)',
                           'Round(1, Новый Массив)', 'Round(1, 0, Новый Массив)']:
            with self.subTest(expression=expression):
                self.vm.execute(f'caught = Ложь; Попытка {expression}; Исключение caught = Истина; КонецПопытки;')
                self.assertIs(self.vm.variables['caught'], True)
                self.assertEqual(self.vm.execute('Round(1.5)'), Decimal(2))

    def test_exact_long_coefficients_and_carry_defense(self):
        # Implementation defenses, not additional native platform observations.
        for sign in ('', '-'):
            self.assertEqual(round_number(Decimal(sign + '9' * 200 + '.5')),
                             Decimal(sign + '1' + '0' * 200))
            value = Decimal(sign + '1234567890')
            self.assertEqual(round_number(value, Decimal(100)), value)
        self.assertEqual(round_number(Decimal('-0.5'), mode=BSLRoundMode.ROUND15_AS10), Decimal(0))
        self.assertFalse(round_number(Decimal('-0.5'), mode=BSLRoundMode.ROUND15_AS10).is_signed())
        self.assertEqual(round_number(Decimal('0.50000000001'), mode=Decimal(0)), Decimal(1))

    def test_independent_of_host_context_and_flags(self):
        value = Decimal('-123456789012345678901234567890.555')
        expected = Decimal('-123456789012345678901234567890.56')
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_UP
            context.Emax = 9
            context.Emin = -9
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            context.clear_flags()
            self.assertEqual(round_number(value, Decimal('2.9')), expected)
            self.assertFalse(any(context.flags.values()))

    def test_huge_precision_and_modes_do_not_expand_requested_scale(self):
        # Output work is input-sized; these are resource defenses, not native caps.
        value = Decimal('12.345')
        for precision, expected in [('1e1000000', value), ('-1e1000000', Decimal(0))]:
            self.assertEqual(round_number(value, Decimal(precision)), expected)
        self.assertEqual(round_number(Decimal('1.5'), mode=Decimal('1e1000000')), Decimal(2))
        self.assertEqual(round_number(Decimal('1.5'), mode=Decimal('1e-1000000')), Decimal(1))
        self.assertEqual(round_number(Decimal('1e1000000')), Decimal('1e1000000'))
        self.assertEqual(round_number(Decimal('1e-1000000')), Decimal(0))

    def test_coefficient_algorithm_matches_independent_quantize_reference(self):
        # Algorithm regression grid, distinct from owner-derived native evidence.
        with localcontext() as context:
            context.prec = 50
            for coefficient in range(-1015, 1016, 7):
                value = Decimal((coefficient < 0, tuple(map(int, str(abs(coefficient)))), -2))
                for precision in range(-3, 5):
                    quantum = Decimal((0, (1,), -precision))
                    for mode, rounding in [(0, ROUND_HALF_DOWN), (1, ROUND_HALF_UP)]:
                        with self.subTest(coefficient=coefficient, precision=precision, mode=mode):
                            self.assertEqual(round_number(value, Decimal(precision), Decimal(mode)),
                                             value.quantize(quantum, rounding=rounding))

    def test_nonfinite_inputs_rejected_without_context_errors(self):
        for value in ['NaN', 'sNaN', 'Infinity', '-Infinity']:
            for position in range(3):
                args = [Decimal('1.5'), Decimal(0), Decimal(1)]
                args[position] = Decimal(value)
                with self.subTest(value=value, position=position), self.assertRaises((TypeError, ValueError)):
                    round_number(*args)


if __name__ == '__main__':
    unittest.main()
