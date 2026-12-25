"""Direct ValueList call and reference contracts; no VM dispatch."""
import unittest
from decimal import Decimal
from yadinassi import Interpreter, BSLError
from yadinassi.syntax.parser import parse
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.collections.value_lists import BSLValueListItem

class DirectValueListTests(unittest.TestCase):
    def test_source_ast_prepared_and_persistent_references(self):
        source='L=New ValueList;I=L.Add(10,"old",True);Procedure SetField(X) X=27;EndProcedure SetField(I.Value);R=L[0].Value;'
        for route in ('source','ast','prepared'):
            vm=Interpreter()
            if route=='source':vm.execute(source)
            elif route=='ast':vm.execute_program(parse(source))
            else:vm.execute_prepared(vm.prepare(source))
            self.assertEqual(vm.variables['r'],27)
            vm.execute('SetField(I.Presentation);')
            self.assertEqual(vm.execute('I.Presentation'),'27')

    def test_native_integer_values_positions_and_bulk_load_share_storage_rules(self):
        vm=Interpreter();self.addCleanup(vm.close)
        vm.execute('''
            L=New ValueList; First=L.Add(7,4,1); L.Insert(0,9);
            R=L[1].Value; P=First.Presentation; C=First.Check;
            L.Move(0,1); Last=L.Get(1).Value;
            A=New Array; A.Add(8); A.Add(3); L.LoadValues(A);
            L[0].Value=6; L.FillChecks(1); Loaded=L.FindByValue(6).Check;
        ''')
        for name,value in dict(r=7,p='4',c=True,last=9,loaded=True).items():
            self.assertEqual(vm.variables[name],value)
        self.assertEqual(vm.execute('L[1].Value'),3)

    def test_integer_value_list_fields_remain_native_across_all_mutations(self):
        from decimal import Decimal
        from contextlib import closing
        import sys

        # Project-local exact integer lane, not a new native 1C precision claim.
        wide=2**128-1
        source=f"""
        Procedure Inc(X)
            X=X+1;
        EndProcedure
        L=New ValueList; First=L.Add({wide}); L.Insert(0,7);
        Added=First.Value+1; Inserted=L.Get(0).Value;
        First.Value={wide}; Inc(First.Value); ByRef=First.Value;
        C=L.Copy(); Copied=C.Get(1).Value;
        A=L.UnloadValues(); Unloaded=A.Get(1);
        B=New ValueList; B.LoadValues(A); Loaded=B.Get(1).Value;
        Identifier=First.GetID(); L.Delete(First); Detached=First.GetID();
        """
        expected={'added':wide+1,'inserted':7,'byref':wide+1,'copied':wide+1,
                  'unloaded':wide+1,'loaded':wide+1,'identifier':0,'detached':-1}
        for extensions in (False,True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare(source)
                observed={}
                def capture(frame,event,result):
                    if event=='return' and frame.f_code.co_name=='naked_module' and type(result) is dict:
                        observed.update(result)
                previous=sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for name,value in expected.items():
                    with self.subTest(name=name):
                        self.assertEqual(observed[name],value)
                        self.assertIs(type(observed[name]),int)
                        self.assertEqual(vm.variables[name],Decimal(value))
                        self.assertIs(type(vm.variables[name]),Decimal)
                item=vm.variables['first']
                self.assertIs(type(item.get_member('Value')),Decimal)
                self.assertIs(type(item.get_id()),Decimal)
                self.assertEqual(item.get_id(),Decimal(-1))

    def test_value_list_numbers_keep_typed_lookup_sort_presentation_and_codec(self):
        vm=Interpreter()
        self.addCleanup(vm.close)
        vm.execute("""
            L=New ValueList; Flag=L.Add(True); Whole=L.Add(1,1234);
            Scaled=L.Add(1.00); Negative=L.Add(-3); Fraction=L.Add(1.25); Text=L.Add("1");
            Match=L.FindByValue(1.000); M1=L.FindByValue(True);
            Alias=L.Get(1); Before=Alias.Value;
            L.SortByValue(); After=Alias.Value;
            Payload=ValueToStringInternal(L); Restored=ValueFromStringInternal(Payload);
        """)
        self.assertIs(vm.variables['match'],vm.variables['whole'])
        self.assertIs(vm.variables['m1'],vm.variables['flag'])
        self.assertIs(vm.variables['alias'],vm.variables['whole'])
        owner=vm.variables['l']
        self.assertEqual([item.value for item in owner.items],[True,-3,1,Decimal('1.00'),Decimal('1.25'),'1'])
        self.assertIs(type(owner.items[1].value),int)
        self.assertIs(owner.items[2],vm.variables['whole'])
        self.assertIs(owner.items[3],vm.variables['scaled'])
        self.assertIs(type(owner.items[2].value),int)
        self.assertIs(type(owner.items[3].value),Decimal)
        self.assertEqual(owner.items[3].value.as_tuple(),Decimal('1.00').as_tuple())
        self.assertEqual(vm.execute('String(Whole)'), '1\u00a0234')
        self.assertEqual(vm.execute('String(Negative)'), '-3')
        self.assertEqual(vm.execute('ValueToStringInternal(Restored)'),vm.variables['payload'])
        # Public Python serialization and object getter preserve the old ABI.
        from yadinassi.formats.storage.serialization import value_to_string_internal
        self.assertEqual(value_to_string_internal(owner),vm.variables['payload'])
        self.assertIs(type(owner.items[1].get_member('Value')),Decimal)
        host_values=owner.unload_values()
        self.assertIs(type(host_values.items[1]),Decimal)
        self.assertEqual(value_to_string_internal(host_values),
                         vm.execute('ValueToStringInternal(L.UnloadValues())'))
        vm.execute('L.SortByValue(SortDirection.Desc);')
        self.assertIs(owner.items[2],vm.variables['whole'])
        self.assertIs(owner.items[3],vm.variables['scaled'])
        vm.execute('L.Delete(Whole);')
        self.assertIs(vm.execute('L.FindByValue(1)'),vm.variables['scaled'])

    def test_source_startup_preserves_value_list_integers(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        source=b"""Procedure OnStart()
            L=New ValueList; L.Add(340282366920938463463374607431768211455); A=L.UnloadValues();
            Message(A.Get(0)+1=340282366920938463463374607431768211456);
        EndProcedure"""
        output=[]
        app=SourceApplication(package(code=source),output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['Да'])

    def test_rejection_precedes_all_argument_effects(self):
        vm=Interpreter(allow_extensions=True);seen=[]
        vm.register_function('Effect',lambda:seen.append(1) or Decimal(0))
        vm.execute('L=New ValueList;L.Add(1);')
        for code in ('X=L.Delete(Effect())','X=L.Clear()','L.Insert(,Effect())','L.Get(,Effect())','L.FillChecks(,Effect())'):
            vm.execute('Caught=False;Try '+code+';Except Caught=True;EndTry;')
            self.assertTrue(vm.variables['caught'],code)
            self.assertEqual(seen,[]);self.assertEqual(vm.execute('L.Count()'),1)
        vm.register_function('Receiver',lambda:seen.append(2) or vm.variables['l'])
        vm.execute('Try Receiver().Add(,Effect());Except Caught=True;EndTry;')
        self.assertEqual(seen,[])

    def test_named_holes_defaults_and_explicit_values(self):
        vm=Interpreter();vm.execute('L=New СписокЗначений;A=L.Добавить(,,);B=L.Вставить(0,,"b",True);Try C=L.Add(Undefined,Undefined,Undefined);Except Caught=True;EndTry;')
        self.assertIsNone(vm.execute('A.Value'));self.assertEqual(vm.execute('A.Presentation'),'')
        self.assertIs(vm.execute('A.Check'),False);self.assertIs(vm.execute('B.Check'),True)
        self.assertTrue(vm.variables['caught']);self.assertEqual(vm.execute('L.Count()'),2)

    def test_readonly_slot_and_private_or_noncanonical_receivers(self):
        vm=Interpreter(allow_extensions=True);vm.execute('L=New ValueList;I=L.Add(1);Procedure Change(X,Y) X=2;EndProcedure')
        seen=[];vm.register_function('Effect',lambda:seen.append(1))
        with self.assertRaises(BoundaryViolation):vm.execute('Change(L.ValueType,Effect());')
        self.assertEqual(seen,[])
        for text in ('L.items','I._owner_ref','For Each X In I Do EndDo;'):
            with self.assertRaises((BSLError,BoundaryViolation)):vm.execute(text)
        class Item(BSLValueListItem):pass
        bad=object.__new__(Item);vm.variables['bad']=bad
        with self.assertRaises(BoundaryViolation):vm.execute('Change(Bad.Value,Effect());')
        self.assertEqual(seen,[])

    def test_mutated_owner_rechecked_after_arguments(self):
        vm=Interpreter(allow_extensions=True);vm.execute('L=New ValueList;I=L.Add(1);')
        self.assertEqual(vm.execute('I.Value'), Decimal(1))
        def mutate():
            vm.variables['i']._owner_ref=lambda:object()
            return Decimal(4)
        vm.register_function('Mutate',mutate)
        with self.assertRaises(BoundaryViolation):vm.execute('I.Value=Mutate();')
        mutate()
        with self.assertRaises(BoundaryViolation):vm.execute('I.Value;')
        self.assertEqual(vm.variables['l'].get(Decimal(0)).value,Decimal(1))

    def test_nonconstructible_item_and_readonly_index(self):
        vm=Interpreter();vm.execute('L=New ValueList;')
        for name in ('ValueListItem','ЭлементСпискаЗначений'):
            vm.execute('Caught=False;Try New '+name+';Except Caught=True;EndTry;')
            self.assertTrue(vm.variables['caught'])
        vm.execute('L.Add(1);Try L[0]=2;Except Caught=True;EndTry;')
        self.assertEqual(vm.execute('L[0].Value'),1)

    def test_existing_named_table_column_omissions(self):
        vm=Interpreter();vm.execute('T=New ValueTable;C=T.Columns.Add("A",,"Header");R=C.Title;')
        self.assertEqual(vm.variables['r'],'Header')

    def test_retained_field_reference_rejects_closed_runtime(self):
        vm=Interpreter(allow_extensions=True);captured=[]
        vm.register_function('Capture',lambda reference:captured.append(reference))
        vm.functions['capture'].reference_parameters=frozenset({0})
        vm.execute('L=New ValueList;I=L.Add(1);Capture(I.Value);')
        self.assertEqual(len(captured),1)
        item=vm.variables['i'];vm.close()
        for operation in (captured[0].get,lambda:captured[0].set(9)):
            with self.assertRaises(BoundaryViolation):operation()
        self.assertEqual(item.value,1)
