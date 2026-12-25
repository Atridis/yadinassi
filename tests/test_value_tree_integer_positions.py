import unittest
from decimal import Decimal as D
from unittest.mock import patch

from yadinassi import Interpreter
from yadinassi.collections.value_trees import (
    BSLValueTree, BSLValueTreeColumnCollection, BSLValueTreeRowCollection, _position)


class ValueTreeIntegerPositionsTests(unittest.TestCase):
    def test_position_preserves_strict_contract(self):
        self.assertIs(type(_position(1, 2)), int)
        self.assertEqual(_position(D(1), 2), 1)
        for value in (True, False, D('1.1'), D('NaN'), D('Infinity')):
            with self.assertRaises(TypeError): _position(value, 3)
        for value in (-1, 3, D(-1), D(3)):
            with self.assertRaises(IndexError): _position(value, 3)
        self.assertEqual(_position(3, 3, True), 3)

    def test_internal_append_supplies_native_position(self):
        tree = BSLValueTree()
        # Inspect argument only: no monkeypatch of numeric or authority helpers.
        with patch.object(BSLValueTreeColumnCollection, 'insert', autospec=True) as insert:
            tree.columns.add('N')
            self.assertIs(type(insert.call_args.args[1]), int)
        with patch.object(BSLValueTreeRowCollection, 'insert', autospec=True) as insert:
            tree.rows.add()
            self.assertIs(type(insert.call_args.args[1]), int)

    def test_actual_tree_indices_and_public_numbers(self):
        tree = BSLValueTree(); column = tree.columns.add('N')
        first = tree.rows.add(); second = tree.rows.insert(0)
        first.set(0, D(7))
        self.assertIs(tree.rows.get(1), first)
        self.assertIs(tree.columns.get(0), column)
        self.assertIs(type(first.get(0)), D)
        self.assertIs(type(tree.rows.count()), D)
        self.assertIs(type(tree.rows.index_of(first)), D)
        self.assertIs(type(tree.columns.index_of(column)), D)
        self.assertIs(type(second.level()), D)
        for collection in (tree.rows, tree.columns):
            with self.assertRaises(TypeError): collection.get(True)
            with self.assertRaises(TypeError): collection.get(D('0.5'))

    def test_native_bsl_integers_reach_tree_number_operations(self):
        setup = """
        T = New ValueTree;
        T.Columns.Add("N");
        A = T.Rows.Add();
        A.N = 1;
        B = T.Rows.Add();
        B.N = True;
        C = A.Rows.Add();
        C.N = 4.5 - 3.5;
        """
        cases = (
            ('R = T.Rows.Итог(0, 1);', D(2)),
            ('R = T.Rows.Total("N");', D(1)),
            ('R = T.Rows.UnloadColumn(0).Count();', D(2)),
            ('V = New Array; V.Add(9); T.Rows.ЗагрузитьКолонку(V, 0); R = A.N;', D(9)),
            ('R = T.Rows.Find(4.5 - 3.5, "N").N;', D(1)),
            ('R = T.Rows.Find(1, "N", 1).N;', D(1)),
            ('R = T.Rows.FindRows(New Structure("N", 1), 1).Count();', D(2)),
            ('R = T.Rows.FindRows(New Structure("N", True), 1).Count();', D(1)),
        )
        for prepared in (False, True):
            for code, expected in cases:
                with self.subTest(prepared=prepared, code=code):
                    vm = Interpreter()
                    source = setup + code
                    if prepared:
                        vm.execute_prepared(vm.prepare(source))
                    else:
                        vm.execute(source)
                    self.assertEqual(vm.variables['r'], expected)

    def test_index_of_stays_integer_inside_translated_bsl(self):
        import sys

        source = """
        T = New ValueTree; Other = New ValueTree;
        C = T.Columns.Add("N"); C2 = T.Columns.Add("K");
        A = T.Rows.Add(); B = T.Rows.Add();
        Foreign = Other.Columns.Add("N");
        RowIndex = T.Rows.IndexOf(B);
        RowMiss = A.Rows.Индекс(B);
        ColIndex = T.Columns.Индекс(C2);
        ColMiss = T.Columns.IndexOf(Foreign);
        V = New ValueTable; VC = V.Columns.Add("N"); V.Add(); VR = V.Add();
        TableIndex = V.IndexOf(VR); TableColIndex = V.Columns.IndexOf(VC);
        L = New ValueList; L.Add(1); LI = L.Add(2); ListIndex = L.IndexOf(LI);
        """
        expected = {'rowindex': 1, 'rowmiss': -1, 'colindex': 1, 'colmiss': -1,
                    'tableindex': 1, 'tablecolindex': 0, 'listindex': 1}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def observe(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update({key: result[key] for key in expected})

                previous = sys.getprofile()
                sys.setprofile(observe)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(vm.variables[key], D(value))
                    self.assertIs(type(vm.variables[key]), D)

    def test_tree_insert_uses_the_concrete_row_and_column_models(self):
        setup = 'T=New ValueTree; C=T.Columns.Add("N"); A=T.Rows.Add(); A.N=7; '
        cases = (
            ('C2=T.Columns.Insert(0,"K"); R=T.Columns.Get(0).Name;', 'K', '_bsl_value_insert'),
            ('B=T.Строки.Вставить(0); B.N=3; R=T.Rows.Get(0).N;', 3, '_bsl_value_insert'),
        )
        for code, expected, method in cases:
            for prepared in (False, True):
                with self.subTest(code=code, prepared=prepared):
                    vm = Interpreter()
                    self.addCleanup(vm.close)
                    source = setup + code
                    if prepared:
                        plan = vm.prepare(source)
                        self.assertIn('.' + method + '(', plan._plan.generated_source)
                        vm.execute_prepared(plan)
                    else:
                        vm.execute(source)
                    self.assertEqual(vm.variables['r'], expected)

    def test_native_tree_lookup_and_total_share_integer_cells_with_host(self):
        from contextlib import closing
        from yadinassi.collections.structures import BSLStructure
        import sys
        wide=2**128-1  # Project-local integer lane; not a native 1C precision claim.
        source=f"""
        T=New ValueTree; T.Columns.Add("N"); T.Columns.Add("Tag");
        A=T.Rows.Add(); A.N={wide}; A.Tag="integer";
        B=A.Rows.Add(); B.N=1; B.Tag="child";
        C=T.Rows.Add(); C.N=True; C.Tag="bool";
        Local=T.Rows.Total("N")+1;
        Recursive=T.Rows.Итог(0,1)+1;
        Direct=T.Rows.Find({wide},"N")=A;
        Mixed=T.Rows.FindRows(New Structure("N,Tag",{wide},"integer"))[0]=A;
        BoolMatch=T.Rows.Найти(True,"N")=C;
        NumberMatch=T.Rows.НайтиСтроки(New Structure("N",1),1)[0]=B;
        Empty=A.Rows.Get(0).Rows.Total("N");
        """
        expected={'local':wide+1,'recursive':wide+2,'empty':0}
        for extensions in (False,True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                from yadinassi.collections.value_trees import _bsl_tree_number
                plan=vm.prepare(source); observed={}; conversions=[]
                def capture(frame,event,result):
                    if event=='return' and frame.f_code.co_name=='naked_module' and type(result) is dict:
                        observed.update(result)
                    if event=='call' and frame.f_code is _bsl_tree_number.__code__:
                        conversions.append(frame.f_locals['value'])
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                for name,value in expected.items():
                    with self.subTest(name=name):
                        self.assertEqual(observed[name],value)
                        self.assertIs(type(observed[name]),int)
                        self.assertEqual(vm.variables[name],D(value))
                        self.assertIs(type(vm.variables[name]),D)
                for name in ('direct','mixed','boolmatch','numbermatch'):
                    self.assertIs(vm.variables[name],True)
                with self.subTest(name='native reads do not box'):
                    self.assertEqual(conversions,[])
                tree=vm.variables['t'];a,b,c=(vm.variables[key] for key in ('a','b','c'))
                for name,fn,value in (
                    ('host local',lambda:tree.rows.total('N'),D(wide)),
                    ('host recursive',lambda:tree.rows.total('N',True),D(wide+1)),
                    ('host find',lambda:tree.rows.find(D(wide),'N'),a),
                    ('host findrows',lambda:tree.rows.find_rows(BSLStructure('N',D(wide))).get(0),a),
                    ('host integer find',lambda:tree.rows.find(wide,'N'),a),
                    ('host integer findrows',lambda:tree.rows.find_rows(BSLStructure('N',wide)).get(0),a)):
                    with self.subTest(name=name):
                        result=fn()
                        if type(value) is D:
                            self.assertIs(type(result),D)
                            self.assertEqual(result,value)
                        else:self.assertIs(result,value)

    def test_native_tree_search_mixed_number_and_boolean_domains(self):
        from yadinassi.collections.structures import BSLStructure
        vm=Interpreter();self.addCleanup(vm.close)
        vm.execute("""
        T=New ValueTree; T.Columns.Add("N");
        A=T.Rows.Add(); A.N=True;
        B=T.Rows.Add(); B.N=1;
        C=T.Rows.Add(); C.N=1.00;
        D=T.Rows.Add(); D.N=0.25;
        R=T.Rows.FindRows(New Structure("N",1.0)).Count();
        Q=T.Rows.Find(1,"N")=B;
        P=T.Rows.Find(True,"N")=A;
        Total=T.Rows.Total("N");
        """)
        self.assertEqual(vm.variables['r'],D(2))
        self.assertIs(vm.variables['q'],True)
        self.assertIs(vm.variables['p'],True)
        self.assertEqual(vm.variables['total'],D('2.25'))
        tree=vm.variables['t']
        self.assertEqual(tree.rows.total('N').as_tuple(),D('2.25').as_tuple())
        self.assertEqual(tree.rows.find_rows(BSLStructure('N',D(1))).items,
                         [vm.variables['b'],vm.variables['c']])
        self.assertIs(tree.rows.find(True,'N'),vm.variables['a'])
