"""Resource contract parity without unsafe allocations or backend wrappers."""
import unittest
from decimal import Decimal as D
from unittest.mock import patch
from yadinassi import Interpreter
from yadinassi.types import values
from yadinassi.types.values import BSLArray
from yadinassi.execution.codegen import direct_resources as resources
from yadinassi.execution.direct.python_direct_plain_array import PlainArray


def native_shape(value):
    return [native_shape(x) if isinstance(x,BSLArray) else x for x in value.items]

def direct_shape(value):
    return [direct_shape(x) if type(x) is PlainArray else x for x in value]

class NakedResourcesTests(unittest.TestCase):
    def compare(self,dimensions,cap=40,depth=64):
        outcomes=[]
        with patch.object(values,'_MAX_ARRAY_CONSTRUCTION',cap),patch.object(values,'_MAX_ARRAY_DIMENSIONS',depth):
            for direct in (False,True):
                try:
                    value=direct_shape(resources.bounded_array(*dimensions)) if direct else native_shape(BSLArray(*dimensions))
                    outcomes.append(('ok',value))
                except Exception as error:outcomes.append((type(error),str(error)))
        self.assertEqual(*outcomes)
        return outcomes[0]
    def test_small_patched_vm_cap_refuses_before_array_publication(self):
        # Explicit Python extensions keep the allocation budget. The same BSL
        # in a bare local script is covered by ResourceIntegrationTests.
        vm=Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        vm.execute('Sizes=New Array; Sizes.Add(5);')
        with patch.object(values,'_MAX_ARRAY_CONSTRUCTION',4):
            for constructor in ('New Array(5)', 'New("Массив", Sizes)'):
                with self.subTest(constructor=constructor):
                    with self.assertRaisesRegex(Exception,'предел ресурсов'):
                        vm.execute(f'a={constructor};')
                    self.assertNotIn('a',vm.variables)
            with self.assertRaisesRegex(ValueError,'предел ресурсов'):resources.bounded_array(D(5))
    def test_small_arrays_and_empty(self):
        for dimensions in ((), (D(0),), (D(4),), (D(5),)):
            self.compare(dimensions)

    def test_protected_budget_counts_nested_objects_not_just_leaf_slots(self):
        dimensions = (D(2), D(3))
        expected = [[None] * 3, [None] * 3]
        with patch.object(values, '_MAX_ARRAY_CONSTRUCTION', 9):
            self.assertEqual(native_shape(BSLArray(*dimensions)), expected)
            with self.assertRaisesRegex(ValueError, 'предел ресурсов'):
                resources.bounded_array(*dimensions)
        self.assertEqual(direct_shape(resources.bounded_array(*dimensions, max_slots=10)), expected)
    def test_independent_nested_arrays(self):
        array=resources.bounded_array(D(2),D(2));array[0][0]=7
        self.assertEqual(direct_shape(array),[[7,None],[None,None]])
        self.assertIsNot(array[0],array[1])
    def test_plain_array_is_not_limited_to_protected_depth(self):
        with patch.object(values, '_MAX_ARRAY_DIMENSIONS', 1):
            self.assertEqual(native_shape(BSLArray(D(1), D(1))), [[None]])
            with self.assertRaisesRegex(ValueError, 'предел измерений'):
                resources.bounded_array(D(1), D(1))
    def test_local_bsl_array_constructor_has_no_fixed_dimension_ceiling(self):
        vm=Interpreter()
        self.addCleanup(vm.close)
        plan=vm.prepare('A=New Array('+','.join(['1']*320)+');')
        vm.execute_prepared(plan)
        node=vm.variables['a']
        for _ in range(320):
            self.assertIs(type(node),PlainArray)
            self.assertEqual(len(node),1)
            node=list.__getitem__(node,0)
        self.assertIsNone(node)

    def test_bad_values_match(self):
        for dimensions in ((D(-1),),(D('0.5'),),(True,),(D('NaN'),),(D('Infinity'),),(D(0),D(2)),(D(1),D(-2))):self.compare(dimensions)
    def test_huge_exponent_rejected_before_int(self):
        with patch.object(resources,'int',side_effect=AssertionError('integer materialized'),create=True):
            with self.assertRaisesRegex(ValueError,'предел ресурсов'):resources.bounded_array(D('1e1000000'))
            with self.assertRaisesRegex(ValueError,'предел роста'):resources.bounded_insert([],D('1e1000000'))
    def test_all_dimensions_validate_before_integer_conversion(self):
        with patch.object(resources,'int',side_effect=AssertionError('integer materialized'),create=True):
            with self.assertRaisesRegex(ValueError,'отрицательным'):resources.bounded_array(D(1),D(-1))
    def test_protected_insert_cap_and_failure_has_no_mutation(self):
        with patch.object(values,'_MAX_INSERT_GROWTH',4):
            for index in (D(0),D(1),D(2),D(5),D(6),D(-1),D('0.5'),True,D('Infinity')):
                reference=BSLArray();reference.items[:]=[1,2];direct=[1,2];outcomes=[]
                for action in (lambda:reference.insert(index,7),lambda:resources.bounded_insert(direct,index,7)):
                    try:outcomes.append(('ok',action()))
                    except Exception as error:outcomes.append((type(error),str(error)))
                if type(index) is D and index == D(6):
                    self.assertEqual(outcomes[0][0], 'ok')
                    self.assertIs(outcomes[1][0], ValueError)
                    self.assertEqual(reference.items, [1, 2, None, None, None, None, 7])
                    self.assertEqual(direct, [1, 2])
                else:
                    self.assertEqual(*outcomes)
                    self.assertEqual(reference.items, direct)
                    if outcomes[0][0] != 'ok':
                        self.assertEqual(direct, [1, 2])
    def test_insert_missing_value_and_explicit_caps(self):
        array=[];resources.bounded_insert(array,D(2),max_growth=3);self.assertEqual(array,[None,None,None])
        with self.assertRaises(ValueError):resources.bounded_array(D(3),max_slots=2)
        with self.assertRaises(ValueError):resources.bounded_array(D(1),D(1),max_dimensions=1)
    def test_caps_are_read_from_shared_runtime_constants(self):
        with patch.object(values,'_MAX_ARRAY_CONSTRUCTION',1):
            with self.assertRaises(ValueError):resources.bounded_array(D(2))
        self.assertEqual(list.copy(resources.bounded_array(D(2))),[None,None])
