import unittest
from decimal import Decimal as D
from yadinassi.collections.plain_value_table_runtime import BSLValueTable, _index
from yadinassi.collections.structures import BSLStructure
from yadinassi.collections.plain_table_storage import scalar_equal
from yadinassi.collections.value_table_group import _sum, _scalar_key


class PlainTableIntegerValuesTests(unittest.TestCase):
    def test_compiled_table_native_cells_and_later_bsl_access(self):
        from yadinassi import Interpreter
        from yadinassi.types.values import BSLType
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('T=New ValueTable;T.Columns.Add("N");'
                          'For i=0 To 2 Do Row=T.Add();Row.N=i+1;EndDo;'
                          'R=0;For i=0 To 2 Do R=R+T[i][0]+T.Get(i).Get(0);EndDo;'
                          'FastTotal=T.Total("N");')
        vm.execute_prepared(plan)
        table = vm.variables['t']
        self.assertEqual(vm.variables['r'], D(12))
        self.assertEqual(vm.variables['fasttotal'], D(6))
        self.assertIs(type(vm.variables['r']), D)
        self.assertIs(type(list.__getitem__(table.get(0), 0)), int)
        vm.execute('K=TypeOf(T[0][0]); S=T.Total("N");'
                   'For Each Cell In T[0] Do V=Cell;EndDo;')
        self.assertIs(vm.variables['k'], BSLType.NUMBER)
        self.assertEqual(vm.variables['s'], D(6))
        self.assertEqual(vm.variables['v'], D(1))
        self.assertIs(type(vm.variables['v']), D)

    def test_native_index_and_fractional_contract(self):
        self.assertEqual(_index(1, 3), 1)
        self.assertEqual(_index(D('1.9'), 3), 1)
        with self.assertRaises(TypeError): _index(True, 3)
        with self.assertRaises(IndexError): _index(-1, 3)
        table = BSLValueTable(); table.columns.add('N')
        row = table.add(); row.set_index(0, 7)
        self.assertEqual(table.get(0).get_index(0), 7)
        self.assertIs(type(row.get_member('N')), D)
        self.assertIs(type(row.get_index(0)), D)
        self.assertIs(type(list.__getitem__(row, 0)), int)

    def test_total_native_accumulator_public_decimal(self):
        table = BSLValueTable(); table.columns.add('N')
        for value in (2, 3, True, '4', None): table.add().set_member('N', value)
        result = table.total('N')
        self.assertIs(type(result), D); self.assertEqual(result, 5)
        table.add().set_member('N', D('0.5'))
        self.assertEqual(table.total('N'), D('5.5'))

    def test_iteration_snapshot_and_unload_do_not_export_python_int(self):
        from yadinassi.formats.storage.value_storage import BSLValueStorage
        table = BSLValueTable(); column = table.columns.add('N')
        row = table.add(); row.set(0, 7)
        for value in (next(iter(row)), row.cells[column], table.unload_column('N').items[0]):
            self.assertIs(type(value), D)
            self.assertEqual(value, 7)
        restored = BSLValueStorage(table).get()
        self.assertIs(type(restored.get(0).get(0)), D)
        self.assertEqual(restored.get(0).get(0), 7)

    def test_bsl_unload_column_resolves_each_column_once(self):
        import sys
        from contextlib import closing
        from yadinassi import Interpreter
        from yadinassi.collections.plain_table_storage import Schema

        wide=2**128-1  # Local unbounded integer lane, not a native precision claim.
        setup=f"""
        T=New ValueTable; C=T.Columns.Add("N"); T.Columns.Add("Payload");
        For I=0 To 127 Do R=T.Add(); R.N=I+{wide}; EndDo;
        """
        source = """
        A=T.UnloadColumn("n"); B=T.ВыгрузитьКолонку(0); H=T.UnloadColumn(C);
        N=A.Count()+B.Count()+H.Count();
        """
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.execute(setup)
                plan=vm.prepare(source)
                lookups=[]
                def capture(frame,event,result):
                    if event=='call' and frame.f_code is Schema.offset.__code__:
                        lookups.append(frame.f_locals['name'])
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                self.assertEqual(vm.variables['n'],D(384))
                for name in ('a','b','h'):
                    values=vm.variables[name].items
                    self.assertEqual(values,[wide+i for i in range(128)])
                    self.assertTrue(all(type(value) is int for value in values))
                self.assertEqual(lookups,['N']*3)

    def test_unload_preserves_cell_aliases_and_invalid_row_errors(self):
        from contextlib import closing
        from yadinassi import Interpreter, BSLError
        from yadinassi.collections.plain_table_storage import Schema, StorageError

        with closing(Interpreter()) as vm:
            vm.execute('T=New ValueTable; C=T.Columns.Add("N"); R=T.Add(); '
                       'R.N=New Array; R.N.Add("old"); A=T.UnloadColumn(C); '
                       'A.Get(0).Add("new"); A.Delete(0);')
            table,row=vm.variables['t'],vm.variables['r']
            self.assertEqual(vm.variables['a'].items,[])
            self.assertEqual(list(row.get_member('N').items),['old','new'])
            self.assertIs(table.unload_column('N').items[0],row.get_member('N'))
            for attribute,replacement,error in (('table',object(),ValueError),
                                                ('_deleted',True,StorageError),
                                                ('schema',Schema(),StorageError)):
                original=getattr(row,attribute)
                with self.subTest(attribute=attribute):
                    setattr(row,attribute,replacement)
                    try:
                        with self.assertRaises(error):table.unload_column('N')
                        with self.assertRaises(BSLError):vm.execute('T.UnloadColumn("N");')
                    finally:
                        setattr(row,attribute,original)
            vm.execute('T.Delete(R);')
            self.assertEqual(vm.execute('T.UnloadColumn("N")').items,[])
            with self.assertRaises(BSLError):vm.execute('T.UnloadColumn("Missing");')

    def test_search_numeric_domain_and_mutation(self):
        table = BSLValueTable(); table.columns.add('N')
        for value in (True, 1, D(1), 2): table.add().set_member('N', value)
        for indexed in (False, True):
            if indexed: table.indexes.add('N')
            for key in (1, D(1)):
                self.assertEqual(table.find_rows(BSLStructure('N', key)).items, table.rows[1:3])
            self.assertEqual(table.find_rows(BSLStructure('N', True)).items, table.rows[:1])
        table.rows[1].set_index(0, 2)
        self.assertEqual(table.find_rows(BSLStructure('N', D(1))).items, table.rows[2:3])
        # Editing an indexed key re-inserts the row after an existing match.
        first, second = table.find_rows(BSLStructure('N', D(2))).items
        self.assertIs(first, table.rows[3])
        self.assertIs(second, table.rows[1])
        table.indexes.clear()
        first, second = table.find_rows(BSLStructure('N', D(2))).items
        self.assertIs(first, table.rows[1])
        self.assertIs(second, table.rows[3])

    def test_bsl_table_search_and_index_tokens_do_not_create_scalar_type_generators(self):
        import sys
        from contextlib import closing
        from yadinassi import Interpreter
        from yadinassi.collections.plain_table_search import token

        setup = """
        T=New ValueTable; T.Columns.Add("N"); T.Columns.Add("Name");
        For I=0 To 127 Do R=T.Add(); R.N=I; R.Name="int"; EndDo;
        R=T.Add(); R.N=127.0; R.Name="decimal";
        R=T.Add(); R.N=True; R.Name="boolean";
        R=T.Add(); R.N="127"; R.Name="text";
        """
        search = """
        Miss=T.Find(-1,"N");
        First=T.Find(127.0,"N").Name;
        Matches=T.FindRows(New Structure("N",127)); Counted=Matches.Count();
        T.Indexes.Add("N");
        Indexed=T.НайтиСтроки(New Structure("N",127.0)); IndexCount=Indexed.Count();
        BoolCount=T.FindRows(New Structure("N",True)).Count();
        TextCount=T.FindRows(New Structure("N","127")).Count();
        """
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.execute(setup)
                plan=vm.prepare(search)
                counts={'scalar_equal':0,'token':0}
                def capture(frame,event,result):
                    if event=='call' and frame.f_code.co_name=='<genexpr>' and frame.f_back:
                        caller=frame.f_back.f_code
                        if caller is scalar_equal.__code__:counts['scalar_equal']+=1
                        elif caller is token.__code__:counts['token']+=1
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                values=vm.variables
                self.assertIsNone(values['miss'])
                self.assertEqual(values['first'],'int')
                self.assertEqual((values['counted'],values['indexcount'],values['boolcount'],values['textcount']),
                                 (D(2),D(2),D(1),D(1)))
                self.assertEqual([r.get_member('Name') for r in values['matches'].items],['int','decimal'])
                self.assertEqual([r.get_member('Name') for r in values['indexed'].items],['int','decimal'])
                self.assertEqual(counts,{'scalar_equal':0,'token':0})

    def test_group_numeric_helpers(self):
        self.assertEqual(_scalar_key(1), _scalar_key(D(1)))
        self.assertNotEqual(_scalar_key(True), _scalar_key(1))
        self.assertEqual(_sum([1, 2, 3]), D(6))
        self.assertEqual(_sum([1, D('0.25'), 2]), D('3.25'))
        self.assertIs(type(_sum([1, 2])), D)
        self.assertTrue(scalar_equal(1, D(1)))
        self.assertFalse(scalar_equal(True, D(1)))

    def test_native_integer_cells_across_bsl_read_protocols(self):
        from yadinassi import Interpreter
        from contextlib import closing
        import sys
        # Project-local Python integer lane, not a claim of 1C precision.
        wide=2**128-1
        source=f"""
        Procedure Inc(X)
            X=X+1;
        EndProcedure
        T=New ValueTable; T.Columns.Add("N"); Row=T.Add(); Row.N={wide};
        Dot=Row.N+1; Named=Row["n"]+1; Indexed=Row[0]+1;
        Get=Row.Get(0)+1; Ru=Row.Получить(0)+1;
        Unload=T.UnloadColumn("N").Get(0)+1;
        Total=T.Итог("N")+1;
        For Each Cell In Row Do Iterated=Cell+1; EndDo;
        Inc(Row.N); ByRef=Row.N; Row.N={wide}; Inc(Row[0]); PosRef=Row.N;
        """
        for extensions in (False,True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare(source); observed={}
                def capture(frame,event,result):
                    if event=='return' and frame.f_code.co_name=='naked_module' and type(result) is dict:
                        observed.update(result)
                previous=sys.getprofile(); sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                for name in ('dot','named','indexed','get','ru','unload','total','iterated','byref','posref'):
                    with self.subTest(name=name):
                        self.assertEqual(observed[name],wide+1)
                        self.assertIs(type(observed[name]),int)
                        self.assertEqual(vm.variables[name],D(wide+1))
                row=vm.variables['row']; table=vm.variables['t']
                for value in (row.get_member('N'), row.get_index(0), row.get(0),
                              next(iter(row)), table.total('N'), table.unload_column('N').get(0)):
                    self.assertIs(type(value),D)
                    self.assertEqual(value, D(wide+1))

    def test_native_integer_reads_preserve_decimal_and_bool_controls(self):
        from yadinassi import Interpreter
        vm=Interpreter(); self.addCleanup(vm.close)
        vm.execute("""
            Т=Новый ТаблицаЗначений; Т.Колонки.Добавить("N");
            Стр=Т.Добавить(); Стр.N=Истина; BoolValue=Стр.N;
            Стр=Т.Добавить(); Стр.N=1.25; Fraction=Стр.Получить(0)+0.25;
            Стр=Т.Добавить(); Стр.N=2; Sum=Т.Итог("N");
            Typed=New ValueTable;
            Typed.Columns.Add("N", New TypeDescription("Number", New NumberQualifiers(6,2)));
            Row=Typed.Add(); Row.N=1.234; Adjusted=Row.N;
        """)
        self.assertIs(vm.variables['boolvalue'],True)
        self.assertEqual(vm.variables['fraction'],D('1.50'))
        self.assertEqual(vm.variables['sum'],D('3.25'))
        self.assertEqual(vm.variables['adjusted'],D('1.23'))

    def test_source_startup_native_integer_table_reads(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        wide=2**128-1
        source=f"""Procedure OnStart()
        T=New ValueTable; T.Columns.Add("N"); Row=T.Add(); Row.N={wide};
        Message(Row.N+1={wide+1});
        Message(Row["N"]+1={wide+1});
        Message(Row[0]+1={wide+1});
        Message(Row.Get(0)+1={wide+1});
        Message(T.UnloadColumn("N").Get(0)+1={wide+1});
        Message(T.Total("N")+1={wide+1});
        For Each Cell In Row Do Message(Cell+1={wide+1}); EndDo;
        EndProcedure""".encode()
        output=[]
        app=SourceApplication(package(code=source),output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['Да']*7)
