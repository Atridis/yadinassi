"""Direct immutable namespaces, without legacy name or routine dispatch."""
from pathlib import Path
import unittest

from yadinassi import Interpreter
from yadinassi.types.errors import BSLRuntimeError
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.direct.python_direct_names import NAMES
from yadinassi.collections.search_directions import BSLSearchDirections, SEARCH_DIRECTIONS


class DirectSystemNamesTests(unittest.TestCase):
    def test_all_aliases_preserve_canonical_identity(self):
        vm = Interpreter()
        for alias, value in NAMES.items():
            with self.subTest(alias=alias):
                self.assertIs(vm.execute(alias.swapcase()), value)

    def test_routines_and_prepared_execution_without_legacy_dispatch(self):
        vm = Interpreter()
        plan = vm.prepare('Function Read() Return Chars.LF; EndFunction R=Read(); S=StrFind("aba", "a", SearchDirection.FromEnd); N=Round(1.5,0,RoundMode.Round15as10);')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], '\n')
        self.assertEqual(vm.variables['s'], 3)
        self.assertEqual(vm.variables['n'], 1)

    def test_direct_static_field_subscriptions(self):
        expressions = (
            ('JSONLineBreak', 'None'),
            ('ПереносСтрокJSON', 'Нет'),
            ('SearchDirection', 'FromEnd'),
            ('RoundMode', 'Round15as10'),
            ('PositionInStream', 'Begin'),
            ('TextEncoding', 'UTF8'),
        )
        vm = Interpreter()
        self.addCleanup(vm.close)
        for namespace, member in expressions:
            with self.subTest(namespace=namespace):
                plan = vm.prepare(f'{namespace}.{member}')
                self.assertNotIn('_PropertyReceiver', plan._plan.generated_source)
                self.assertIs(vm.execute_prepared(plan), NAMES[namespace.casefold()][member])
        with self.assertRaises(BSLRuntimeError):
            vm.execute('JSONLineBreak.__class__')

    def test_static_subscription_does_not_rebind_shadows_or_writes(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('Var JSONLineBreak; JSONLineBreak = New Structure("None", 7); JSONLineBreak.None')
        self.assertEqual(vm.execute_prepared(plan), 7)
        self.assertIn("return jsonlinebreak['None']", plan._plan.generated_source)
        self.assertNotIn('_PropertyReceiver', plan._plan.generated_source)
        vm.output = lambda value: self.fail('read-only write evaluated its RHS')
        with self.assertRaises(BSLRuntimeError):
            vm.execute('Function Side() Message("effect"); Return 1; EndFunction '
                       'ПереносСтрокJSON.Нет = Side();')
        for source, error in (('XMLSpace.Preserve', BoundaryViolation),
                              ('XMLValidationType.None', BoundaryViolation),
                              ('XMLStringProcessing.None', BSLRuntimeError)):
            with self.subTest(source=source), self.assertRaises(error):
                vm.execute(source)
        extension = Interpreter(allow_extensions=True)
        self.addCleanup(extension.close)
        self.assertIn('_PropertyReceiver', extension.prepare('JSONLineBreak.None')._plan.generated_source)

    def test_known_iterators_and_public_index(self):
        vm = Interpreter()
        vm.execute('N=0; For Each V In SearchDirection Do N=N+1; EndDo; T=Chars["Таб"];')
        self.assertEqual(vm.variables['n'], 2)
        self.assertEqual(vm.variables['t'], '\t')

    def test_readonly_and_no_reflection(self):
        for source in ('Chars.LF="bad";', 'Chars["LF"]="bad";', 'Chars.__class__', 'SearchDirection.Get()', 'For Each V In Chars Do EndDo;'):
            with self.subTest(source=source), self.assertRaises((BSLRuntimeError, BoundaryViolation)):
                Interpreter().execute(source)
        self.assertEqual(Interpreter().execute('Chars.LF'), '\n')

    def test_namespace_rebinding_is_explicitly_unsupported(self):
        # The system object is immutable; assigning a variable with the same
        # name shadows that spelling, not the independent bilingual alias.
        for source, local in (('Chars=1; R=Chars;', True),
                              ('Var Chars; Chars=1; R=Chars;', True),
                              ('Function Read() Chars=1; Return Chars; EndFunction R=Read();', False),
                              ('Function Chars() Return 1; EndFunction R=Chars();', False)):
            with self.subTest(source=source):
                vm = Interpreter()
                self.addCleanup(vm.close)
                vm.execute(source)
                self.assertEqual(vm.variables['r'], 1)
                self.assertEqual('chars' in vm.variables, local)
                self.assertEqual(vm.execute('Символы.ПС'), '\n')

    def test_parameter_can_shadow_namespace(self):
        vm = Interpreter()
        vm.execute('Function Read(Val Chars) Return Chars; EndFunction R=Read("local");')
        self.assertEqual(vm.variables['r'], 'local')
        other = Interpreter()
        other.execute('Function Read() Var Chars; Chars=2; Return Chars; EndFunction R=Read();')
        self.assertEqual(other.variables['r'], 2)

    def test_namespace_lookalike_is_not_admitted(self):
        vm = Interpreter()
        vm.variables['candidate'] = BSLSearchDirections()
        with self.assertRaises(BoundaryViolation):
            vm.execute('candidate.FromBegin')
        vm.variables['candidate'] = SEARCH_DIRECTIONS
        self.assertIs(vm.execute('candidate.FromBegin'), SEARCH_DIRECTIONS.get_member('FromBegin'))

    def test_unchanged_regex_replay_completes_all_forty_cases(self):
        output = []
        vm = Interpreter(output.append)
        source = Path('integrational_tests/measurements/regex_family.bsl').read_text(encoding='utf-8')
        vm.execute(source)
        self.assertEqual(len(output), 42)  # Two controls, then RF-01..RF-40.
        for index,record in enumerate(output[2:],1):
            self.assertTrue(record.startswith(f'RF-{index:02}: [ok|'),record)
