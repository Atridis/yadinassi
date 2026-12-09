import sys
import unittest
from decimal import Decimal

from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation


class PublicationBoundaryTests(unittest.TestCase):
    def test_close_after_generated_body_keeps_completed_writes(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        source = '<test close at generated return>'
        plan = vm.prepare(
            'M=New Map;For I=0 To 50 Do M.Insert(I,I);EndDo;R=1;',
            source=source,
        )
        observed = []

        def trace(frame, event, arg):
            if (event == 'return' and frame.f_code.co_filename == source
                    and frame.f_code.co_name == 'naked_module'):
                observed.append((vm.variables['i'], vm.variables['r']))
                vm.close()
            return trace

        old = sys.gettrace()
        try:
            sys.settrace(trace)
            with self.assertRaises(BoundaryViolation):
                vm.execute_prepared(plan)
        finally:
            sys.settrace(old)

        self.assertEqual(observed, [(51, 1)])
        self.assertEqual(vm.variables['i'], Decimal(51))
        self.assertEqual(vm.variables['r'], Decimal(1))
        self.assertEqual(dict(vm.variables['m']), {i: i for i in range(51)})

    def test_close_from_finalizer_stops_next_host_call_not_direct_store(self):
        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        observed = []
        vm.register_function('HostCall', lambda: observed.append('host call'))

        class Old:
            def __del__(self):
                observed.append(('close', vm.variables['a'], vm.variables['b']))
                vm.close()

        vm.variables['a'] = Old()
        vm.variables['b'] = Decimal(9)
        plan = vm.prepare('A=1;B=2;HostCall();')
        self.assertIn('    a = 1\n    b = 2\n', plan._plan.generated_source)

        with self.assertRaises(BoundaryViolation):
            vm.execute_prepared(plan)

        self.assertEqual(observed, [('close', 1, Decimal(9))])
        self.assertEqual(vm.variables['a'], Decimal(1))
        self.assertEqual(vm.variables['b'], Decimal(2))
