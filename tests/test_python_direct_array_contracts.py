"""Native Array contract repairs, retaining direct representation and budgets."""
import unittest
from decimal import Decimal
from unittest.mock import patch
from yadinassi import Interpreter, BSLError
from yadinassi.types import values
from yadinassi.syntax.parser import parse
from yadinassi.types.values import BSLFixedArray
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.codegen.direct_resources import bounded_array
from yadinassi.execution.direct.python_direct_plain_array import PlainArray

class DirectArrayContractTests(unittest.TestCase):
    # Each producer returns the public BSL Array type, not a special collection.
    _returned_arrays = (
        ('split', 'A=StrSplit("a,b",",");', '"b"'),
        ('json', 'R=New JSONReader; R.SetString("[1,2]"); A=ReadJSON(R);', '2'),
        ('codec', 'A=ValueFromStringInternal(ValueToStringInternal(StrSplit("a,b",",")));', '"b"'),
        ('table', 'T=New ValueTable; T.Columns.Add("N"); T.Add().N=1; '
                  'T.Add().N=2; A=T.UnloadColumn("N");', '2'),
        ('tree', 'T=New ValueTree; T.Columns.Add("N"); T.Rows.Add().N=1; '
                 'T.Rows.Add().N=2; A=T.Rows.UnloadColumn("N");', '2'),
        ('list', 'V=New ValueList; V.Add(1); V.Add(2); A=V.UnloadValues();', '2'),
        ('regex', 'A=StrFindAllByRegularExpression("a1b2","[0-9]");', None),
        ('groups', 'R=StrFindByRegularExpression("a1","([a-z])([0-9])"); A=R.GetGroups();', None),
    )

    def test_find_on_arrays_returned_from_builtin_operations(self):
        for extensions in (False, True):
            for family, setup, original_needle in self._returned_arrays:
                with self.subTest(extensions=extensions, family=family):
                    vm = Interpreter(allow_extensions=extensions)
                    self.addCleanup(vm.close)
                    vm.execute(setup)
                    self.assertIs(vm.execute('(TypeOf(A)=Type("Array"))'), True)
                    plan = vm.prepare('A.Add("needle"); A.Add(False); A.Add(0); A.Add("needle"); '
                                      'First=A.Найти("needle"); BoolIndex=A.Find(False); '
                                      'NumberIndex=A.Find(0); Missing=A.Find("absent");')
                    vm.execute_prepared(plan)
                    self.assertEqual(
                        (vm.variables['first'], vm.variables['boolindex'], vm.variables['numberindex']),
                        (Decimal(2), Decimal(3), Decimal(4)))
                    self.assertIsNone(vm.variables['missing'])
                    if original_needle is not None:
                        self.assertEqual(vm.execute('A.Find('+original_needle+')'), Decimal(1))

    def test_array_find_identity_does_not_depend_on_array_producer(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Child=StrSplit("x",","); Other=StrSplit("x",","); '
                   'A=New Array; A.Add(Child); B=StrSplit("a",","); B.Add(Child);')
        self.assertEqual(vm.execute('A.Find(Child)'), Decimal(0))
        self.assertIsNone(vm.execute('A.Find(Other)'))
        self.assertEqual(vm.execute('B.Find(Child)'), Decimal(1))
        self.assertIsNone(vm.execute('B.Find(Other)'))

    def test_returned_array_methods_do_not_admit_host_subclasses(self):
        calls = []

        class Foreign(values.BSLArray):
            def __getattribute__(self, name):
                calls.append(name)
                raise AssertionError('foreign hook')

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        vm.variables['foreign'] = object.__new__(Foreign)
        vm.execute('A=StrSplit("a",",");')
        for source in ('Foreign.Find(1)', 'Foreign.Insert(0,1)', 'A.Find(Foreign)'):
            with self.subTest(source=source), self.assertRaises(BoundaryViolation):
                vm.execute(source)
        self.assertEqual(calls, [])

    def test_insert_on_arrays_returned_from_builtin_operations(self):
        for extensions in (False, True):
            for family, setup, _ in self._returned_arrays:
                with self.subTest(extensions=extensions, family=family):
                    vm = Interpreter(allow_extensions=extensions)
                    self.addCleanup(vm.close)
                    vm.execute(setup)
                    original = vm.variables['a']
                    first, second = original.items
                    vm.execute_prepared(vm.prepare('A.Insert(1,"middle"); A.Вставить(4,"tail"); A.Insert(6);'))
                    self.assertIs(vm.variables['a'], original)
                    self.assertIs(original.items[0], first)
                    self.assertIs(original.items[2], second)
                    self.assertEqual(list(original.items), [first, 'middle', second, None, 'tail', None, None])
                    self.assertEqual(vm.execute('A.Count()'), Decimal(7))
                    self.assertEqual(vm.execute('A.UBound()'), Decimal(6))

    def test_returned_array_insert_failure_preserves_contents(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('A=StrSplit("a,b",",");')
        original = vm.variables['a']
        for invalid in ('-1', '0.5', 'True', '"3"', 'Undefined', '100000000000000000000'):
            with self.subTest(invalid=invalid), self.assertRaises(BSLError):
                vm.execute('A.Insert('+invalid+',"new");')
            self.assertIs(vm.variables['a'], original)
            self.assertEqual(list(original.items), ['a', 'b'])
        vm.execute('A.Insert(1,"ok");')
        self.assertEqual(list(original.items), ['a', 'ok', 'b'])

    def test_source_startup_can_find_and_insert_returned_array(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication

        source = b"""Procedure OnStart()
            A=StrSplit("a,b",",");
            A.Insert(1,"middle");
            Message(A.Find("middle"));
            Message(A.Count());
        EndProcedure"""
        log = []
        app = SourceApplication(package(code=source), output=log.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(log, ['1', '3'])

    def test_fixed_copy_routes_nested_aliases_and_no_vm_dispatch(self):
        source='''A=New Array; Child=New Array; Child.Add(7);
S=New Structure("N",1); A.Add(Child); A.Add(Child); A.Add(S);
F=New FixedArray(A); B=New Array(F); B[0][0]=9; S.N=2;'''
        for route in ('source','ast','prepared'):
            with self.subTest(route=route):
                vm=Interpreter()
                if route=='source':vm.execute(source)
                elif route=='ast':vm.execute_program(parse(source))
                else:vm.execute_prepared(vm.prepare(source))
                b=vm.variables['b'];a=vm.variables['a'];f=vm.variables['f']
                self.assertIs(type(b),PlainArray);self.assertIs(type(b[0]),PlainArray)
                self.assertIsNot(b[0],b[1]);self.assertEqual(list.copy(b[0]),[9]);self.assertEqual(list.copy(b[1]),[7])
                self.assertEqual(list.copy(a[0]),[7]);self.assertEqual(f.items[0].items,(7,))
                self.assertIs(b[2],a[2]);self.assertEqual(vm.execute('B[2].N'),2)

    def test_fixed_copy_uses_allocation_budget_only_at_protected_boundaries(self):
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                vm.execute('Child=New Array(3); Child[2]=7; A=New Array; A.Add(Child); '
                           'F=New FixedArray(A); Saved=9;')
                with patch.object(values, '_MAX_ARRAY_CONSTRUCTION', 4):
                    protected = ('Saved=Eval("New Array(F)");',
                                 'Execute("Saved=New Array(F);");')
                    if extensions:
                        protected += ('Saved=New Array(F);',)
                    for source in protected:
                        with self.assertRaisesRegex(BSLError, 'предел ресурсов'):
                            vm.execute(source)
                        self.assertEqual(vm.variables['saved'], 9)
                    if not extensions:
                        vm.execute_prepared(vm.prepare('Saved=New Array(F); Saved[0][2]=8;'))
                        self.assertEqual(vm.variables['saved'][0][2], 8)
                        self.assertEqual(vm.variables['f'].items[0].items[2], 7)

    def test_copy_budget_depth_cycle_and_corrupt_storage_before_publication(self):
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close);vm.execute('A=New Array; A.Add(1); F=New FixedArray(A); Saved=7;')
        with patch.object(values,'_MAX_ARRAY_CONSTRUCTION',0):
            with self.assertRaises(BSLError):vm.execute('Saved=New Array(F)')
        self.assertEqual(vm.variables['saved'],7)
        f=vm.variables['f']
        for items in ([1],(f,)):
            f.items=items
            with self.assertRaises((TypeError,ValueError)):bounded_array(f)
        f.items=()
        with self.assertRaises(ValueError):bounded_array(f,max_dimensions=0)
        child=object.__new__(BSLFixedArray);child.items=(1,)
        f.items=(child,child)
        with self.assertRaises(ValueError):bounded_array(f,max_slots=5)
        self.assertEqual([list.copy(row) for row in bounded_array(f,max_slots=6)],[[1],[1]])
        with self.assertRaises(ValueError):bounded_array(f,max_dimensions=1)

    def test_exact_fixed_type_only_and_no_foreign_iteration(self):
        class Foreign:
            def __iter__(self):raise AssertionError('foreign iterator')
        class Child(BSLFixedArray):
            def __getattribute__(self,name):raise AssertionError('subclass access')
        for item in (Foreign(),object.__new__(Child),(),[]):
            vm=Interpreter();vm.variables['x']=item
            with self.assertRaises(BSLError):vm.execute('New Array(X)')

    def test_omissions_are_not_undefined_and_do_not_publish_mutation(self):
        for call in ('A.Add(,)','A.Insert(0,)','A.Insert(,1)','A.Set(0,)','A.Delete(0,)'):
            vm=Interpreter()
            vm.execute('A=New Array; A.Add("kept"); Caught=False;')
            vm.execute('Try '+call+'; Except Caught=True; EndTry;')
            self.assertTrue(vm.variables['caught'])
            self.assertEqual(vm.execute('A.Count()'),1);self.assertEqual(vm.execute('A[0]'),'kept')

    def test_omission_does_not_evaluate_arguments(self):
        for call in ('A.Insert(Effect(),)', 'A.Set(,Effect())'):
            events=[];vm=Interpreter(allow_extensions=True)
            vm.register_function('Effect',lambda:events.append('effect') or 0)
            vm.execute('A=New Array; A.Add(7);')
            with self.assertRaises(BSLError):vm.execute(call)
            self.assertEqual(events,[]);self.assertEqual(vm.execute('A[0]'),7)
            vm.execute('A.Insert(0,9);');self.assertEqual(vm.execute('A.Count()'),2)

    def test_insert_uses_both_canonical_array_representations(self):
        """Sized and unsized constructors now share one native representation."""
        for constructor, fill in (('New Array', 'A.Add(7);'), ('New Array(1)', 'A[0]=7;')):
            for prepared in (False, True):
                with self.subTest(constructor=constructor, prepared=prepared):
                    vm=Interpreter(allow_extensions=True)
                    self.addCleanup(vm.close)
                    events=[]
                    vm.register_function('Position', lambda: events.append('position') or Decimal(0))
                    vm.register_function('Payload', lambda: events.append('payload') or 'first')
                    vm.execute('A='+constructor+'; '+fill)
                    storage=vm.variables['a']
                    self.assertIs(type(storage), PlainArray)
                    def execute(source):
                        if prepared:
                            return vm.execute_prepared(vm.prepare(source))
                        return vm.execute(source)
                    execute('A.Insert(Position(),Payload()); A.Вставить(3);')
                    self.assertIs(vm.variables['a'], storage)
                    self.assertEqual(list(storage), ['first',7,None,None])
                    self.assertEqual(events, ['position','payload'])
                    with patch.object(values, '_MAX_INSERT_GROWTH', 1):
                        with self.assertRaisesRegex(BSLError, 'предел роста'):
                            execute('A.Insert(5,9);')
                    self.assertEqual(list(storage), ['first',7,None,None])

    def test_fixed_copy_rejects_extra_dimension_and_nested_subclass(self):
        vm=Interpreter();vm.execute('F=New FixedArray(New Array);')
        with self.assertRaises(BSLError):vm.execute('New Array(F,2)')
        class Child(BSLFixedArray):pass
        child=object.__new__(Child);child.items=()
        vm.variables['f'].items=(child,)
        with self.assertRaises(BSLError):vm.execute('New Array(F)')

    def test_late_owner_revocation_still_prevents_fixed_copy(self):
        vm=Interpreter(allow_extensions=True);vm.execute('F=New FixedArray(New Array); Saved=7;')
        def close():vm.close();return vm.variables['f']
        vm.register_function('CloseOwner',close)
        with self.assertRaises(BoundaryViolation):vm.execute('Saved=New Array(CloseOwner())')
        self.assertEqual(vm.variables['saved'],7)
