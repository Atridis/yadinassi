import unittest
from decimal import Decimal
from unittest.mock import patch
from yadinassi import Interpreter
from yadinassi.execution.direct import python_direct
from yadinassi.syntax.parser import parse
from yadinassi.execution.codegen.direct_boundaries import BoundaryContext,BoundaryViolation

class BoundarySetupTests(unittest.TestCase):
    def test_single_context_and_live_registry_no_throwaway_copy(self):
        vm=Interpreter();self.addCleanup(vm.close)
        plan=vm.prepare_program(parse('R=3;'))
        original=python_direct.make_boundary;created=[]
        def factory(*args,**kwargs):
            context=original(*args,**kwargs);created.append(context);return context
        with patch.object(python_direct,'make_boundary',factory):vm.execute_prepared(plan)
        self.assertEqual(len(created),1);self.assertIs(created[0]._services,vm.functions)
        self.assertEqual(vm.variables['r'],Decimal(3))
    def test_shared_boundary_class_keeps_independent_owner_leases(self):
        first = Interpreter()
        second = Interpreter()
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        seen = []
        left = python_direct.make_boundary(first, _parent_check=lambda: seen.append('left'))
        right = python_direct.make_boundary(second, _parent_check=lambda: seen.append('right'))
        self.assertIs(type(left), type(right))
        self.assertIsNot(left, right)
        left.enter()
        right.enter()
        seen.clear()
        try:
            left._check_effect()
            right._check_effect()
            left.revoke()
            with self.assertRaises(BoundaryViolation):
                left._check_effect()
            right._check_effect()
            self.assertEqual(seen, ['left', 'right', 'right'])
        finally:
            right.leave()
            left.leave()

    def test_failure_before_context_restores_active_flag(self):
        vm=Interpreter();self.addCleanup(vm.close)
        plan=vm.prepare_program(parse('R=3;'))
        with patch('yadinassi.execution.direct.python_direct_imports.initialize',side_effect=ValueError('before context')):
            with self.assertRaisesRegex(ValueError,'before context'):vm.execute_prepared(plan)
        self.assertFalse(vm._direct_active)
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],Decimal(3))
    def test_close_and_registry_replacement_are_live(self):
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close)
        vm.register_function('F',lambda:Decimal(1));plan=vm.prepare_program(parse('R=F();'))
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],Decimal(1))
        vm.register_function('F',lambda:Decimal(2));vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'],Decimal(2))
        vm.register_function('F',lambda:vm.close())
        with self.assertRaises(BoundaryViolation):vm.execute_prepared(plan)

if __name__=='__main__':unittest.main()
