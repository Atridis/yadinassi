"""Measured object copy semantics and explicitly local fail-closed guards."""
import unittest
from decimal import Decimal
from contextlib import closing
from yadinassi import Interpreter, BSLError
from yadinassi.types.values import BSLArray
from yadinassi.collections.structures import BSLStructure

class ObjectContextTransferTests(unittest.TestCase):
    def setUp(self):
        self.messages=[]; self.vm=Interpreter(self.messages.append, allow_extensions=True)

    def test_per_occurrence_copy_and_independent_packet_roots(self):
        child=BSLArray();child.add(Decimal(1));root=BSLStructure('Left,Right',child,child)
        a,b=self.vm._copy_context_packet([root,root])
        self.assertIsNot(a,b);self.assertIsNot(a,root)
        self.assertIsNot(a.get('Left'),a.get('Right'))
        a.get('Left').set(Decimal(0),Decimal(9))
        self.assertEqual(a.get('Right').items,[Decimal(1)])
        self.assertEqual(b.get('Left').items,[Decimal(1)])
        self.assertEqual(child.items,[Decimal(1)])

    def test_standalone_native_array_copies_nested_occurrences_and_copyout(self):
        for prepared in (False, True):
            with self.subTest(prepared=prepared), closing(Interpreter()) as vm:
                vm.execute("Child=New Array;Child.Add(1);")
                vm.execute("Items=New Array;")
                vm.execute('Items.Add(New Structure("Left,Right",Child,Child));Original=Items;')
                vm.execute("""&AtServer
                    Function Change(A, Val B)
                        A[0].Left.Add(7); A[0].Right.Add(8); B.Add(12); Return A;
                    EndFunction""")
                source = 'Result=Change(Items,Items);'
                if prepared:
                    vm.execute_prepared(vm.prepare(source))
                else:
                    vm.execute(source)
                self.assertEqual(vm.execute('Original[0].Left.Count()'), 1)
                self.assertEqual(vm.execute('Child.Count()'), 1)
                self.assertEqual(vm.execute('Items.Count()'), 1)
                self.assertEqual(vm.execute('Items[0].Left[1]'), 7)
                self.assertEqual(vm.execute('Items[0].Right[1]'), 8)
                self.assertFalse(vm.execute('(Items[0].Left = Items[0].Right)'))
                self.assertFalse(vm.execute('(Items = Result)'))
                vm.execute('Items[0].Left.Add(9);')
                self.assertEqual(vm.execute('Result[0].Left.Count()'), 2)
                self.assertEqual(vm.execution_context, 'client')

    def test_standalone_native_array_uses_existing_input_packet_guards(self):
        cases = (
            ('Items.Add(Items);', 'циклических коллекций'),
            ('Items.Add(New Map);', 'поддерживает скаляры'),
            ('For I=1 To 10000 Do Items.Add(1);EndDo;', 'превышен предел размера'),
        )
        for setup, reason in cases:
            with self.subTest(setup=setup):
                output = []
                with closing(Interpreter(output.append)) as vm:
                    vm.execute('Items=New Array;')
                    vm.execute(setup)
                    vm.execute('&AtServer\nProcedure Receive(A) Message("entered");EndProcedure')
                    original = vm.variables['items']
                    count = vm.execute('Items.Count()')
                    with self.assertRaisesRegex(BSLError, reason):
                        vm.execute('Receive(Items);')
                    self.assertEqual(output, [])
                    self.assertIs(vm.variables['items'], original)
                    self.assertEqual(vm.execute('Items.Count()'), count)
                    self.assertEqual(vm.execution_context, 'client')

    def test_native_array_subclass_is_not_a_standalone_packet_array(self):
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray

        class HostArray(PlainArray):
            def __iter__(self):
                raise AssertionError('noncanonical array iteration must not run')

        output = []
        with closing(Interpreter(output.append)) as vm:
            vm.variables['items'] = HostArray()
            vm.execute('&AtServer\nProcedure Receive(A) Message("entered");EndProcedure')
            with self.assertRaisesRegex(BSLError, 'поддерживает скаляры'):
                vm.execute('Receive(Items);')
            self.assertEqual(output, [])
            self.assertEqual(vm.execution_context, 'client')

    def test_client_state_unchanged_during_server_body(self):
        seen=[]
        self.vm.register_function('Observe',lambda:seen.append(self.vm.variables['x'].get('N')))
        self.vm.execute('''
&AtServer
Procedure Change(P) P.N = 2; Observe(); EndProcedure
x = New Structure("N",1); old = x; Change(x);
''')
        self.assertEqual(seen,[Decimal(1)])
        self.assertEqual(self.vm.variables['x'].get('N'),Decimal(2))
        self.assertEqual(self.vm.variables['old'].get('N'),Decimal(1))

    def test_same_side_retains_existing_shared_reference_behavior(self):
        self.vm.execute('''
Procedure Change(Val P) P.N = 2; EndProcedure
x = New Structure("N",1); old = x; Change(x);
''')
        self.assertIs(self.vm.variables['x'],self.vm.variables['old'])
        self.assertEqual(self.vm.variables['x'].get('N'),Decimal(2))

    def test_scalar_named_val_late_expression_early_and_effect_once(self):
        self.vm.execute('''
&AtServer
Function Capture(Val Named, Val Expression, Val Token) Return Named*100+Expression; EndFunction
Function Identity(Val X) Return X; EndFunction
Function Effect(X, Calls) Calls=Calls+1; X=9; Return 0; EndFunction
x=1; calls=0; result=Capture(x,Identity(x),Effect(x,calls));
''')
        self.assertEqual(self.vm.variables['result'],Decimal(901))
        self.assertEqual(self.vm.variables['calls'],Decimal(1))

    def test_named_forwarding_copies_objects_without_aliasing_client(self):
        self.vm.execute('''
&AtServer
Procedure Server(P) P.N=2; EndProcedure
Procedure Forward(P) Server(P); EndProcedure
x=New Structure("N",1); old=x; Forward(x);
''')
        self.assertEqual(self.vm.variables['x'].get('N'),Decimal(2))
        self.assertEqual(self.vm.variables['old'].get('N'),Decimal(1))

    def test_forwarded_property_val_is_explicitly_outside_named_storage_slice(self):
        self.vm.execute('''
&AtServer
Function Server(Val P, Val Ignored) Message("entered"); Return P; EndFunction
Function Later(Val N) Message("actual"); Return N; EndFunction
Procedure Forward(P) Message(Server(P, Later(0))); EndProcedure
Procedure ForwardAgain(P) Forward(P); EndProcedure
Procedure ForwardExecute(P) Execute("Message(Server(P, Later(0)));"); EndProcedure
x=New Structure("N",1); a=New Array; a.Add(2);
''')
        for wrapper in ('Forward', 'ForwardAgain', 'ForwardExecute'):
            for actual in ('x.N', 'a[0]'):
                with self.subTest(wrapper=wrapper, actual=actual):
                    with self.assertRaisesRegex(BSLError, 'ссылок на свойства'):
                        self.vm.execute(f'{wrapper}({actual});')
                    self.assertEqual(self.messages, ['actual'])
                    self.messages.clear()
                    self.assertEqual(self.vm.execution_context, 'client')
        # A direct Val expression is already a value, not forwarded storage.
        self.assertEqual(self.vm.execute('Server(x.N, 0)'), Decimal(1))
        self.assertEqual(self.vm.execute('Server(a[0], 0)'), Decimal(2))

    def test_cycle_rejects_before_body_without_replacing_caller(self):
        self.vm.execute('''
&AtServer
Procedure Server(P) Message("entered"); EndProcedure
x=New Array; x.Add(x);
''')
        old=self.vm.variables['x']
        with self.assertRaisesRegex(BSLError,'циклических'):self.vm.execute('Server(x);')
        self.assertIs(self.vm.variables['x'],old);self.assertEqual(self.messages,[])
        self.assertEqual(self.vm.execution_context,'client')

    def test_unsupported_nested_leaf_rejects_before_body(self):
        # Ordinary interior Dates are supported; fractional and boundary Dates
        # remain outside the audited cross-context transfer envelope.
        for leaf in ('New Map','New FixedArray(New Array)','New FixedStructure',
                     'Date(2026,1,1)+0.0001', 'Date(1,1,1)', 'Date(9999,12,31,23,59,59)'):
            self.vm.execute(f'&AtServer\nProcedure Server(P) Message("entered"); EndProcedure\nx=New Structure("Leaf",{leaf});')
            old=self.vm.variables['x']
            with self.assertRaisesRegex(BSLError,'Межконтекстная передача'):self.vm.execute('Server(x);')
            self.assertIs(self.vm.variables['x'],old);self.assertEqual(self.messages,[])

    def test_all_outgoing_graphs_validate_before_any_caller_write(self):
        for bad in ('B=New Structure("Bad",New Map);','B=New Array; B.Add(B);','B=New Array(10001);'):
            self.vm.execute(f'&AtServer\nProcedure Server(A,B) A=New Structure("N",43); {bad} EndProcedure\nx=New Structure("N",1); y=New Structure("N",2);')
            x,y=self.vm.variables['x'],self.vm.variables['y']
            with self.assertRaises(BSLError):self.vm.execute('Server(x,y);')
            self.assertIs(self.vm.variables['x'],x);self.assertIs(self.vm.variables['y'],y)
            self.assertEqual(x.get('N'),Decimal(1));self.assertEqual(y.get('N'),Decimal(2))
            self.assertEqual(self.vm.execution_context,'client')

    def test_bad_result_prevents_valid_output_even_when_result_discarded(self):
        self.vm.execute('&AtServer\nFunction Server(P) P.N=2; Return New Structure("Bad",New Map); EndFunction\nx=New Structure("N",1);')
        old=self.vm.variables['x']
        with self.assertRaises(BSLError):self.vm.execute('Server(x);')
        self.assertIs(self.vm.variables['x'],old);self.assertEqual(old.get('N'),Decimal(1))

    def test_subclasses_are_not_serialized_through_host_hooks(self):
        class Trap(BSLArray):
            def __iter__(self):raise AssertionError('host hook')
        with self.assertRaises(TypeError):self.vm._copy_context_packet([Trap()])

    def test_resource_guards_bound_depth_and_shared_expansion(self):
        deep=BSLArray()
        for _ in range(65):p=BSLArray();p.add(deep);deep=p
        with self.assertRaisesRegex(ValueError,'предел'):self.vm._copy_context_packet([deep])
        shared=BSLArray();shared.add(Decimal(1))
        for _ in range(14):p=BSLArray();p.add(shared);p.add(shared);shared=p
        with self.assertRaisesRegex(ValueError,'предел'):self.vm._copy_context_packet([shared])
        self.assertEqual(self.vm._copy_context_packet([Decimal(1)]),[Decimal(1)])
