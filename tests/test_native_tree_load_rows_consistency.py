"""Current-source observation invariants; synthetic actions are not native semantics."""
from pathlib import Path
import unittest
from unittest import mock

from yadinassi import Interpreter
from yadinassi.types.errors import BSLRuntimeError
ROOT = Path(__file__).resolve().parents[1]
START = '// Begin bounded ValueTree LoadColumn helpers (measurement only; no native answers).\n'
END = '// End bounded ValueTree LoadColumn helpers.\n\n'
SETUP = 'S=TreeLoadFresh({}); Source=TreeLoadPair(6,7); Original=Source; Refs=New Array;'
SNAPSHOT = 'TreeLoadSnapshot(S,Source,Original,Refs)'


def helper():
    text = (ROOT / 'integrational_tests/tests/collections.bsl').read_text(encoding='utf-8-sig')
    return START + text.split(START, 1)[1].split(END, 1)[0] + END


class RowsConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.vm = self.open_helper(helper())

    def open_helper(self, source):
        vm = Interpreter(lambda _: None)
        self.addCleanup(vm.close)
        vm.execute(source)
        return vm

    def setup(self, case=1):
        return self.vm.execute(SETUP.format(case) + SNAPSHOT)

    def snapshot(self):
        return self.vm.execute(SNAPSHOT)

    def assert_observer_rejects(self, code, reason):
        with self.assertRaisesRegex(BSLRuntimeError, reason):
            self.vm.execute(code)

    def test_calibration_and_all_fresh_probes_use_live_rows(self):
        self.assertEqual(self.vm.execute('TreeLoadCalibrate()'), '-')
        for case in range(1, 46):
            with self.subTest(case=case):
                result = self.vm.execute(f'TreeLoadProbe({case})')
                self.assertNotIn('?', result)
                self.assertNotIn('!', result)

    def test_snapshot_accepts_equal_content_copies_without_claiming_identity(self):
        for case in (1, 5, 6, 19, 41):
            with self.subTest(case=case):
                before = self.setup(case)
                self.vm.execute('''
                    Saved=New Array;
                    For Each Rows In S.RowCollections Do Saved.Add(Rows); EndDo;
                    S.RowCollections=Saved;
                ''')
                self.assertEqual(self.snapshot(), before)

    def test_empty_foreign_tree_root_views_are_observationally_indistinguishable(self):
        for case in (5, 6, 19):
            with self.subTest(case=case):
                before = self.setup(case)
                distinct = self.vm.execute(
                    'Other=New ValueTree; Other<>S.Tree And Other<>S.Foreign'
                )
                self.assertIs(distinct, True)
                self.vm.execute('S.RowCollections[0]=Other.Rows; S.ForeignRowCollection=Other.Rows;')
                self.assertEqual(self.snapshot(), before)

    def test_each_of_eight_retained_views_checked_independently(self):
        root, foreign = 'S.Tree.Rows', 'S.Foreign.Rows'
        # At every observation, test count and parent independently with a
        # genuine collection. The parent swaps preserve the expected count.
        wrong_parents = ('S.Nodes[0].Rows', root, 'S.Nodes[3].Rows', foreign,
                         'S.Nodes[1].Rows', foreign, foreign, 'S.Nodes[2].Rows')
        for index, wrong_parent in enumerate(wrong_parents):
            target = 'S.ForeignRowCollection' if index == 7 else f'S.RowCollections[{index}]'
            wrong_count = foreign if index in (0, 1) else root
            for wrong, reason in ((wrong_count, 'tree-load-count'),
                                  (wrong_parent, 'tree-load-collection-parent')):
                with self.subTest(index=index, reason=reason):
                    self.setup()
                    self.assert_observer_rejects(
                        f'{target}={wrong}; TreeLoadSnapshot(S,Source,Original,Refs)', reason
                    )

    def test_each_of_eight_fresh_views_checked_independently(self):
        # Inject a different *real* Rows at one observation site in a test-only
        # copy. Do not replace runtime methods or forge a tree collection.
        original = helper()
        signature = 'Функция TreeLoadSnapshot(Знач S, Знач Source, Знач Original, Знач Refs)'
        for index in range(8):
            with self.subTest(index=index):
                good, wrong = 'S.Tree.Rows', 'S.Foreign.Rows'
                if index == 0:
                    old = 'TreeLoadCount(S.Nodes, 6); TreeLoadRows(S.Tree.Rows,'
                    new = 'TreeLoadCount(S.Nodes, 6); TreeLoadRows(Observed,'
                elif index == 7:
                    old = 'Empty = Новый Массив; TreeLoadRows(S.Foreign.Rows,'
                    new = 'Empty = Новый Массив; TreeLoadRows(Observed,'
                    good, wrong = wrong, good
                else:
                    old = 'TreeLoadRows(R.Rows, Children, R);'
                    new = (f'Если P = {index - 1} Тогда TreeLoadRows(Observed, Children, R); '
                           'Иначе TreeLoadRows(R.Rows, Children, R); КонецЕсли;')
                    good = f'S.Nodes[{index - 1}].Rows'
                self.assertEqual(original.count(old), 1)
                self.assertEqual(original.count(signature), 1)
                vm = self.open_helper(original.replace(old, new).replace(
                    signature, signature[:-1] + ', Знач Observed = Неопределено)'
                ))
                vm.execute(SETUP.format(1))
                check = 'TreeLoadSnapshot(S,Source,Original,Refs,{})'
                self.assertEqual(len(vm.execute(check.format(good))), 59)
                reason = 'tree-load-collection-parent' if index in (3, 5, 6) else 'tree-load-count'
                with self.assertRaisesRegex(BSLRuntimeError, reason):
                    vm.execute(check.format(wrong))

    def test_reorder_and_equal_cell_replacement_rows_rejected(self):
        self.setup()
        self.assert_observer_rejects(
            'S.Tree.Rows.Move(0,1); TreeLoadSnapshot(S,Source,Original,Refs)', 'tree-load-row-order'
        )
        self.setup()
        self.assert_observer_rejects('''
            Other=TreeLoadFresh(1); S.RowCollections[0]=Other.Tree.Rows; TreeLoadSnapshot(S,Source,Original,Refs)
        ''', 'tree-load-row-order')

    def test_cell_changes_are_observed_and_unknown_values_rejected(self):
        before = self.setup()
        self.vm.execute('S.Nodes[0].Id=7;')
        self.assertNotEqual(self.snapshot(), before)
        self.assert_observer_rejects('S.Nodes[0].Id=8; TreeLoadSnapshot(S,Source,Original,Refs)',
                                     'tree-load-')

    def test_row_owner_parent_and_columns_guards_unchanged(self):
        original = helper()
        old = 'Если R.Owner() <> S.Tree Или R.Parent <> Parent Тогда'
        for actual, alternative in (('S.Tree', 'S.Foreign'), ('Parent', 'Неопределено')):
            # Substitute only the expectation at the guard for the first
            # non-root child, leaving the row-order checks intact.
            with self.subTest(alternative=alternative):
                condition = old.replace(' <> ' + actual + ' ', ' <> Expected ', 1)
                self.assertEqual(original.count(old), 1)
                self.assertNotEqual(condition, old)
                vm = self.open_helper(original.replace(
                    old, f'Expected = {actual}; Если P = 2 Тогда Expected = {alternative}; КонецЕсли; '
                    + condition
                ))
                vm.execute(SETUP.format(1))
                with self.assertRaisesRegex(BSLRuntimeError, 'tree-load-row-links'):
                    vm.execute('TreeLoadSnapshot(S,Source,Original,Refs)')
        for mutation, reason in (
            ('S.Columns[0]=S.Columns[1];', 'tree-load-schema'),
            ('S.ColumnCollection=S.Foreign.Columns;', 'tree-load-retained-collection'),
        ):
            with self.subTest(mutation=mutation):
                self.setup()
                self.assert_observer_rejects(mutation + 'TreeLoadSnapshot(S,Source,Original,Refs)', reason)

    def test_snapshot_does_not_mutate_fixture_views_or_cells(self):
        self.setup()
        s = self.vm.variables['s']
        views = list(s['RowCollections']) + [s['ForeignRowCollection']]
        nodes = list(s['Nodes'])
        def fingerprint():
            return (tuple((id(v), id(v.parent), tuple(map(id, v.items))) for v in views),
                    tuple((id(n), id(n.parent), id(n.tree),
                           tuple((id(c), str(v)) for c, v in n.cells.items())) for n in nodes))
        before = fingerprint()
        self.snapshot()
        self.snapshot()
        self.assertEqual(fingerprint(), before)

    def test_wrong_type_view_rejected_without_rejecting_real_empty_root(self):
        self.setup(5)
        before = self.snapshot()
        self.assert_observer_rejects(
            'S.RowCollections[0]=New Array; TreeLoadSnapshot(S,Source,Original,Refs)',
            'tree-load-rows-type'
        )
        self.vm.execute('S.RowCollections[0]=S.Tree.Rows;')
        self.assertEqual(self.snapshot(), before)

    def test_old_identity_only_failures_not_deleted_wholesale(self):
        text = helper()
        for exact in (
            'Если T.Columns <> Cols Тогда ВызватьИсключение "tree-load-columns-alias"; КонецЕсли;',
            'Если Cols = Other.Columns Тогда ВызватьИсключение "tree-load-columns-distinct"; КонецЕсли;',
            'Если R <> T.Rows.Get(0) Тогда ВызватьИсключение "tree-load-row-alias"; КонецЕсли;',
            'Если R = OtherRow Тогда ВызватьИсключение "tree-load-row-distinct"; КонецЕсли;',
            'Если R.Owner() <> S.Tree Или R.Parent <> Parent Тогда ВызватьИсключение "tree-load-row-links"; КонецЕсли;'):
            self.assertIn(exact, text)


# Reuse synthetic-action assertions against CURRENT fragments, not their
# historical source() peel. Do not inherit historical identity-only assertions.
import importlib.util
_spec = importlib.util.spec_from_file_location(
    '_historical_load_assertions', ROOT / 'tests/test_native_tree_load_measurement.py')
_historical = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_historical)


def current_fragments():
    text = (ROOT / 'integrational_tests/tests/collections.bsl').read_text(encoding='utf-8-sig')
    start = _historical.CALL_START
    end = _historical.CALL_END
    return helper(), start + text.split(start, 1)[1].split(end, 1)[0] + end


class CurrentActionObserverTests(unittest.TestCase):
    def setUp(self):
        self.fragments_patch = mock.patch.object(_historical, 'fragments', current_fragments)
        self.fragments_patch.start()
        self.addCleanup(self.fragments_patch.stop)
        _historical.LoadObserverTests.setUp(self)

    probe = _historical.LoadObserverTests.probe
    witness = _historical.LoadObserverTests.witness

    def test_current_all45_route_and_strict_decoder(self):
        from scripts import native_1c_tree_load_contract as contract
        calls = current_fragments()[1]
        self.assertNotIn('Diagnostic', calls)
        self.assertEqual(calls.count('TreeLoadProbe('), 45)
        self.vm.execute(calls)
        records = [None] * 976
        for case, message in enumerate(self.output, 1):
            label = f'TL{case:02d}'
            framed = (message + '\n').encode('ascii')
            records.append((label, framed, framed[len(label) + 3:-2]))
        self.assertEqual(contract.validate_records(records),
                         {'records': 45, 'message_units': 3525})


# Exact named coverage: all call signatures; statement vs expression; partial
# action failures; both alias mutation directions; source membership mutation;
# mutation failure vs skipped mutation. No native behavior is assumed.
for _name in (
    'test_all45_argument_routes_and_no_implicit_expression_calls',
    'test_statement_procedure_succeeds_but_expression_rejects_before_call',
    'test_action_exception_preserves_partial_tree_and_source_mutations',
    'test_two_way_aliases_and_independent_equal_structures_are_distinguished',
    'test_source_membership_changes_do_not_replace_snapshot_with_a_summary',
    'test_mutation_error_and_skipped_mutation_remain_distinct',
):
    setattr(CurrentActionObserverTests, _name, getattr(_historical.LoadObserverTests, _name))

if __name__ == "__main__":
    unittest.main()
