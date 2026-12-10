"""Probe observability only; index behavior and codecs require owner 1C output."""
from scripts.native_historical_replay import FILL_EXCLUDE_ORDER_PROBE_BLOCKS, FILL_EXCLUDE_PROBE_BLOCKS, FILL_INCLUDE_PROBE_BLOCKS, DESCRIPTOR_MAP_PROBE_BLOCKS, FIELD_REFERENCE_BLOCKS
import hashlib
from pathlib import Path
import sys
import unittest

from scripts.native_associative_order import compare_historical_collections
from scripts.native_historical_replay import historical_collections_source, without_value_tree_probes

from yadinassi import Interpreter
from yadinassi.syntax import ast
from yadinassi.syntax.parser import parse
from yadinassi.collections.value_tables import (BSLCollectionIndexes, BSLValueTable, BSLValueTableColumn,
                                   BSLValueTableColumnCollection, BSLValueTableRow)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'integrational_tests/tests/collections.bsl'
HELPERS = ('// Начало компактных проб индексов.\n', '// Конец компактных проб индексов.\n\n')
BODY = ('// Начало наблюдений индексов.\n', '// Конец наблюдений индексов.\n')


def source():
    return SOURCE.read_text(encoding='utf-8-sig')


def section(markers):
    return source().split(markers[0], 1)[1].split(markers[1], 1)[0]


EXTRA_HELPERS = ('// Начало дополнительных компактных проб индексов.\n', '// Конец дополнительных компактных проб индексов.\n\n')
EXTRA_BODY = ('// Начало дополнительных наблюдений индексов.\n', '// Конец дополнительных наблюдений индексов.\n')


def observations():
    return [node.expression for node in parse(section(BODY) + section(EXTRA_BODY))
            if isinstance(node, ast.ExpressionStatement)
            and isinstance(node.expression, ast.Call)
            and isinstance(node.expression.callee, ast.Name)
            and node.expression.callee.name == 'НаблюдатьТаблицы']


class IndexProbeTests(unittest.TestCase):
    def test_old_source_and_all_owner_goldens_are_byte_exact(self):
        old = without_value_tree_probes(source())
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
            HELPERS, BODY, EXTRA_HELPERS, EXTRA_BODY,
        ):
            before, rest = old.split(start, 1)
            _, after = rest.split(end, 1)
            old = before + after
        data = ('\ufeff' + old).encode()
        self.assertEqual(hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(),
                         'd6176c44edf9a3d7ad9f8cf7a474a12aca25c809')
        hashes = {'collections': '97e90791a4011bd7f6ef2922533f92f698557cbd',
                  'values': '016f30d6f3bdb1a814e86a70e3bcf424383a0d27',
                  'dates': '05d23c46540b301820f2ac81c8a67fc0e1273dc8',
                  'functions': '6df192ac9d10c07755948d7c14cfed9e2311c65f',
                  'numbers': 'ab5000e748f5b8652a920ddcb2fc85eab8cf7e13',
                  'strings': 'a1ecb5458c3eb10b0df52cd9ae241994a2e4f462'}
        for name, expected in hashes.items():
            data = (ROOT / f'tests/fixtures/native_windows/{name}.out').read_bytes().replace(b'\r\n', b'\n')
            self.assertEqual(hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(), expected)
        self.assertEqual((ROOT / 'integrational_tests/meta.md').read_text(encoding='utf-8'),
                         '1c-version: 8.3.27.2342\nos: Windows\ninfobase-mode: файловая база\n'
                         'infobase-locale: русский (Россия)\nsession-locale: русский (Россия)\n'
                         'compatibility-mode: НеУказан\n')

    def test_owner_addition_preserves_exact_historical_output(self):
        data = (ROOT / 'tests/fixtures/native_windows/collections.out').read_bytes().replace(b'\r\n', b'\n')
        before, tail = data.split(b'table.indexes.identity:', 1)
        self.assertTrue(tail.endswith(b'table.checkpoint.complete: [ok]\n'))
        before_extra, extra = data.split(b'table.indexes.extra.edit-order:', 1)
        first_run = before_extra + b'table.checkpoint.complete: [ok]\n'
        self.assertEqual(hashlib.sha1(b'blob ' + str(len(first_run)).encode() + b'\0' + first_run).hexdigest(),
                         'dc6c4ab155eb27c49d68ef22f7917d91ff90e876')
        historical = before + b'table.checkpoint.complete: [ok]\n'
        self.assertEqual(hashlib.sha1(b'blob ' + str(len(historical)).encode() + b'\0' + historical).hexdigest(),
                         '1230b2a63eee62f88eee0d8a93cfba15d002f376')

    def test_fixed_bounded_expressions_and_full_source_compile(self):
        calls = observations()
        self.assertEqual(len(calls), 40)
        labels = []
        for call in calls:
            self.assertEqual(len(call.arguments), 2)
            self.assertTrue(all(isinstance(arg, ast.Literal) and type(arg.value) is str for arg in call.arguments))
            label, expression = (arg.value for arg in call.arguments)
            self.assertRegex(label, r'^indexes\.[a-z.-]+$')
            self.assertLess(len(expression), 180)
            self.assertNotRegex(expression, r'[\r\n]')
            parse('Result = ' + expression + ';')
            labels.append(label)
        self.assertEqual(len(labels), len(set(labels)))
        started = False
        for node in parse(source()):
            if isinstance(node, ast.Routine):
                self.assertFalse(started, node.name)
            elif not isinstance(node, ast.Var):
                started = True
        for field in ('TypeWrite', 'TypeRead', 'ReadType', 'ReadWrite', 'ReadView', 'SavedIndex'):
            self.assertIn(field, section(HELPERS))
        self.assertNotIn('New CollectionIndex(', section(HELPERS).split('Вычислить')[0])

    def test_current_runtime_matches_full_owner_output_and_completes(self):
        output = []
        replay = historical_collections_source(
            SOURCE.read_bytes(), (ROOT / 'tests/fixtures/native_windows/collections.out').read_bytes())
        Interpreter(output=output.append).execute(replay.decode('utf-8-sig'))
        records = [line for line in output if line.startswith('table.indexes.')
                   and not line.startswith('table.indexes.checkpoint.')]
        self.assertEqual(len(records), 40)
        expected = (ROOT / 'tests/fixtures/native_windows/collections.out').read_text(encoding='utf-8-sig')
        comparison = compare_historical_collections(
            expected.encode('utf-8'), ('\n'.join(output) + '\n').encode('utf-8'), replay)
        self.assertEqual(comparison['status'], 'equivalent', comparison)
        self.assertEqual([line.split(':', 1)[0] for line in records],
                         ['table.' + call.arguments[0].value for call in observations()])
        self.assertEqual(output[-1], 'table.checkpoint.complete: [ok]')
        self.assertEqual(output.count('table.indexes.checkpoint.complete: [ok]'), 1)

    def test_targets_reached_and_concrete_snapshots_survive(self):
        watched = {
            operation.__code__: label
            for operation, label in (
                (BSLCollectionIndexes.add, 'add'), (BSLCollectionIndexes.delete, 'delete'),
                (BSLCollectionIndexes.clear, 'clear'), (BSLValueTable.group_by, 'table.groupby'),
                (BSLValueTable.sort, 'table.sort'), (BSLValueTable.copy, 'table.copy'),
                (BSLValueTable.copy_columns, 'table.copycolumns'), (BSLValueTable.clear, 'table.clear'),
                (BSLValueTable.delete, 'table.delete'), (BSLValueTable.load_column, 'table.loadcolumn'),
                (BSLValueTable.fill_values, 'table.fillvalues'), (BSLValueTable.move, 'table.move'),
                (BSLValueTable.find_rows, 'table.findrows'), (BSLValueTableColumnCollection.delete, 'columns.delete'),
                (BSLValueTableColumnCollection.move, 'columns.move'), (BSLValueTableColumnCollection.clear, 'columns.clear'),
                (BSLValueTableColumn.set_member, 'column.set'), (BSLValueTableRow.set_index, 'row.set'),
            )
        }
        calls = []

        def watch(frame, event, arg):
            if event != 'call' or frame.f_code not in watched:
                return
            label = watched[frame.f_code]
            local = frame.f_locals
            if label == 'row.set':
                if str(local['index']).casefold() == 'key':
                    calls.append(('row.key', local['value']))
            elif label == 'column.set':
                calls.append(('column.' + local['name'].casefold(), None))
            else:
                calls.append((label, None))

        helpers = source().split('#Область МассивыИСтруктуры', 1)[0]
        output = []
        vm = Interpreter(output=output.append)
        vm.execute(helpers)

        def observe(vm, label, expression):
            output.clear()
            calls.clear()
            quoted = expression.replace('"', '""')
            vm.execute(f'НаблюдатьТаблицы("{label}", "{quoted}")')
            self.assertEqual(len(output), 1)
            self.assertTrue(output[0].startswith(f'table.{label}: ['))
            self.assertNotEqual(output[0], f'table.{label}: [error]')
            self.assertNotIn('[serialize-error]', output[0])
            return output[0]

        targets = {
            'indexes.group': ('table.groupby',), 'indexes.sort': ('table.sort',),
            'indexes.copy': ('table.copy', 'table.copycolumns'),
            'indexes.table-clear': ('table.clear',), 'indexes.search-add-delete': ('table.delete',),
            'indexes.search-bulk': ('table.loadcolumn', 'table.fillvalues'),
            'indexes.rename': ('column.name',), 'indexes.column-delete': ('columns.delete',),
            'indexes.column-move': ('columns.move',), 'indexes.columns-clear': ('columns.clear',),
            'indexes.extra.edit-order': ('table.fillvalues', 'table.loadcolumn'),
            'indexes.extra.reorder': ('table.sort', 'table.move'),
            'indexes.extra.selection': ('delete', 'table.findrows'),
            'indexes.extra.copy': ('table.copy', 'table.copycolumns', 'column.name'),
            'indexes.extra.stale-links': ('delete', 'clear', 'columns.delete', 'column.name'),
        }
        previous = sys.getprofile()
        sys.setprofile(watch)
        try:
            for call in observations():
                label, expression = (arg.value for arg in call.arguments)
                if '.constructor.' in label:
                    continue
                with self.subTest(label=label):
                    record = observe(vm, label, expression)
                    names = [name for name, _ in calls]
                    if label != 'indexes.codec.empty':
                        self.assertIn('add', names)
                    if '.codec.' in label:
                        self.assertIn('  Write=', record)
                        self.assertIn('  ReadType=', record)
                    if label == 'indexes.readonly':
                        self.assertIn('  Status={"S","error"}', record)
                        self.assertIn('  Indexes.Count={"N",1}', record)
                    if '.delete' in label:
                        self.assertIn('delete', names)
                    if label == 'indexes.delete-invalid':
                        self.assertEqual(names.count('delete'), 5)
                        self.assertEqual(record.count('{"S","Status"}='), 6)
                    if label == 'indexes.add.invalid-list':
                        self.assertEqual(names.count('add'), 5)
                        self.assertEqual(record.count('{"S","Status"}='), 5)
                    if label.endswith('.clear'):
                        self.assertIn('clear', names)
                    for target in targets.get(label, ()):
                        self.assertIn(target, names)
                    if label == 'indexes.search-edit':
                        self.assertIn(('row.key', 'b'), calls)
                        self.assertGreaterEqual(calls.count(('row.key', 'a')), 3)
                    if '.search-' in label:
                        self.assertIn('table.findrows', names)
        finally:
            sys.setprofile(previous)

        def model(helper, old, new):
            self.assertEqual(helper.count(old), 1)
            return helper.replace(old, new, 1)

        # Synthetic failures are confined to the concrete action in the test
        # source. Real Add and Sort still mutate real indexed tables.
        add = 'Индекс = Индексы.Add(Список);'
        sort = 'Таблица.Sort("Amount Desc"); Статусы.Add("Sort:ok");'
        changed = model(helpers, add, add + ' ВызватьИсключение "synthetic after add";')
        changed = model(changed, sort, 'Таблица.Sort("Amount Desc"); ВызватьИсключение "synthetic after sort";')
        synthetic = Interpreter(output=output.append)
        synthetic.execute(changed)
        record = observe(synthetic, 'indexes.instrumented', 'ИндексыТаблицыПробы("add", "Key")')
        self.assertIn('  Status={"S","error"}', record)
        self.assertIn('  Indexes.Count={"N",1}', record)
        record = observe(synthetic, 'indexes.instrumented', 'ДопПорядокИндексов("reorder")')
        self.assertIn('Sort:error', record)
        self.assertIn('  Initial.Order=[{"N",1}; {"N",2}; {"N",3}]', record)
        self.assertIn('  Sorted.Order=[{"N",3}; {"N",2}; {"N",1}]', record)
        self.assertIn('  Moved.Order=[{"N",2}; {"N",1}; {"N",3}]', record)

        codec = 'КодекИндексовПробы("collection")'
        baseline = observe(vm, 'indexes.instrumented', codec)
        start = helpers.index('Функция КодекИндексовПробы(')
        end = helpers.index('КонецФункции', start)
        probe = model(helpers[start:end], 'Если Вид = "index" Тогда Итог.View',
                      'ВызватьИсключение "synthetic view failure"; Если Вид = "index" Тогда Итог.View')
        probe = model(probe, 'Попытка Итог.TypeWrite =', 'Попытка ВызватьИсключение "synthetic type codec failure"; Итог.TypeWrite =')
        synthetic = Interpreter(output=output.append)
        synthetic.execute(helpers[:start] + probe + helpers[end:])
        record = observe(synthetic, 'indexes.instrumented', codec)
        self.assertIn('  View={"S","[error]"}', record)
        self.assertIn('  TypeWrite={"S","[error]"}', record)
        for field in ('  Write=', '  ReadType=', '  ReadWrite='):
            self.assertEqual([line for line in record.splitlines() if line.startswith(field)],
                             [line for line in baseline.splitlines() if line.startswith(field)])
            self.assertTrue(any(line.startswith(field) for line in record.splitlines()))


if __name__ == '__main__':
    unittest.main()
