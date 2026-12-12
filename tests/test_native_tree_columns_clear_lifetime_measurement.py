"""Execute CL BSL against distinguishable models, not inferred native answers."""
from pathlib import Path
import unittest
from yadinassi import Interpreter
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from scripts import native_1c_tree_columns_clear_lifetime_contract as wire

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'integrational_tests/measurements/tree_columns_clear_lifetime.bsl').read_text(encoding='utf-8')
HELPERS = SOURCE[:SOURCE.index('Сообщить("CL-C1:')]


def emit(source=SOURCE, *, target=None):
    output = []
    kwargs = {} if target is None else {"native_target": target}
    Interpreter(output.append, **kwargs).execute(source)
    return ('\n'.join(output) + '\n').encode('ascii')


def emit_linux(source=SOURCE):
    return emit(source, target=LINUX_8_3_27_1508)


CLEAR = 'Если Case = 2 Тогда T.Columns.Очистить(); Иначе T.Columns.Clear(); КонецЕсли;'
ADD = '      Returned = Rows.Add();'
INSERT = 'Rows = Held[2]; Returned = Rows.Insert(0);'


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'expected one lifetime observation site: {old}')
    return source.replace(old, new, 1)


class LifetimeMeasurementTests(unittest.TestCase):
    def test_current_guard_and_missing_are_unavailable(self):
        raw = emit(); records = wire.validate_output(raw)
        self.assertEqual([r['checkpoints'][1]['status'] for r in records], ['O'] * 6)
        with self.assertRaises(wire.AvailabilityError): wire.require_available(raw)
        raw = emit_linux(replace_once(SOURCE, CLEAR, 'ВызватьИсключение "Метод не найден";'))
        self.assertEqual([r['checkpoints'][1]['status'] for r in wire.validate_output(raw)], ['M'] * 6)

    def test_forwarding_and_detached_are_distinct_observations(self):
        forward = wire.require_available(emit_linux())
        # Route only the controlled Add to an unrelated tree to model a
        # returned row that did not join the original tree.
        detached_source = replace_once(
            SOURCE, ADD, '      Detached = Новый ДеревоЗначений; Returned = Detached.Rows.Add();')
        detached = wire.require_available(emit_linux(detached_source))
        self.assertEqual([len(c['snapshot']['nodes']) for c in detached[2]['checkpoints']],
                         [4, 0, 0, 0, 0])
        self.assertNotEqual(forward, detached)
        case = forward[2]['checkpoints']
        self.assertEqual([len(c['snapshot']['nodes']) for c in case], [4, 0, 1, 2, 3])
        for checkpoint in case[2:]:
            self.assertEqual(checkpoint['queries'][14], ('I', None))
            self.assertEqual(checkpoint['queries'][15], ('N', 0))
            self.assertIsNotNone(checkpoint['queries'][7][1])
        self.assertEqual(len(forward[4]['checkpoints'][-1]['snapshot']['nodes']), 0)
        self.assertEqual(len(forward[5]['checkpoints'][-1]['snapshot']['nodes']), 1)
        last = forward[3]['checkpoints'][-1]
        self.assertEqual(last['queries'][12][1], last['snapshot']['nodes'][0].row)

    def test_invalidated_wrappers_and_noop_are_not_normalized(self):
        invalidated = wire.require_available(emit_linux(replace_once(
            SOURCE, ADD, '      ВызватьИсключение "synthetic invalidated rows";')))
        self.assertEqual(invalidated[2]['checkpoints'][2]['status'], 'O')
        raw = emit_linux(replace_once(SOURCE, CLEAR, 'Returned = Неопределено;'))
        # A no-op can exceed the bounded active-row domain during later Add;
        # it must never pass availability, whether it is decoded or rejected.
        with self.assertRaises((wire.AvailabilityError, wire.ObservationError)): wire.require_available(raw)

    def test_repeated_invocation_same_capture(self):
        self.assertEqual(emit_linux(), emit_linux())

    def test_action_error_is_captured_before_query_helpers(self):
        failure = 'ВызватьИсключение "Метод не найден private-action";'
        source = replace_once(SOURCE, ADD, '      ' + failure)
        source = replace_once(source, INSERT, failure)
        records = wire.validate_output(emit_linux(source))
        self.assertEqual(records[2]['checkpoints'][2]['status'], 'M')
        self.assertEqual(records[3]['checkpoints'][3]['status'], 'M')

    def test_unsupported_returned_value_is_observer_failure(self):
        raw = emit_linux(replace_once(SOURCE, ADD, '      Returned = 7;'))
        self.assertIn(b'CL-3: [XO]', raw)
        with self.assertRaises(wire.ObservationError): wire.validate_output(raw)


if __name__ == '__main__': unittest.main()
