"""Probe integrity only: native Sort/GroupBy outputs must come from the owner."""
from scripts.native_historical_replay import without_value_tree_probes, FILL_EXCLUDE_ORDER_PROBE_BLOCKS, FILL_EXCLUDE_PROBE_BLOCKS, FILL_INCLUDE_PROBE_BLOCKS, DESCRIPTOR_MAP_PROBE_BLOCKS, FIELD_REFERENCE_BLOCKS
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from yadinassi import Interpreter
from yadinassi.syntax import ast
from yadinassi.syntax.parser import parse
from yadinassi.collections.value_tables import BSLValueTable

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'integrational_tests/tests/collections.bsl'
HELPERS = ('// Начало компактных проб Sort/GroupBy.\n', '// Конец компактных проб Sort/GroupBy.\n\n')
BODY = ('// Начало наблюдений Sort/GroupBy.\n', '// Конец наблюдений Sort/GroupBy.\n')


def source():
    text = without_value_tree_probes(SOURCE.read_text(encoding='utf-8-sig'))
    # Isolate the already confirmed operations checkpoint. Full native gates
    # read collections.bsl directly and still compare every output byte.
    for start, end in (
        *FILL_EXCLUDE_ORDER_PROBE_BLOCKS, *FILL_EXCLUDE_PROBE_BLOCKS, *FILL_INCLUDE_PROBE_BLOCKS, *DESCRIPTOR_MAP_PROBE_BLOCKS, *FIELD_REFERENCE_BLOCKS,
        ('// Начало заключительных проб пустой строки кэша списка.\n', '// Конец заключительных проб пустой строки кэша списка.\n\n'),
        ('// Начало заключительных наблюдений пустой строки кэша списка.\n', '// Конец заключительных наблюдений пустой строки кэша списка.\n'),
        ('// Начало уточняющих проб кэша строки списка.\n', '// Конец уточняющих проб кэша строки списка.\n\n'),
        ('// Начало уточняющих наблюдений кэша строки списка.\n', '// Конец уточняющих наблюдений кэша строки списка.\n'),
        ('// Начало компактных проб строкового представления списка.\n', '// Конец компактных проб строкового представления списка.\n\n'),
        ('// Начало наблюдений строкового представления списка.\n', '// Конец наблюдений строкового представления списка.\n'),
        ('// Начало компактных проб копирования списка.\n', '// Конец компактных проб копирования списка.\n\n'),
        ('// Начало наблюдений копирования списка.\n', '// Конец наблюдений копирования списка.\n'),
        ('// Начало компактных проб сортировки списка.\n', '// Конец компактных проб сортировки списка.\n\n'),
        ('// Начало наблюдений сортировки списка.\n', '// Конец наблюдений сортировки списка.\n'),
        ('// Начало уточняющих проб списка значений.\n', '// Конец уточняющих проб списка значений.\n\n'),
        ('// Начало компактных проб списка значений.\n', '// Конец компактных проб списка значений.\n\n'),
        ('// Начало наблюдений списка значений.\n', '// Конец наблюдений списка значений.\n'),
        ('// Начало дополнительных компактных проб индексов.\n', '// Конец дополнительных компактных проб индексов.\n\n'),
        ('// Начало дополнительных наблюдений индексов.\n', '// Конец дополнительных наблюдений индексов.\n'),
        ('// Начало компактных проб индексов.\n', '// Конец компактных проб индексов.\n\n'),
        ('// Начало наблюдений индексов.\n', '// Конец наблюдений индексов.\n'),
    ):
        if start in text:
            before, rest = text.split(start, 1)
            _, after = rest.split(end, 1)
            text = before + after
    return text


def canonical_output_bytes(data):
    # Only checkout/launcher line endings. Compact escaped scalar CR/LF bytes
    # remain untouched; this is not a relaxed native output comparison.
    return data.replace(b'\r\n', b'\n')


def section(markers):
    return source().split(markers[0], 1)[1].split(markers[1], 1)[0]


def observations():
    return [node.expression for node in parse(section(BODY))
            if isinstance(node, ast.ExpressionStatement)
            and isinstance(node.expression, ast.Call)
            and isinstance(node.expression.callee, ast.Name)
            and node.expression.callee.name == 'НаблюдатьТаблицы']


class ValueTableOperationsCheckpointTests(unittest.TestCase):
    def test_owner_source_and_outputs_preserved_exactly(self):
        old = source()
        for start, end in (HELPERS, BODY):
            before, rest = old.split(start, 1)
            _, after = rest.split(end, 1)
            old = before + after
        data = ('\ufeff' + old).encode()
        self.assertEqual(hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(),
                         'cf922dbeabcd77f5a0ea27fec7164d246d78e9eb')
        for name, expected in (
            ('collections', '97e90791a4011bd7f6ef2922533f92f698557cbd'),
            ('values', '016f30d6f3bdb1a814e86a70e3bcf424383a0d27'),
        ):
            data = canonical_output_bytes((ROOT / f'tests/fixtures/native_windows/{name}.out').read_bytes())
            self.assertEqual(hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(), expected)

    def test_owner_output_integrity_accepts_crlf_and_preserves_escapes(self):
        self.assertEqual(canonical_output_bytes(b'row\r\n{"S","literal \\r\\n"}\r\n'),
                         b'row\n{"S","literal \\r\\n"}\n')
        original = Path.read_bytes
        def windows_bytes(path):
            data = original(path)
            if path.suffix == '.out':
                return data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
            return data
        with patch.object(Path, 'read_bytes', windows_bytes):
            self.test_owner_source_and_outputs_preserved_exactly()

    def test_fixed_unique_bounded_expressions(self):
        calls = observations()
        self.assertEqual(len(calls), 62)
        labels = []
        for call in calls:
            self.assertEqual(len(call.arguments), 2)
            self.assertTrue(all(isinstance(a, ast.Literal) and type(a.value) is str for a in call.arguments))
            label, expression = (a.value for a in call.arguments)
            self.assertRegex(label, r'^ops\.(sort|group)\.[a-z0-9-]+$')
            self.assertLess(len(expression), 200)
            self.assertNotRegex(expression, r'[\r\n]')
            parse('Result = ' + expression + ';')
            labels.append(label)
        self.assertEqual(len(labels), len(set(labels)))
        self.assertEqual(sum(label.startswith('ops.sort.') for label in labels), 24)
        self.assertIn('table.ops.checkpoint.complete: [ok]', section(BODY))

    def test_full_source_compiles_and_declarations_precede_statements(self):
        started = False
        for node in parse(source()):
            if isinstance(node, ast.Routine):
                self.assertFalse(started, node.name)
            elif not isinstance(node, ast.Var):
                started = True
        self.assertNotIn('Новый ТаблицаЗначений;', section(HELPERS))
        self.assertNotIn('Новый CompareValues', section(HELPERS))

    def test_every_probe_reaches_its_target_method_and_serializes(self):
        # Observe the actual direct methods without modifying the sealed class.
        watched = {
            BSLValueTable.sort.__code__: 'sort',
            BSLValueTable.group_by.__code__: 'group',
            BSLValueTable.delete.__code__: 'delete',
        }
        invoked = []

        def watch(frame, event, arg):
            if event == 'call' and frame.f_code in watched:
                name = watched[frame.f_code]
                if name != 'delete' or [c.name for c in frame.f_locals['self'].columns.items] == ['Key', 'Amount']:
                    invoked.append(name)

        output = []
        vm = Interpreter(output=output.append)
        vm.execute(source().split('#Область МассивыИСтруктуры', 1)[0])
        previous = sys.getprofile()
        sys.setprofile(watch)
        try:
            for call in observations():
                label, expression = (arg.value for arg in call.arguments)
                invoked.clear()
                output.clear()
                quoted = expression.replace('"', '""')
                vm.execute(f'НаблюдатьТаблицы("{label}", "{quoted}")')
                with self.subTest(label=label):
                    kind = label.split('.')[1]
                    # Missing Sort order is rejected by Python argument binding
                    # before entering the method, but still captured by the probe.
                    if label == 'ops.sort.missing-order':
                        self.assertEqual(invoked, [])
                    else:
                        self.assertEqual(invoked, ['delete' if label == 'ops.group.detached-delete' else kind])
                    self.assertEqual(len(output), 1)
                    self.assertTrue(output[0].startswith(f'table.{label}: ['))
                    self.assertIn('  Status=', output[0])
                    self.assertNotIn('[serialize-error]', output[0])
                    self.assertNotIn('[snapshot-error]', output[0])
        finally:
            sys.setprofile(previous)

    def test_operation_error_preserves_mutated_state(self):
        # Inject a mutation and the error inside the BSL observer's real try
        # block, without teaching the runtime to accept patched native methods.
        helper = source().split('#Область МассивыИСтруктуры', 1)[0]
        failure = 'Таблица.Delete(Таблица[0]); ВызватьИсключение "synthetic failure after mutation";'
        for line in ('Если Суммы = "omitted" Тогда Таблица.GroupBy(Группы);',
                     'Если Сравнение = "missing" Тогда Таблица.Sort();'):
            self.assertEqual(helper.count(line), 1)
            helper = helper.replace(line, failure + ' ' + line, 1)
        vm = Interpreter()
        vm.execute(helper)
        result = vm.execute('СверткаТаблицыПробы("base", "Key", "Amount")')
        self.assertEqual(result['Status'], 'error')
        self.assertEqual(result['After']['Count'], 3)
        result = vm.execute('СортировкаТаблицыПробы("base", "Key")')
        self.assertEqual(result['Status'], 'error')
        self.assertEqual(list(result['Order']), [2, 3, 4, 5, 6])
        self.assertEqual(result['FirstID'], '[error]')
        self.assertIs(result['SameRow'], False)

    def test_real_runtime_records_all_operations(self):
        output = []
        Interpreter(output=output.append).execute(source())
        records = [line for line in output if line.startswith('table.ops.')
                   and not line.startswith('table.ops.checkpoint.')]
        self.assertEqual(len(records), 62)
        # All operations must leave useful observations, including errors.
        # Exact native results are enforced by the complete-output gates.
        for record in records:
            self.assertIn('  Status=', record)
            self.assertTrue('  Order=' in record or '  After.Count=' in record)
        self.assertEqual(output[-2:], ['table.ops.checkpoint.complete: [ok]', 'table.checkpoint.complete: [ok]'])


if __name__ == '__main__':
    unittest.main()
