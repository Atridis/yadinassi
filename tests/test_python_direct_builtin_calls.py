"""Direct lowering for known builtins must preserve dynamic BSL bindings."""
import cProfile
from decimal import Decimal
import unittest
from unittest.mock import patch

from yadinassi import Interpreter
from yadinassi.execution.direct.python_direct import PythonDirectUnsupported
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation


class DirectBuiltinCallsTests(unittest.TestCase):
    def vm(self, **kwargs):
        vm = Interpreter(**kwargs)
        self.addCleanup(vm.close)
        return vm

    def test_multiple_builtins_and_aliases_do_not_use_public_service_dispatch(self):
        vm = self.vm()
        vm.variables['s'] = 'Яa😀'
        plan = vm.prepare('R=0; For I=1 To 20 Do R=R+StrLen(S)+СтрДлина(S); EndDo; U=Upper(S); L=Лев(S,2);')
        profile = cProfile.Profile()
        with patch('yadinassi.execution.codegen.native_targets.current_resource_boundary',
                   side_effect=AssertionError('ordinary string must not check host presentation')):
            profile.runcall(vm.execute_prepared, plan)
            vm.execute('Numeric=StrLen(123);')
        self.assertEqual(vm.variables['numeric'], Decimal(3))
        self.assertEqual(vm.variables['r'], Decimal(160))
        self.assertEqual(vm.variables['u'], 'ЯA😀')
        self.assertEqual(vm.variables['l'], 'Яa')
        calls = {entry.code.co_name for entry in profile.getstats()
                 if not isinstance(entry.code, str)}
        self.assertNotIn('resolve_service', calls)
        self.assertNotIn('_reload_module', calls)

    def test_context_free_builtins_call_python_without_binding_runtime_names(self):
        observed = []
        vm = self.vm(output=observed.append)
        vm.variables['s'] = 'Я😀'
        plan = vm.prepare('R=StrLen(S); A=Upper(S); YearValue=Year(Date(2026,1,1)); Message(R);')
        generated = plan._plan.generated_source
        self.assertIn('_Builtin__string_length_units(s)', generated)
        self.assertIn('_Builtin_upper(s)', generated)
        self.assertIn("plain_callables(('message',))", generated)
        self.assertNotIn('resolve_service', generated)
        vm.execute_prepared(plan)
        self.assertEqual((vm.variables['r'], vm.variables['yearvalue']), (3, 2026))
        self.assertEqual(observed, ['3'])

    def test_prepared_call_uses_later_bsl_routine_and_its_byref_signature(self):
        vm = self.vm()
        vm.variables['s'] = 'abc'
        plan = vm.prepare('R=StrLen(S);')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], Decimal(3))
        vm.execute('Function Unrelated(Val S) Return S; EndFunction')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], Decimal(3))
        vm.execute('Function StrLen(S) S="changed"; Return 17; EndFunction')
        with patch('yadinassi.execution.direct.python_direct._nodes',
                   side_effect=AssertionError('prepared execution walked source')), \
             patch('yadinassi.execution.direct.python_direct._compile',
                   side_effect=AssertionError('prepared execution recompiled')):
            with self.assertRaisesRegex(PythonDirectUnsupported, 'routine binding changed; prepare again'):
                vm.execute_prepared(plan)
        self.assertEqual((vm.variables['r'],vm.variables['s']), (Decimal(3),'abc'))
        vm.execute_prepared(vm.prepare('R=StrLen(S);'))
        self.assertEqual(vm.variables['r'], Decimal(17))
        self.assertEqual(vm.variables['s'], 'changed')

    def test_local_bsl_routine_has_precedence_in_same_module(self):
        vm = self.vm()
        vm.execute('Function Upper(Val S) Return S+"!"; EndFunction R=Upper("abc");')
        self.assertEqual(vm.variables['r'], 'abc!')

    def test_python_extension_override_still_uses_extension_dispatch(self):
        vm = self.vm(allow_extensions=True)
        vm.register_function('StrLen', lambda s: 'custom:'+s)
        plan = vm.prepare('R=StrLen("abc");')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], 'custom:abc')

    def test_changed_builtin_registry_is_checked_at_actual_call_not_in_dead_branch(self):
        """Intrinsic calls never consult the host registry, live or dead."""
        vm = self.vm()
        live = vm.prepare('R=StrLen("abc");')
        dead = vm.prepare('If False Then R=StrLen("abc"); EndIf; R=5;')
        effects = []
        vm.functions['strlen'].function = lambda s: effects.append(s)
        vm.execute_prepared(dead)
        self.assertEqual(vm.variables['r'], Decimal(5))
        vm.execute_prepared(live)
        self.assertEqual(vm.variables['r'], Decimal(3))
        self.assertEqual(effects, [])

    def test_dynamic_string_coercion_remains_a_host_boundary(self):
        for call in ('StrLen(S)', 'ВРег(S)', 'TrimAll(S)'):
            for prepared, raises in ((False, False), (True, False), (True, True)):
                with self.subTest(call=call, prepared=prepared, raises=raises):
                    vm = self.vm()
                    events = []

                    class ClosesInterpreter:
                        def __str__(self):
                            events.append('presentation')
                            vm.close()
                            if raises:
                                raise ValueError('presenter failed')
                            return ' abc '

                    vm.variables['s'] = ClosesInterpreter()
                    source = f'Try R={call}; Except Caught=True; EndTry; After=True;'
                    with self.assertRaises(BoundaryViolation):
                        if prepared:
                            vm.execute_prepared(vm.prepare(source))
                        else:
                            vm.execute(source)
                    self.assertEqual(events, ['presentation'])
                    self.assertTrue({'r', 'caught', 'after'}.isdisjoint(vm.variables))

    def test_output_callback_can_rebind_a_later_call_in_plain_mode(self):
        """The host callback cannot replace a plain intrinsic call."""
        attempts = []

        def output(_message):
            vm.functions['strlen'].function = lambda s: attempts.append(s)

        vm = self.vm(output=output)
        vm.variables['s'] = 'abc'
        vm.execute('Message("rebind"); R=StrLen(S);')
        self.assertEqual(attempts, [])
        self.assertEqual(vm.variables['r'], Decimal(3))

    def test_eval_and_execute_use_the_live_bsl_routine(self):
        vm = self.vm()
        vm.execute('Function StrLen(Val S) Return 91; EndFunction')
        vm.execute('R=Eval("StrLen(""abc"")"); A=0; Execute("A=StrLen(""def"");");')
        self.assertEqual((vm.variables['r'], vm.variables['a']), (Decimal(91), Decimal(91)))

    def test_pure_prefix_before_effect_uses_live_suffix_state(self):
        observed = []

        def output(message):
            observed.append((message, vm.variables['r'], vm.variables['i']))
            vm.variables['r'] = Decimal(41)

        vm = self.vm(output=output)
        plan = vm.prepare('R=0; For I=1 To 20 Do R=R+StrLen("abc"); EndDo; Message("tail"); R+1')
        self.assertEqual(vm.execute_prepared(plan), Decimal(42))
        self.assertEqual(observed, [('tail', Decimal(60), Decimal(21))])
        self.assertEqual(vm.variables['r'], Decimal(41))

    def test_pure_prefix_does_not_capture_suffix_after_output(self):
        """Both intrinsic calls stay direct across an output callback."""
        observed = []

        def output(message):
            observed.append((message, vm.variables['r']))
            vm.functions['strlen'].function = lambda value: self.fail('unregistered extension called')

        vm = self.vm(output=output)
        plan = vm.prepare('R=StrLen("abc"); Message("tail"); S=StrLen("abcd");')
        vm.execute_prepared(plan)
        self.assertEqual(observed, [('tail', Decimal(3))])
        self.assertEqual(vm.variables['s'], Decimal(4))

    def test_prepared_pure_prefix_declines_new_routine_binding(self):
        observed = []
        vm = self.vm(output=observed.append)
        plan = vm.prepare('R=StrLen("abc"); Message(R);')
        vm.execute_prepared(plan)
        vm.execute('Function StrLen(Val X) Return 17; EndFunction')
        with patch('yadinassi.execution.direct.python_direct._compile',
                   side_effect=AssertionError('prepared execution recompiled')):
            with self.assertRaisesRegex(PythonDirectUnsupported, 'routine binding changed; prepare again'):
                vm.execute_prepared(plan)
        self.assertEqual(observed, ['3'])
        refreshed=vm.prepare('R=StrLen("abc"); Message(R);')
        vm.execute_prepared(refreshed)
        vm.execute('Function StrLen(Val X) Return 18; EndFunction')
        vm.execute_prepared(refreshed)
        self.assertEqual(observed, ['3', '17', '18'])

    def test_pure_prefix_preserves_decimal_counter_rounding(self):
        start = '99999999999999999999999999999999999999'
        end = '100000000000000000000000000000000000001'
        # Native 8.3.27.1508, run 48277704741: the one-step counter ends at
        # 10**38 and the three-step Break retains the exact upper bound.
        for prepared in (False, True):
            for boundary, body, expected, total in (
                    (start, '', Decimal(10**38), 3),
                    (end, 'If R>=9 Then Break; EndIf;', Decimal(end), 9)):
                with self.subTest(prepared=prepared, boundary=boundary):
                    vm = self.vm(output=[].append)
                    source = (f'R=0; For I={start} To {boundary} Do R=R+StrLen("abc"); '
                              f'{body} EndDo; Message("tail"); I')
                    result = vm.execute_prepared(vm.prepare(source)) if prepared else vm.execute(source)
                    self.assertIs(type(result), Decimal)
                    self.assertEqual(result, expected)
                    self.assertEqual(vm.variables['i'], expected)
                    self.assertEqual(vm.variables['r'], Decimal(total))

    def test_pure_prefix_does_not_displace_existing_table_region(self):
        vm = self.vm()
        plan = vm.prepare('R=StrLen("abc"); T=New ValueTable; T.Columns.Add("X"); '
                          'For I=1 To 30 Do Row=T.Add(); Row.X=I; EndDo; T.Count()')
        profile = cProfile.Profile()
        self.assertEqual(profile.runcall(vm.execute_prepared, plan), Decimal(30))
        self.assertEqual(vm.variables['r'], Decimal(3))
        self.assertEqual(vm.execute('T[29].X'), Decimal(30))
        calls = {entry.code.co_name for entry in profile.getstats()
                 if not isinstance(entry.code, str)}
        self.assertNotIn('resolve_member_call', calls)
    def test_literal_output_collection_does_not_synchronize_unused_registers(self):
        output = []
        vm = self.vm(output=output.append)
        prefix = ''.join(f'X{i}={i};' for i in range(64))
        plan = vm.prepare(prefix + 'For I=1 To 50 Do Message("e"); Сообщить("р"); EndDo; R=42; R')
        profile = cProfile.Profile()
        self.assertEqual(profile.runcall(vm.execute_prepared, plan), Decimal(42))
        self.assertEqual(output, ['e', 'р'] * 50)
        self.assertEqual([vm.variables[f'x{i}'] for i in range(64)], list(range(64)))
        counts = {entry.code.co_name: entry.callcount for entry in profile.getstats()
                  if not isinstance(entry.code, str)}
        # There may be no separate publication when native globals already
        # write into the caller state. Calls inside the loop must not cause it.
        self.assertLessEqual(counts.get('_publish_module', 0), 1)
        self.assertNotIn('_reload_module', counts)

    def test_prepared_literal_output_collection_declines_observing_sink(self):
        output = []
        vm = self.vm(output=output.append)
        plan = vm.prepare('X=1; For I=1 To 3 Do Message("effect"); EndDo; X')
        traced = []

        def sink(message):
            traced.append((message, vm.variables['i'], vm.variables['x']))
            vm.variables['x'] += 1

        vm.output = sink
        self.assertEqual(vm.execute_prepared(plan), Decimal(4))
        self.assertEqual(traced, [
            ('effect', Decimal(1), Decimal(1)),
            ('effect', Decimal(2), Decimal(2)),
            ('effect', Decimal(3), Decimal(3)),
        ])
        self.assertEqual(output, [])
