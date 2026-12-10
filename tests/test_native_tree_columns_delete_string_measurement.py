"""Actual DS6 BSL with independently chosen synthetic outcomes, not native answers."""
from pathlib import Path
import unittest
from yadinassi import Interpreter
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from scripts import native_1c_tree_columns_delete_string_contract as wire
ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/'integrational_tests/measurements/tree_columns_delete_string.bsl').read_text(encoding='utf-8')
def emit(source=SOURCE):
    output=[]
    Interpreter(output.append,native_target=LINUX_8_3_27_1508).execute(source)
    return ('\n'.join(output)+'\n').encode('ascii')


ACTIONS = (
    'T.Columns.Delete(0);',
    'T.Columns.Удалить(C);',
    'T.Columns.Delete("Key");',
    'T.Columns.Удалить("Key");',
    'Result = T.Columns.Delete("Key");',
    'Result = T.Columns.Удалить("Key");',
)


def action_source(replacements):
    """Change only the action statements, exercising the real BSL observer."""
    start = SOURCE.index('Функция DSProbe(')
    end = SOURCE.index('КонецФункции', start)
    probe = SOURCE[start:end]
    if len(replacements) != len(ACTIONS):
        raise ValueError('wrong number of action replacements')
    # Replace the most specific forms first: the same method text is also
    # present inside the expression statements.
    markers = tuple(f'__DS_ACTION_{index}__' for index in range(6))
    for action, marker in reversed(tuple(zip(ACTIONS, markers))):
        if probe.count(action) != 1:
            raise ValueError(f'expected one action site: {action}')
        probe = probe.replace(action, marker)
    for marker, replacement in zip(markers, replacements):
        probe = probe.replace(marker, replacement)
    return SOURCE[:start] + probe + SOURCE[end:]


def observed(replacements):
    return wire.require_available(emit(action_source(replacements)))


class DeleteStringMeasurementTests(unittest.TestCase):
    def test_existing_legacy_capture_is_finite_and_repeatable(self):
        raw=emit();self.assertEqual(raw,emit());self.assertEqual(len(wire.require_available(raw)),6)
    def test_exact_aliases_and_arguments(self):
        self.assertEqual(action_source(ACTIONS), SOURCE)
        baseline = wire.require_available(emit())
        for index in range(6):
            actions = list(ACTIONS)
            actions[index] = 'ВызватьИсключение "synthetic action stop";'
            with self.subTest(index=index):
                raw = emit(action_source(actions))
                records = wire.validate_output(raw)
                if index < 2:
                    with self.assertRaises(wire.AvailabilityError):
                        wire.require_available(raw)
                self.assertEqual(records[index]['status'], 'O')
                self.assertEqual(*records[index]['snapshots'])
                self.assertEqual(records[:index]+records[index+1:],
                                 baseline[:index]+baseline[index+1:])
    def test_expression_statement_and_partial_mutation_are_independent(self):
        rejected = 'ВызватьИсключение "synthetic selector rejection";'
        partial = 'T.Columns.Delete("Key"); ВызватьИсключение "Метод не найден original-private";'
        expression = tuple(action.removeprefix("Result = ") + " Result = Неопределено;"
                           for action in ACTIONS[4:])
        observations = {
            'legacy': observed(ACTIONS[:4] + expression),
            'procedure': wire.require_available(emit()),
            'reject-string': observed(ACTIONS[:2] + (rejected,)*4),
            'partial': observed(ACTIONS[:2] + (partial,)*4),
        }
        self.assertEqual([r['status'] for r in observations['legacy']],['S']*6)
        self.assertEqual([r['status'] for r in observations['procedure']],['S']*4+['O']*2)
        self.assertEqual([r['status'] for r in observations['reject-string']],['S']*2+['O']*4)
        for r in observations['partial'][2:]:
            self.assertEqual(r['status'],'M');self.assertNotEqual(*r['snapshots'])
        self.assertEqual([r['expression'] for r in observations['legacy'][4:]],['U_']*2)
    def test_noop_missing_or_bad_initial_metadata_cannot_be_green(self):
        for action in ('Result = Неопределено;', 'ВызватьИсключение "Метод не найден";'):
            with self.subTest(action=action):
                raw=emit(action_source((action,)*6))
                wire.validate_output(raw)
                with self.assertRaises(wire.AvailabilityError):
                    wire.require_available(raw)
        raw=emit();bad=raw.replace(b'WdN9',b'WdN8');self.assertNotEqual(raw,bad)
        with self.assertRaises(wire.AvailabilityError):wire.require_available(bad)
