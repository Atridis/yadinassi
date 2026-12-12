import ast
import unittest
from decimal import Decimal as D
from yadinassi import Interpreter


def native_field_accesses(source, key):
    return [type(node.ctx) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
            and node.slice.value == key]


class LocalFieldsTests(unittest.TestCase):
    def test_local_value_function_has_no_operator_dispatch_or_per_iteration_check(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('Function Step(Val x) Return x+2;EndFunction '
                          'R=0;For I=1 To 4 Do R=R+Step(I);EndDo;R;')
        loop = next(n for n in ast.walk(ast.parse(plan._plan.generated_source)) if isinstance(n, ast.While))
        source = ast.unparse(loop)
        self.assertNotIn('_native_add', source)
        self.assertNotIn('_concatenate', source)
        self.assertNotIn('_context._check', source)
        self.assertEqual(vm.execute_prepared(plan), D(18))

    def test_unresolved_addition_follows_runtime_left_type(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('R=Left+Right;')
        # Native numbers.out observes string-left addition with a number.
        for left, right, expected in (('value: ', D(2), 'value: 2'),
                                       (D(40), D(2), D(42)),
                                       ('\ud83d', '\ude00', '😀')):
            with self.subTest(left=repr(left)):
                vm.variables.update(left=left, right=right)
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'], expected)
        self.assertNotIn('_context._check', plan._plan.generated_source)

    def test_prepared_command_reads_prior_bsl_values_without_wrapping_its_own_counter(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('R=Input+Suffix; N=0; For I=1 To 3 Do N=N+I; EndDo;')
        vm.execute('Input="value: "; Suffix=2;')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], 'value: 2')
        vm.execute('Input=40; Suffix=2;')
        vm.execute_prepared(plan)
        self.assertEqual((vm.variables['r'], vm.variables['n']), (42, 6))
        code = plan._plan.generated_source
        self.assertEqual(code.count('_ExtensionAdd('), 1)
        self.assertIn('n = n + i', code)

    def test_field_loop_uses_range_and_native_add_together(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('S=New Structure("Value",0);R=0;'
                          'For I=0 To 63 Do S.Value=I;R=R+S.Value;EndDo;R;')
        generated = plan._plan.generated_source
        loop = next(n for n in ast.walk(ast.parse(generated)) if isinstance(n, ast.While))
        self.assertEqual(ast.unparse(loop.test), 'i <= 63')
        accesses = [n.ctx for n in ast.walk(loop) if isinstance(n, ast.Subscript)
                    and isinstance(n.slice, ast.Constant) and n.slice.value == 'Value']
        self.assertCountEqual([type(ctx) for ctx in accesses], [ast.Load, ast.Store])
        self.assertTrue(any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)
                            for n in ast.walk(loop)))
        self.assertNotIn('_context._check', ast.unparse(loop))
        self.assertNotIn('_structure_get_known', generated)
        self.assertIn("s['Value'] = i", ast.unparse(loop))
        self.assertIn("r = r + s['Value']", ast.unparse(loop))
        self.assertNotIn('_PropertyReceiver', generated)
        self.assertNotIn('_context.get_member', generated)
        self.assertNotIn('resolve_set_member', generated)
        self.assertNotIn('_dynamic_depth', generated)
        self.assertEqual(vm.execute_prepared(plan), D(2016))

    def prepare(self, source, configure=None):
        vm=Interpreter(allow_extensions=configure is not None);self.addCleanup(vm.close)
        if configure:configure(vm)
        plan=vm.prepare(source)
        return vm,plan,plan._plan.generated_source

    def test_structure_fields_and_numeric_ops_are_direct_in_arbitrary_loop(self):
        vm,plan,source=self.prepare('Bag=New Structure("Amount,Title",0,"a");For Tick=1 To 7 Do Bag.Amount=Bag.Amount+Tick*2;EndDo;R=Bag.Amount;Text=Bag.Title+"b";')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'],D(56));self.assertEqual(vm.variables['text'],'ab')
        self.assertNotIn('resolve_set_member',source)
        self.assertNotIn("_context.get_member",source)
        self.assertCountEqual(native_field_accesses(source, 'Amount'), [ast.Store, ast.Load, ast.Load])
        self.assertEqual(native_field_accesses(source, 'Title'), [ast.Load])
        self.assertNotIn('_structure_get_known', source)
        loop=next(n for n in ast.walk(ast.parse(source)) if isinstance(n,(ast.For,ast.While)))
        self.assertNotIn('_publish_module',ast.unparse(loop))
        self.assertNotIn('_reload_module',ast.unparse(loop))
        self.assertTrue(any(isinstance(n,ast.BinOp) and isinstance(n.op,ast.Add) for n in ast.walk(loop)))

    def test_alias_and_nested_fields_retain_types(self):
        vm,plan,source=self.prepare('Child=New Structure("N",3);S=New Structure("Child",Child);Alias=S;Alias.Child.N=Alias.Child.N+2;R=S.Child.N;')
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],D(5))
        self.assertNotIn('_context.get_member',source)

    def test_detached_constructors_share_direct_field_access(self):
        cases = (
            ('File("file.txt")', 'Name'),
            ('JSONWriterSettings(, "  ")', 'СимволыОтступа'),
            ('NumberQualifiers(8, 2)', 'Digits'),
            ('StringQualifiers(10)', 'Length'),
            ('BinaryDataQualifiers', 'Length'),
            ('DateQualifiers', 'DateFractions'),
            ('TypeDescription("Number")', 'NumberQualifiers'),
            ('ValueTable', 'Columns'),
            ('FixedStructure("F",7)', 'f'),
            ('FixedStructure(New Structure("F",7))', 'F'),
        )
        for constructor, field in cases:
            with self.subTest(constructor=constructor):
                vm, plan, code = self.prepare(f'S=New {constructor}; R=S.{field};')
                self.assertNotIn('_PropertyReceiver', code)
                self.assertIn(f"r = s[{field!r}]", code)
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'], vm.variables['s'].get_member(field))
        for constructor, field, value in (
            ('HTTPRequest("/old")', 'ResourceAddress', '"/new"'),
            ('JSONSerializerSettings', 'SerializeArraysAsObjects', 'True'),
        ):
            with self.subTest(constructor=constructor):
                vm, plan, code = self.prepare(f'S=New {constructor}; S.{field}={value}; R=S.{field};')
                self.assertNotIn('_PropertyReceiver', code)
                self.assertIn(f"s[{field!r}] =", code)
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'], '/new' if constructor.startswith('HTTP') else True)

    def test_field_capture_and_unknown_receivers_keep_separate_semantics(self):
        vm, plan, code = self.prepare('''
            Var Bag, Original;
            Function Change()
                Bag = New Structure("V", 2);
                Return 7;
            EndFunction
            Bag = New Structure("V", 1);
            Original = Bag;
            Bag.V = Change();
            Result = Original.V * 100 + Bag.V;
        ''')
        self.assertIn('= bag\n', code)
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['result'], 702)
        vm.execute('M = New Map; M.Insert("V", 1);')
        self.assertEqual(vm.execute('M["V"]'), 1)
        with self.assertRaisesRegex(Exception, 'Поле объекта не обнаружено'):
            vm.execute('M.V')

    def test_unknown_call_kills_old_facts_but_fresh_structure_recovers(self):
        def configure(vm):
            def mutate():vm.variables['s']['N']='changed'
            vm.register_function('Mutate',mutate)
        vm,plan,source=self.prepare('S=New Structure("N",1);Before=S.N+1;Mutate();After=S.N+"2";Fresh=New Structure("N",7);R=Fresh.N+1;',configure)
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['before'],D(2))
        self.assertEqual(vm.variables['after'],'changed2');self.assertEqual(vm.variables['r'],D(8))
        self.assertEqual(native_field_accesses(source, 'N'), [ast.Load] * 3)
        self.assertNotIn('_structure_get_known', source)

    def test_loop_alias_changes_do_not_leave_false_numeric_facts(self):
        vm,plan,_=self.prepare('S=New Structure("N",1);T=New Structure("N",1);For I=1 To 2 Do S=T;EndDo;T.N="x";R=S.N;')
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],'x')

    def test_loop_field_type_changes_are_not_specialized_from_first_iteration(self):
        vm,plan,source=self.prepare(
            'S=New Structure("N,M",1,10); Z=0; '
            'For I=1 To 2 Do R=S.n+2; Z=Z+S.M; '
            'If I=1 Then First=R; S.N="x"; EndIf; EndDo;')
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['first'],D(3))
        self.assertEqual(vm.variables['r'],'x2')
        self.assertEqual(vm.variables['z'],D(20))
        loop = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.While))
        translated = ast.unparse(loop)
        self.assertIn("r = _ExtensionAdd(_PropertyReceiver(_C, s)['n'], 2)", translated)
        self.assertIn("z = z + _PropertyReceiver(_C, s)['M']", translated)
        self.assertNotIn('_context._check', translated)

    def test_string_field_change_is_visible_in_while_condition_and_each_body(self):
        for code in (
            'I=0; While S.N+2<> "x2" Do I=I+1; S.N="x"; EndDo; R=I;',
            'A=New Array; A.Add(1); A.Add(2); R=0; '
            'For Each I In A Do R=S.N+2; S.N="x"; EndDo;',
        ):
            with self.subTest(code=code):
                vm,plan,_=self.prepare('S=New Structure("N",1); '+code)
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['r'], D(1) if code.startswith('I=') else 'x2')

    def test_dynamic_operand_keeps_owner_revocation_boundary(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        vm,plan,_=self.prepare('S=New Structure("N",1);S.N=CloseOwner();After=1;',lambda vm:vm.register_function('CloseOwner',lambda:vm.close() or D(2)))
        with self.assertRaises(BoundaryViolation):vm.execute_prepared(plan)
        self.assertNotIn('after',vm.variables)

    def test_missing_fields_casefold_and_dynamic_concat(self):
        vm,plan,_=self.prepare('S=New Structure("MiXeD",2);S.mixed=S.MIXED+1;R=S.Mixed;')
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],D(3))
        with self.assertRaisesRegex(Exception,'Свойство структуры не найдено'):
            vm.execute('S=New Structure("N",1);R=S.Missing;')

    def test_known_string_number_uses_concat_not_native_add(self):
        vm,plan,source=self.prepare('S=New Structure("Text,N","x",2);R=S.Text+S.N;')
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],'x2')
        call, = [n for n in ast.walk(ast.parse(source))
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == '_String']
        self.assertTrue(all(isinstance(arg, ast.Subscript) for arg in call.args))
        self.assertEqual([arg.slice.value for arg in call.args], ['Text', 'N'])
        self.assertNotIn('_native_add',source)

    def test_text_field_addition_does_not_change_numeric_or_mutable_field_paths(self):
        vm, plan, generated = self.prepare(
            'S=New Structure(" N, Text, tEXT ", 2, 0, "x"); '
            'Alias=S; Text=Alias.Text+S.N; '
            'Num=S.N+3; Alias.Text=5; After=S.Text+2;'
        )
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['text'], 'x2')
        self.assertEqual(vm.variables['num'], D(5))
        self.assertEqual(vm.variables['after'], D(7))
        self.assertEqual(generated.count('_String('), 1)

    def test_text_field_knowledge_does_not_survive_a_call_or_loop(self):
        def configure(vm):
            vm.register_function('Mutate', lambda: vm.variables['s'].__setitem__('N', 3))

        vm, plan, generated = self.prepare(
            'S=New Structure("N","x"); Mutate(); After=S.N+2; '
            'T=New Structure("N","x"); '
            'For I=1 To 2 Do T.N=I; Tally=T.N+2; EndDo;', configure
        )
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['after'], D(5))
        self.assertEqual(vm.variables['tally'], D(4))
        self.assertNotIn('_String(', generated)

        def configure_rhs(vm):
            def mutate():
                vm.variables['s']['N'] = 3
                return D(2)
            vm.register_function('Mutate', mutate)

        vm, plan, generated = self.prepare(
            'S=New Structure("N","x"); Before=S.N+Mutate(); After=S.N+2;',
            configure_rhs,
        )
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['before'], 'x2')
        self.assertEqual(vm.variables['after'], D(5))
        self.assertEqual(generated.count('_String('), 1)

    def test_scalar_facts_recover_after_opaque_call(self):
        vm,plan,source=self.prepare('Host();A=3;B=4;R=A+B;',lambda vm:vm.register_function('Host',lambda:None))
        vm.execute_prepared(plan);self.assertEqual(vm.variables['r'],D(7))
        self.assertNotIn('_native_add',source)
