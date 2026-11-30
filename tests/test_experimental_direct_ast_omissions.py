"""Omitted slots are validated at the reached call before argument effects."""
from contextlib import closing
import unittest
from yadinassi import Interpreter
from yadinassi.types.errors import BSLError
from test_experimental_direct_ast_externals import DirectSourceAssertions

class OmissionTests(DirectSourceAssertions,unittest.TestCase):
    def test_omitted_slots_and_unreachable_calls(self):
        for source, checks in (
            ('R=1;If False Then A=New Array(,Touch());EndIf;', {'expected': {'r': 1}}),
            ('R=1;If False Then A=New Structure(,Touch());EndIf;', {'expected': {'r': 1}}),
            ('A=New Array(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('A=New Map(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('A=New Structure(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('A=New Array;A.Insert(Touch(),);', dict(error='Пропуск аргументов', touches=0)),
            ('A=New Array;A.Set(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('A=New Array;A.Add(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('New Array().Insert(Touch(),);', dict(error='Недопустимое обращение', touches=0, kind=BSLError)),
            ('R=Touch(,Touch());', dict(error='Пропуск аргументов', touches=0)),
            ('R=StrFindByRegularExpression("ab","a",,,).Value;', {'expected': {'r': 'a'}}),
            ('R=New NumberQualifiers(,,);', dict(error='Пропуск аргументов', touches=0)),
        ):
            with self.subTest(source=source):self.check_source(source,**checks)

    def test_required_builtin_holes_reject_before_actuals(self):
        expressions = (
            'Format(, Tick())', 'Формат(, Tick())', 'NStr(, Tick())', 'НСтр(, Tick())',
            'Int(, Tick())', 'Цел(, Tick())', 'Min(, Tick())', 'Мин(, Tick())',
            'Max(Tick(), , Tick())', 'Макс(Tick(), , Tick())',
        )
        for prepared in (False, True):
            with closing(Interpreter()) as vm:
                vm.execute('Var Calls; Calls=0; Function Tick() Calls=Calls+1; Return 1; EndFunction')
                for expression in expressions:
                    with self.subTest(prepared=prepared, expression=expression):
                        with self.assertRaises(BSLError):
                            if prepared:
                                vm.execute_prepared(vm.prepare(expression))
                            else:
                                vm.execute(expression)
                        self.assertEqual(vm.execute('Calls'), 0)
                self.assertEqual(vm.execute('Max(1, 3, 2)'), 3)
                self.assertEqual(vm.execute(
                    'Function Min(Val x=4, Val y=9) Return x+y; EndFunction\nMin(, 11)'), 15)
