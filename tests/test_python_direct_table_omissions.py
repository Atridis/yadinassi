"""Bounded table call-site holes: defaults, eager rejection, owner guards."""
from pathlib import Path
import unittest
from yadinassi import Interpreter, BSLError
from yadinassi.syntax.parser import parse
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.collections.value_tables import BSLValueTable


class DirectTableOmissionsTests(unittest.TestCase):
    def test_defaults_source_ast_prepared_execute_and_eval_without_vm(self):
        setup='T=New ValueTable;T.Columns.Add("A");T.Add();'
        body='C=T.Columns.Add(,,"Header",);D=T.Columns.Insert(0,"D",,);R=T.Copy(,"A");'
        for route in ('source','ast','prepared','execute','eval'):
            with self.subTest(route=route):
                vm=Interpreter();vm.execute(setup)
                if route=='source':vm.execute(body)
                elif route=='ast':vm.execute_program(parse(body))
                elif route=='prepared':vm.execute_prepared(vm.prepare(body))
                elif route=='execute':vm.execute('Var C,D,R;Execute("'+body.replace('"','""')+'");')
                else:
                    vm.execute('C=Eval("T.Columns.Add(,,""Header"",)");D=Eval("T.Columns.Insert(0,""D"",,)");R=Eval("T.Copy(,""A"")");')
                self.assertEqual(vm.execute('C.Name'),'');self.assertEqual(vm.execute('C.Title'),'Header')
                self.assertEqual(vm.execute('C.Width'),0);self.assertEqual(vm.execute('D.Title'),'')
                self.assertEqual(vm.execute('R.Count()'),1);self.assertEqual(vm.execute('R.Columns.Count()'),1)

    def test_required_and_excess_holes_reject_before_argument_effects(self):
        vm=Interpreter(allow_extensions=True);vm.execute('T=New ValueTable;T.Columns.Add("A");R=T.Add();')
        seen=[];vm.register_function('Effect',lambda:seen.append('effect') or 0)
        for text in ('T.Columns.Insert(,Effect())','T.FillValues(,Effect())','T.Get(,Effect())',
                     'R.Set(,Effect())','T.Copy(Effect(),,)','T.Columns.Add("B",,Effect(),,)'):
            with self.subTest(text=text),self.assertRaises(BSLError):vm.execute(text)
            self.assertEqual(seen,[])

    def test_optional_versus_explicit_undefined_and_aliases(self):
        vm=Interpreter()
        vm.execute('T=New ТаблицаЗначений;C=T.Колонки.Добавить(,,"Header");D=T.Колонки.Вставить(0,"D",,,);T.Добавить();T.ЗаполнитьЗначения(7,);R=T.Скопировать(,);Q=T.СкопироватьКолонки();')
        self.assertEqual(vm.execute('C.Name'),'');self.assertEqual(vm.execute('D.Width'),0)
        self.assertEqual(vm.execute('R.Count()'),1);self.assertEqual(vm.execute('Q.Count()'),0)
        with self.assertRaises(BSLError):vm.execute('T.Columns.Add(Undefined);')

    def test_column_defaults_lower_to_keywords_and_ordinary_calls_stay_direct(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        python = vm.prepare('T=New ValueTable; T.Columns.Add("X"); '
                            'C=T.Columns.Add(,,"Title"); D=T.Columns.Insert(0,"D",,);')._plan.generated_source
        self.assertIn("._bsl_proc_add('X')", python)
        self.assertIn("._bsl_value_add_table_column_defaults(title='Title')", python)
        self.assertIn("._bsl_value_insert_table_column_defaults(index=0, name='D')", python)
        self.assertNotIn('_BindCollectionDefaults', python)

    def test_same_omission_uses_the_actual_collection_parameters(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('T=New ValueTable; Cols=T.Columns; C=Cols.Add(,,"Title"); '
                   'V=New ValueList; Item=V.Add(,,True);')
        self.assertEqual(vm.execute('C.Title'), 'Title')
        self.assertIs(vm.execute('Item.Check'), True)

    def test_valid_effect_order_and_once(self):
        vm=Interpreter(allow_extensions=True);vm.execute('T=New ValueTable;');seen=[]
        vm.register_function('Arg',lambda tag,value:seen.append(tag) or value)
        vm.execute('C=T.Columns.Insert(Arg("index",0),Arg("name","X"),,Arg("title","H"),Arg("width",4));')
        self.assertEqual(seen,['index','name','title','width']);self.assertEqual(vm.execute('C.Width'),4)

    def test_owner_mutation_and_close_rechecked_after_arguments(self):
        for receiver in ('T.Columns','Cols'):
            for operation in ('.Add(,,Effect())','.Insert(0,"X",,Effect())'):
                for action in ('owner','close'):
                    with self.subTest(receiver=receiver,operation=operation,action=action):
                        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close)
                        vm.execute('T=New ValueTable;Cols=T.Columns;');columns=vm.variables['cols']
                        def effect():
                            if action=='owner':
                                columns.table=other
                            else:vm.close()
                            return 'H'
                        vm.execute('Other=New ValueTable;');other=vm.variables['other']
                        vm.register_function('Effect',effect)
                        with self.assertRaises(BoundaryViolation):
                            vm.execute(receiver+operation+';')
                        self.assertEqual(columns.items,())
                        self.assertEqual(other.columns.items,())

    def test_computed_receiver_and_subclass_remain_unadmitted(self):
        vm=Interpreter(allow_extensions=True);seen=[]
        vm.register_function('Receiver',lambda:seen.append('receiver') or BSLValueTable())
        with self.assertRaises(BSLError):vm.execute('Receiver().Copy(,);')
        self.assertEqual(seen,[])
        class Foreign(BSLValueTable):
            def get_method(self,name):seen.append('get_method');raise AssertionError
        vm.variables['bad']=Foreign()
        with self.assertRaises(BoundaryViolation):vm.execute('Bad.Copy(,);')
        self.assertEqual(seen,[])

    def test_bounded_slice_write_guard_is_not_relaxed(self):
        vm=Interpreter(allow_extensions=True);vm.execute('T=New ValueTable;Cols=T.Columns;');table=vm.variables['t'];table._bounded_slice_read=True
        seen=[];vm.register_function('Effect',lambda:seen.append('effect') or 'H')
        for code in ('T.Columns.Add(,,Effect());','T.Columns.Add(Effect());',
                     'T.Columns.Insert(0,"X",,Effect());','Cols.Insert(0,"X",,Effect());',
                     'T.FillValues(Effect(),);','T.Copy(,Effect());','T.Copy(,);'):
            with self.assertRaises(BSLError):vm.execute(code)
            self.assertEqual(seen,[])
        self.assertEqual(table.columns.items,())
        self.assertEqual(table.count(),0)

    def test_bounded_insert_omission_rejects_before_bsl_actual_without_extensions(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Var Touched; Touched=0; T=New ValueTable; Cols=T.Columns; '
                   'Function Effect() Touched=Touched+1; Return "Title"; EndFunction;')
        table = vm.variables['t']
        table._bounded_slice_read = True
        for receiver in ('T.Columns', 'Cols'):
            with self.subTest(receiver=receiver), self.assertRaisesRegex(BSLError, 'readonly'):
                vm.execute(receiver+'.Insert(0,"X",,Effect());')
            self.assertEqual(vm.variables['touched'], 0)
            self.assertEqual(table.columns.items, ())

    def test_bound_copy_does_not_export_a_table_restricted_during_actuals(self):
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close)
        vm.execute('T=New ValueTable;T.Columns.Add("X");T.Add().X=7;')
        table=vm.variables['t'];seen=[]
        def restrict():
            seen.append('restrict')
            table._bounded_slice_read=True
            return 'X'
        vm.register_function('Restrict',restrict)
        for call in ('T.Copy(,Restrict())','T.CopyColumns(Restrict())'):
            table._bounded_slice_read=False
            with self.subTest(call=call),self.assertRaises(BSLError):
                vm.execute_prepared(vm.prepare('Result='+call+';'))
            self.assertNotIn('result',vm.variables)
            self.assertEqual(table.get(0).get_member('X'),7)
        self.assertEqual(seen,['restrict','restrict'])

    def test_native_default_column_record_is_distinct_from_omission_control(self):
        fixture=(Path(__file__).resolve().parents[1]/'tests/fixtures/native_windows/collections.out').read_text(encoding='utf-8-sig')
        record=fixture.split('table.mutate.column-add-default: [',1)[1].split('\n]',1)[0]
        for field,value in (('Name','{"S",""}'),('Title','{"S",""}'),('Width','{"N",0}')):
            self.assertIn('Result.'+field+'='+value,record)
        # Partial omitted slots are checked against canonical runtime above;
        # this frozen observation establishes defaults, not a new native probe.
