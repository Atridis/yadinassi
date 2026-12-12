"""External namespace operations retain their live context boundary."""
import unittest
from contextlib import closing
from decimal import Decimal
from yadinassi import Interpreter
from yadinassi.types.errors import BSLRuntimeError

class DirectSourceAssertions:
    def check_source(self, source, *, expected=None, error=None, touches=0, setup=None, kind=BSLRuntimeError):
        vm=Interpreter(allow_extensions=True)
        calls=[]
        def touch():
            calls.append('touch')
            return Decimal(7)
        vm.register_function('Touch',touch)
        try:
            if setup:setup(vm)
            if error is None:
                vm.execute(source,'externals.bsl')
                self.assertEqual(vm.variables,expected)
            else:
                with self.assertRaises(kind) as caught:
                    vm.execute(source,'externals.bsl')
                self.assertNotIn('r',vm.variables)
            self.assertEqual(calls,['touch']*touches)
            if error is not None:self.assertIn(error,str(caught.exception))
        finally:
            vm.close()


class DirectASTExternalTests(DirectSourceAssertions,unittest.TestCase):
    def test_system_reads_shadowing_and_write_effect_order(self):
        for source, checks in (
            ('R=Chars.LF;', {'expected': {'r': '\n'}}),
            ('R=String(ErrorCategory.Other);', dict(error='Other', touches=0)),
            ('Chars=Touch(); R=Chars; S=Символы.ПС;',
             dict(expected={'chars': 7, 'r': 7, 's': '\n'}, touches=1)),
            ('For Chars=Touch() To 9 Do EndDo; R=Chars; S=Символы.ПС;',
             dict(expected={'chars': 10, 'r': 10, 's': '\n'}, touches=1)),
            ('A=New Array; A.Add(2); For Each Chars In A Do EndDo; R=Chars; S=Символы.ПС; N=A.Count(); A=Undefined;',
             dict(expected={'a': None, 'chars': 2, 'r': 2, 's': '\n', 'n': 1})),
            ('Function F(Val Chars) Return Chars+1;EndFunction;R=F(3);', {'expected': {'r': 4}}),
            ('Function F() Var Chars;Chars=7;Return Chars;EndFunction;R=F();', {'expected': {'r': 7}}),
            ('Function F() Chars=Touch(); Return Chars; EndFunction; R=F(); S=Chars.LF;',
             dict(expected={'r': 7, 's': '\n'}, touches=1)),
            ('Procedure P(X) X=1;EndProcedure;P(Chars);', dict(error='только для чтения', touches=0)),
            ('Var Chars;R=Chars.LF;', dict(error='не является значением объектного типа', touches=0)),
        ):
            with self.subTest(source=source):self.check_source(source,**checks)

        # The ordinary borrowed reference refuses writes and leaves the
        # canonical namespace intact; this is not an owned form attribute.
        with closing(Interpreter()) as vm:
            plan=vm.prepare('Procedure P(X) X=1;EndProcedure;Before=Chars.LF;'
                            'Caught=False;Try P(Символы);Except Caught=True;'
                            'Problem=ErrorDescription();EndTry;After=Символы.LF;')
            vm.execute_prepared(plan)
            self.assertIs(vm.variables['caught'],True)
            self.assertIn('только для чтения',vm.variables['problem'])
            self.assertEqual((vm.variables['before'],vm.variables['after']),('\n','\n'))
            self.assertNotIn('символы',vm.variables)

    def test_reserved_name_read_write_and_scope(self):
        for source, checks in (
            ('ThisObject=Touch();', dict(error='только для чтения', touches=1)),
            ('Var ThisObject;ThisObject=7;R=ThisObject;', {'expected': {'r': 7, 'thisobject': 7}}),
            ('Function F(Val ThisObject) ThisObject=ThisObject+1;Return ThisObject;EndFunction;R=F(3);', {'expected': {'r': 4}}),
            ('Function F() ThisObject=Touch();Return 1;EndFunction;R=F();', dict(error='только для чтения', touches=1)),
        ):
            with self.subTest(source=source):self.check_source(source,**checks)
        self.check_source('ThisObject=Touch();R=ThisObject;',setup=lambda vm:vm.variables.update(thisobject=Decimal(1)),expected={'r':7,'thisobject':7},touches=1)

        # A standalone owner can be captured during startup, but its public
        # exports are not ready until the first execution completes.
        for prepared in (False,True):
            with self.subTest(prepared=prepared),closing(Interpreter()) as vm:
                def run(source):
                    if prepared:return vm.execute_prepared(vm.prepare(source))
                    return vm.execute(source)
                run('Var Shared Export;Shared=7;Captured=ThisObject;EarlyBlocked=False;'
                    'Try Early=Captured.Shared;Except EarlyBlocked=True;EndTry;')
                self.assertIs(vm.variables['earlyblocked'],True)
                self.assertNotIn('early',vm.variables)
                self.assertEqual(run('Captured.Shared'),7)
                self.assertEqual(run('ЭтотОбъект.Shared'),7)
                run('Shared=11;')
                self.assertEqual(run('Captured.Shared'),11)
