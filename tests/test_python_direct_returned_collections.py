"""Ordinary collection operations do not depend on how the value was produced."""
from decimal import Decimal
import unittest

from yadinassi import Interpreter
from yadinassi.collections.maps import BSLMap
from yadinassi.collections.structures import BSLStructure
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation


class ReturnedCollectionTests(unittest.TestCase):
    _map_sources = (
        'R=New JSONReader; R.SetString("{""a"":1,""b"":2}"); M=ReadJSON(R,True);',
        'A=New Map; A.Insert("a",1); A.Insert("b",2); '
        'M=ValueFromStringInternal(ValueToStringInternal(A));',
    )
    _structure_sources = (
        'R=New JSONReader; R.SetString("{""a"":1,""b"":2}"); M=ReadJSON(R);',
        'M=ValueFromStringInternal(ValueToStringInternal(New Structure("a,b",1,2)));',
    )

    def test_returned_map_delete_and_clear_preserve_alias_and_key_domains(self):
        for extensions in (False, True):
            for setup in self._map_sources:
                for delete, clear in (('Delete','Clear'), ('Удалить','Очистить')):
                    with self.subTest(extensions=extensions, setup=setup, delete=delete):
                        vm=Interpreter(allow_extensions=extensions)
                        self.addCleanup(vm.close)
                        vm.execute(setup)
                        self.assertIs(vm.execute('(TypeOf(M)=Type("Map"))'), True)
                        vm.execute('Alias=M; F=New FixedMap(M); M.Insert(True,3); M.Insert(1,4);')
                        original=vm.variables['m']
                        vm.execute_prepared(vm.prepare(f'M.{delete}(1.0); M.{delete}("missing"); M.{delete}("a");'))
                        self.assertIs(vm.variables['alias'], original)
                        self.assertIsNone(vm.execute('Alias.Get(1)'))
                        self.assertIsNone(vm.execute('Alias["a"]'))
                        self.assertEqual(vm.execute('Alias.Get(True)'), Decimal(3))
                        self.assertEqual(vm.execute('Alias.Count()'), Decimal(2))
                        self.assertEqual(vm.execute('F.Count()'), Decimal(2))
                        vm.execute(f'M.{clear}(); M.{clear}(); M.Insert("new",5);')
                        self.assertEqual(vm.execute('Alias.Count()'), Decimal(1))
                        self.assertEqual(vm.execute('Alias.Get("new")'), Decimal(5))
                        self.assertEqual(vm.execute('F.Get("a")'), Decimal(1))

    def test_returned_map_clear_is_direct_and_does_not_replace_alias(self):
        for setup in self._map_sources:
            with self.subTest(setup=setup):
                vm=Interpreter()
                self.addCleanup(vm.close)
                vm.execute(setup)
                vm.execute('Alias=M; M.Clear();')
                self.assertIs(vm.variables['m'], vm.variables['alias'])
                self.assertEqual(vm.execute('Alias.Count()'), Decimal(0))

    def test_returned_maps_and_structures_are_ordinary_identity_needles(self):
        for extensions in (False, True):
            for setup in self._map_sources + self._structure_sources:
                with self.subTest(extensions=extensions, setup=setup):
                    vm=Interpreter(allow_extensions=extensions)
                    self.addCleanup(vm.close)
                    vm.execute(setup)
                    original=vm.variables['m']
                    vm.execute(setup.replace('M=', 'Copy='))
                    self.assertIsNot(vm.variables['copy'], original)
                    vm.execute('A=New Array; A.Add(M); A.Add(M); F=New FixedArray(A); '
                               'B=StrSplit("x",","); B.Add(M);')
                    for receiver, expected in (('A',0), ('F',0), ('B',1)):
                        self.assertEqual(vm.execute(f'{receiver}.Найти(M)'), Decimal(expected))
                        self.assertIsNone(vm.execute(f'{receiver}.Find(Copy)'))

    def test_foreign_collection_subclasses_still_do_not_run_host_hooks(self):
        calls=[]
        class ForeignMap(BSLMap):
            def __getattribute__(self,name):
                calls.append(name)
                raise AssertionError('unexpected host hook')
        class ForeignStructure(BSLStructure):
            def __getattribute__(self,name):
                calls.append(name)
                raise AssertionError('unexpected host hook')
        vm=Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        vm.variables['foreignmap']=object.__new__(ForeignMap)
        vm.variables['foreignstructure']=object.__new__(ForeignStructure)
        vm.execute('A=New Array;')
        for source in ('A.Find(ForeignMap)', 'A.Find(ForeignStructure)'):
            with self.subTest(source=source), self.assertRaises(BoundaryViolation):
                vm.execute(source)
        self.assertEqual(calls, [])

    def test_source_startup_uses_same_returned_map_methods(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        source=b"""Procedure OnStart()
            A=New Map; A.Insert("a",1); A.Insert("b",2);
            M=ValueFromStringInternal(ValueToStringInternal(A));
            M.Delete("a"); Message(M.Count()); M.Clear(); Message(M.Count());
        EndProcedure"""
        output=[]
        app=SourceApplication(package(code=source), output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['1','0'])
