import unittest
from unittest.mock import patch
from yadinassi.types import values

class ResourceIntegrationTests(unittest.TestCase):

    def test_huge_bad_index_diagnostic_does_not_expand_integer(self):
        from decimal import Decimal
        from yadinassi.types import array_index as module
        from yadinassi import BSLError, Interpreter
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.variables['huge'] = Decimal('1e1000000')
        with patch.object(module, 'int', side_effect=AssertionError('integer expansion'), create=True):
            with self.assertRaisesRegex(BSLError, 'Индекс массива вне границ'):
                vm.execute('A=New Array(1); R=A[Huge];')

    def test_unrepresentable_allocation_does_not_expand_decimal(self):
        from decimal import Decimal
        from yadinassi import BSLError, Interpreter
        from yadinassi.execution.codegen import direct_resources
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Saved=New Array; Saved.Add(7);')
        vm.variables['huge'] = Decimal('1e1000000')
        with patch.object(direct_resources, 'int', side_effect=AssertionError('integer expansion'),
                          create=True):
            for code in ('Saved=New Array(Huge);', 'Saved.Insert(Huge,9);'):
                with self.subTest(code=code), self.assertRaisesRegex(BSLError, 'вне диапазона Python'):
                    vm.execute(code)
        self.assertEqual(list(vm.variables['saved']), [7])

    def test_dynamic_text_keeps_array_budgets_at_the_boundary(self):
        from yadinassi import BSLError, Interpreter
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Saved=New Array; Saved.Add(7);')
        with patch.object(values, '_MAX_ARRAY_CONSTRUCTION', 4), \
                patch.object(values, '_MAX_INSERT_GROWTH', 4):
            for code, reason in (
                ('Saved=Eval("New Array(5)");', 'предел ресурсов'),
                ('Execute("Saved.Insert(5,9);");', 'предел роста'),
            ):
                with self.subTest(code=code), self.assertRaisesRegex(BSLError, reason):
                    vm.execute(code)
                self.assertEqual(list(vm.variables['saved']), [7])
            vm.execute('Saved=New Array(5); Saved.Insert(9,9);')
        self.assertEqual(list(vm.variables['saved']), [None]*9+[9])

    def test_trusted_local_constructor_does_not_adopt_artificial_cap(self):
        from yadinassi import Interpreter
        vm = Interpreter();self.addCleanup(vm.close)
        constructors = (
            ('New Array(5)', [None]*5),
            ('New Array(2, 3)', [[None]*3]*2),
            ('New("Array", Sizes)', [None]*5),
            ('New(Type("Массив"), Sizes)', [None]*5),
        )
        vm.execute('Sizes=New Array; Sizes.Add(5);')
        for constructor, expected in constructors:
            with self.subTest(constructor=constructor):
                with patch.object(values, '_MAX_ARRAY_CONSTRUCTION', 4):
                    vm.execute_prepared(vm.prepare(f'A={constructor};'))
                data = list(vm.variables['a'])
                if constructor == 'New Array(2, 3)':
                    self.assertIsNot(data[0], data[1])
                    data = [list(row) for row in data]
                self.assertEqual(data, expected)

    def test_trusted_local_insert_does_not_adopt_artificial_growth_cap(self):
        from yadinassi import Interpreter
        vm = Interpreter();self.addCleanup(vm.close)
        with patch.object(values, '_MAX_INSERT_GROWTH', 4):
            vm.execute('b=New Array; b.Insert(5,9);')
        self.assertEqual(list(vm.variables['b']), [None]*5+[9])
        with patch.object(values, '_MAX_INSERT_GROWTH', 1):
            vm.execute_prepared(vm.prepare('B.Вставить(8, 10);'))
        self.assertEqual(list(vm.variables['b']), [None]*5+[9,None,None,10])
