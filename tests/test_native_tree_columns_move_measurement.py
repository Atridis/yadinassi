"""Synthetic models distinguish observations, never native Columns.Move answers."""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path
import re
import runpy
import unittest
from unittest.mock import patch

from yadinassi import Interpreter
from yadinassi.collections.value_trees import BSLValueTreeColumn
from scripts import native_1c_tree_columns_move_contract as wire

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'integrational_tests/measurements/tree_columns_move.bsl').read_text(encoding='utf-8')
HELPERS = SOURCE[:SOURCE.index('Сообщить("CM-C1:')]


_ACTION = ContextVar('columns_move_synthetic_action', default=None)


@contextmanager
def observed_action(callback, returns_value=False):
    token = _ACTION.set((callback, returns_value))
    try:
        yield
    finally:
        _ACTION.reset(token)


@contextmanager
def differing_position_reads():
    changed = set()

    def mark(receiver, _name, *_args):
        changed.add(id(receiver.table))

    def positional(row, index):
        return Decimal(9) if id(row.tree) in changed else row.get(index)

    with observed_action(mark):
        yield positional


def prepare(vm, source, *, sites=28, positional=None):
    action = _ACTION.get()
    if action is not None:
        # The expression is quoted BSL. Keep its dynamic evaluation and
        # replace just the action, not any of the surrounding probes.
        expected = sites
        if sites == 28:
            dynamic = 'Выполнить("Result = T.Columns.Move(1, 1);")'
            if source.count(dynamic) != 1:
                raise AssertionError("expected one dynamic Move action")
            source = source.replace(dynamic,
                'Выполнить("Result = ObserveColumnMove(T.Columns, ""Move"", 1, 1);")', 1)
            expected -= 1
        source, count = re.subn(
            r'T\.Columns\.(Move|Сдвинуть)\(',
            lambda m: f'ObserveColumnMove(T.Columns, "{m[1]}"'
                      + ('' if source[m.end()] == ')' else ', '), source)
        if count != expected:
            raise AssertionError(count)
        vm.register_function('ObserveColumnMove', action[0], returns_value=action[1])
    if positional is not None:
        source, count = re.subn(r'Cell\(R\.Get\(I\), Registry\)',
                                'Cell(ObserveColumnCell(R, I), Registry)', source)
        if count != 1:
            raise AssertionError("expected one positional snapshot read")
        vm.register_function('ObserveColumnCell', positional)
    vm.execute(source)


def emit(source=SOURCE, *, sites=28, observer_error=False):
    out = []
    if observer_error:
        marker = 'Point = "01";\n    Попытка'
        if source.count(marker) != 1:
            raise AssertionError("expected one snapshot entry")
        source = source.replace(marker, marker + '\n        ВызватьИсключение "private observer failure";', 1)
    vm = Interpreter(out.append, allow_extensions=_ACTION.get() is not None)
    try:
        prepare(vm, source, sites=sites)
    finally:
        vm.close()
    return ('\n'.join(out) + '\n').encode('ascii')


def model(mode='bounded', returns_value=False):
    def action(receiver, name, *args):
        if mode == 'missing':
            raise ValueError('Метод не найден: ' + name)
        if mode == 'noop':
            return None
        if mode == 'partial':
            receiver.items.reverse()
            raise ValueError('private action failure')
        if mode == 'replacement':
            old = receiver.items[0]
            new = BSLValueTreeColumn(receiver.table, old.name, old.value_type, old.title, old.width)
            new.default = old.default
            receiver.items[0] = new
            for row in receiver.table._all_rows:
                row.cells[new] = row.cells.pop(old)
            return None
        if len(args) != 2:
            raise ValueError('Неверное количество параметров')
        column, offset = args
        if type(column) in (int, Decimal):
            if not 0 <= column < len(receiver.items):
                raise ValueError('index')
            index = int(column)
        elif type(column) is BSLValueTreeColumn:
            index = next((i for i, c in enumerate(receiver.items) if c is column), None)
            if index is None:
                raise ValueError('foreign')
        else:
            raise ValueError('selector')
        if type(offset) not in (int, Decimal):
            raise ValueError('offset')
        destination = index + int(offset)
        if mode == 'wrap':
            destination %= len(receiver.items)
        elif not 0 <= destination < len(receiver.items):
            raise ValueError('destination')
        receiver.items.insert(destination, receiver.items.pop(index))
        return Decimal(1) if mode == 'result' else None
    # Missing callable resolution precedes procedure-vs-expression checks.
    return observed_action(action, returns_value or mode == 'missing')


def payload(source, routine, case, *, sites=28, positional=None):
    vm = Interpreter(allow_extensions=_ACTION.get() is not None or positional is not None)
    try:
        prepare(vm, source, sites=sites, positional=positional)
        return vm.execute(f'{routine}({case})').encode()
    finally:
        vm.close()


class ColumnsMoveObserverTests(unittest.TestCase):
    def probe(self, case, *, positional=None):
        return wire.validate_payload(payload(HELPERS, 'CMProbe', case, positional=positional), case)

    def test_explicit_missing_method_model_is_not_available(self):
        with model('missing'):
            raw = emit()
        decoded = wire.validate_output(raw)
        self.assertEqual(len(decoded), 28)
        self.assertTrue(all(item['status'] == 'M' for item in decoded))
        self.assertLessEqual(len(raw), wire.MAX_ENCODED_BYTES)
        with self.assertRaises(wire.AvailabilityError):
            wire.require_available(raw)

    def test_controls_aliases_and_positional_cell_association(self):
        with model():
            en, ru = self.probe(1), self.probe(2)
        self.assertEqual(en, dict(ru, case=1))
        before, after = en['snapshots']
        self.assertNotEqual(before['schema'], after['schema'])
        self.assertEqual(tuple(x[0] for x in after['schema']),
                         tuple(before['schema'][i][0] for i in (0, 2, 1)))
        for old, new in zip(before['nodes'], after['nodes']):
            self.assertEqual(old[:6], new[:6])
            self.assertEqual(new.cells, tuple(old.cells[i] for i in (0, 2, 1)))
        with model('noop'):
            noop = self.probe(1)
        self.assertNotEqual(noop['snapshots'][1], after)

    def test_competing_boundary_models_are_distinguished(self):
        with model():
            bounded = self.probe(6)
        with model('wrap'):
            wrapped = self.probe(6)
        self.assertEqual(bounded['status'], 'O')
        self.assertEqual(wrapped['status'], 'S')
        self.assertNotEqual(bounded['snapshots'][1], wrapped['snapshots'][1])

    def test_partial_failure_and_fresh_fixture_preserved(self):
        with model('partial'):
            first, second = self.probe(1), self.probe(2)
        self.assertEqual(first['status'], 'O')
        self.assertNotEqual(*first['snapshots'])
        self.assertEqual(first['snapshots'][0], second['snapshots'][0])
        self.assertNotIn('private', str(first))

    def test_new_column_identity_is_observed_without_normalization(self):
        with model('replacement'):
            record = self.probe(1)
        before, after = record['snapshots']
        self.assertNotEqual(before['schema'][0][0], after['schema'][0][0])
        self.assertEqual(before['schema'][0][1], after['schema'][0][1])
        self.assertEqual(before['nodes'], after['nodes'])

    def test_postaction_named_and_positional_disagreement_is_observed(self):
        with differing_position_reads() as positional:
            record = self.probe(1, positional=positional)
        self.assertEqual(record['status'],'S')
        before,after=record['snapshots']
        self.assertEqual(before['schema'],after['schema'])
        for old,new in zip(before['nodes'],after['nodes']):
            self.assertEqual(old.cells,old.named_cells)
            self.assertEqual(old.named_cells,new.named_cells)
            self.assertEqual(new.cells,(('N','9'),)*3)
            self.assertNotEqual(new.cells,new.named_cells)
            self.assertEqual(old[:6],new[:6])

    def test_expression_undefined_is_separate_and_other_result_rejected(self):
        with model(returns_value=True):
            record = self.probe(23)
        self.assertEqual(record['status'], 'E')
        with model('result', returns_value=True):
            with self.assertRaises(wire.ObservationError):
                self.probe(23)

    def test_all_synthetic_cases_and_error_capture_order(self):
        with model():
            raw = emit()
        wire.require_available(raw)
        for exception in ('OriginalErrorDescription', 'OriginalObserverErrorDescription',
                          'OriginalCalibrationErrorDescription', 'PrivateSnapshotDescription'):
            self.assertIn('Исключение\n        ' + ('    ' if exception == 'OriginalErrorDescription' else '') + exception + ' = ОписаниеОшибки();', SOURCE)
        self.assertNotIn('private', raw.decode())

    def test_observer_failure_is_not_an_action_outcome(self):
        with self.assertRaises(wire.ObservationError):
            wire.validate_output(emit(observer_error=True))

    def test_source_read_uses_explicit_utf8(self):
        original = Path.read_text
        def windows_read(path, *args, **kwargs):
            if not args and kwargs.get('encoding') is None:
                kwargs['encoding'] = 'cp1252'
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', windows_read):
            namespace = runpy.run_path(str(Path(__file__).resolve()))
        self.assertEqual(namespace['SOURCE'], SOURCE)


if __name__ == '__main__':
    unittest.main()
