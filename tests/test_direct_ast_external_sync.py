"""Synchronization belongs to external callbacks, not native expressions."""
import unittest
from decimal import Decimal as D
from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

class ExternalSyncTests(unittest.TestCase):
    def test_table_sum_both_loop_sizes(self):
        for n in (4, 32):
            with self.subTest(n=n):
                vm=Interpreter()
                self.addCleanup(vm.close)
                plan=vm.prepare(f'T=New ValueTable;T.Columns.Add("N");For I=0 To {n-1} Do Row=T.Add();Row.N=I;EndDo;R=0;For I=0 To {n-1} Do R=R+T.Get(I).N;EndDo;')
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'],D(n*(n-1)//2))

    def test_external_get_set_call_see_latest_locals_and_reload(self):
        from yadinassi.types.values import BSLObject, HostFunction
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close);seen=[]

        class Host(BSLObject):
            def get_member(self, name):
                if name.casefold() == 'value':
                    seen.append(('get',vm.variables['x']))
                    vm.variables['x']=D(5)
                    return D(2)
                if name.casefold() == 'touch':
                    return HostFunction(name, self.touch)
                return super().get_member(name)

            def set_member(self, name, value):
                if name.casefold() == 'value':
                    seen.append(('set',vm.variables['x'],value))
                    vm.variables['x']=D(8)
                else:
                    super().set_member(name,value)

            def touch(self, value):
                seen.append(('call',vm.variables['x'],value))
                vm.variables['x']=D(11)
                return value

        vm.register_type('PythonHost', Host)
        vm.execute('H=New PythonHost;X=3;Y=H.Value;R=X+Y;H.Value=7;S=X;Z=H.Touch(9);Final=X;')
        self.assertEqual(seen,[('get',D(3)),('set',D(5),D(7)),('call',D(8),D(9))])
        self.assertEqual((vm.variables['r'],vm.variables['s'],vm.variables['final']),(D(7),D(8),D(11)))

    def test_host_getter_exception_reloads_and_close_cannot_be_caught(self):
        from yadinassi.types.values import BSLObject
        for close in (False,True):
            vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close)
            calls=[]

            class Host(BSLObject):
                def get_member(self, name):
                    if name.casefold() != 'value':
                        return super().get_member(name)
                    calls.append(name)
                    vm.variables['x']=D(9)
                    if close:vm.close()
                    raise ValueError('host failure')

            vm.register_type('PythonHost',Host)
            vm.execute('H=New PythonHost;')
            if close:
                with self.assertRaises(BoundaryViolation):
                    vm.execute('X=3;Try Y=H.Value;Except Caught=True;EndTry;After=1;')
                self.assertTrue({'y','caught','after'}.isdisjoint(vm.variables))
            else:
                vm.execute('X=3;Try Y=H.Value;Except R=X;EndTry;')
                self.assertEqual(vm.variables['r'],D(9))
            self.assertEqual(calls,['Value'])

    def test_opaque_arithmetic_close_prevents_public_native_alias_mutation(self):
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray
        for operation in ('A.Add(7);','A[0]=7;'):
            vm=Interpreter();self.addCleanup(vm.close);array=PlainArray([D(3)])
            class Opaque:
                def __add__(self,value):vm.close();return D(1)
            vm.variables.update(a=array,x=Opaque())
            with self.assertRaises(BoundaryViolation):vm.execute('R=X+1;'+operation+'After=1;')
            self.assertEqual(list(array),[D(3)]);self.assertNotIn('after',vm.variables)
    def test_reflected_host_add_checks_revocation_without_changing_native_loop(self):
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray

        for close in (False, True):
            with self.subTest(close=close):
                vm = Interpreter()
                self.addCleanup(vm.close)
                seen = []

                class HostNumber:
                    def __radd__(self, value):
                        seen.append(('enter', value))
                        if close:
                            vm.close()
                        seen.append(('return', value))
                        return D(9)

                array = PlainArray([D(3)])
                vm.variables.update(a=array, x=D(2), y=HostNumber())
                plan = vm.prepare('R=X+Y; A.Add(7); After=1;')
                self.assertIn('_ExtensionAdd(x, y)', plan._plan.generated_source)
                if close:
                    with self.assertRaises(BoundaryViolation):
                        vm.execute_prepared(plan)
                    self.assertEqual(list(array), [D(3)])
                    self.assertTrue({'r', 'after'}.isdisjoint(vm.variables))
                else:
                    vm.execute_prepared(plan)
                    self.assertEqual(list(array), [D(3), D(7)])
                    self.assertEqual(vm.variables['r'], D(9))
                self.assertEqual(seen, [('enter', D(2)), ('return', D(2))])

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('R=0; For I=1 To 10 Do R=R+I; EndDo; R')
        self.assertIn('r = r + i', plan._plan.generated_source)
        self.assertNotIn('_ExtensionAdd', plan._plan.generated_source)
        self.assertEqual(vm.execute_prepared(plan), D(55))

    def test_generated_sync_implementation_is_not_copied_per_expression(self):
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close);vm.register_function('Touch',lambda:D(1))
        def build(n):
            source=';'.join(f'X{i}={i}' for i in range(n))+';'+''.join('Touch();' for _ in range(n))
            text=vm.prepare(source)._plan.generated_source
            return len(text)
        small,large=build(8),build(32)
        self.assertLess(large,small*5)
