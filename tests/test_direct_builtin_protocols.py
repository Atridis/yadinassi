"""Check the emitted Python protocol as well as the BSL result."""
from contextlib import closing
import unittest

from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_emitter import compile_module, compile_owned
from yadinassi.syntax.parser import parse


class NativeBuiltinProtocolsTests(unittest.TestCase):
    def test_detached_classes_do_not_require_a_fetch_on_every_new(self):
        code = 'W = New JSONWriter; N = New NumberQualifiers(8,2);'
        with closing(Interpreter()) as vm, closing(Interpreter(allow_extensions=True)) as extended:
            for plan in (vm.prepare(code)._plan, extended.prepare(code)._plan,
                         compile_module(vm, parse(code), (), code, 'fragment.bsl', fragment=True)):
                generated = plan.generated_source
                self.assertIn('= _New_BSLJSONWriter()', generated)
                self.assertIn('= _New_BSLNumberQualifiers(8, 2)', generated)
                self.assertNotIn('resolve_service', generated)
        code = 'Function Demo() Export T = New ValueTable; Return T; EndFunction'
        plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                             source_dispatch=True, source_scopes=True, exports=True)
        self.assertIn('t = _New_BSLValueTable()', plan.generated_source)

    def test_source_codecs_call_classes_but_still_admit_the_resource(self):
        code = ('Function Demo() Export W=New JSONWriter; R=New XMLReader; '
                'Q=New Query("SELECT 1"); Return W; EndFunction')
        plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                             source_dispatch=True, source_scopes=True, exports=True)
        source = plan.generated_source
        self.assertIn('_New_BSLJSONWriter(_source_context=_BeforeSourceJSON(_C))', source)
        self.assertIn('_New_BSLXMLReader(_source_context=_BeforeSourceXML(_C))', source)
        self.assertIn("_New_SourceConstantQuery(_C.vm, _C.app, 'SELECT 1')", source)
        self.assertNotIn('resolve_service', source)

    def test_managed_entries_choose_their_own_class_and_lifetime(self):
        query = 'Function Demo() Export Q=New Query("SELECT 1"); Return Q; EndFunction'
        cases = (
            ('before_write', '_New_ReferenceQuery(', 'boundary=_C'),
            ('posting', '_New_BSLQuery(', '_posting=_C'),
        )
        for owner, constructor, context in cases:
            with self.subTest(owner=owner):
                plan = compile_owned(parse(query), source_text=query, source_name='source.bsl',
                                     constructor_owner=owner, exports=True)
                self.assertIn(constructor, plan.generated_source)
                self.assertIn(context, plan.generated_source)
                self.assertNotIn('resolve_service', plan.generated_source)
        source = ('Function Demo() Export L=New ValueList; D=New TypeDescription("String"); '
                  'A=New FormAttribute("Name", D); Return A; EndFunction')
        plan = compile_owned(parse(source), source_text=source, source_name='form.bsl',
                             constructor_owner='form', exports=True)
        for constructor in ('_New_BSLValueList', '_New_BSLTypeDescription', '_New_BSLFormAttribute'):
            self.assertIn(constructor + '(', plan.generated_source)
        self.assertNotIn('resolve_service', plan.generated_source)

    def test_array_map_and_structure_use_their_bracket_protocol(self):
        code = '''
            A=New Array; A.Add(7); A.Add(9); A[0]=5; First=A[0];
            Fraction=A[0.5]; Failed=False;
            Try R=A[-1]; Except Failed=True; EndTry;
            M=New Map; M.Insert(1,8); Found=M[1]; Missing=M["absent"];
            S=New Structure("Value",6); S.Insert("Other",0); Out=S.Value;
        '''
        with closing(Interpreter()) as vm:
            plan = vm.prepare(code)
            generated = plan._plan.generated_source
            for direct in ('a[0] = 5', 'first = a[0]', 'fraction = a[', "found = m[1]", "out = s['Value']"):
                self.assertIn(direct, generated)
            vm.execute_prepared(plan)
            self.assertEqual(tuple(vm.variables[k] for k in
                            ('first', 'fraction', 'failed', 'found', 'missing', 'out')),
                            (5, 5, True, 8, None, 6))

    def test_table_rows_and_list_items_use_the_returned_object(self):
        with closing(Interpreter()) as vm:
            plan = vm.prepare('T=New ValueTable; T.Columns.Add("Name"); Row=T.Add(); '
                              'Row.Name="new"; Result=Row.Name; '
                              'L=New ValueList; I=L.Add(7); N=I.Value;')
            generated = plan._plan.generated_source
            self.assertIn("result = row['Name']", generated)
            self.assertIn("n = i['Value']", generated)
            vm.execute_prepared(plan)
            self.assertEqual((vm.variables['result'], vm.variables['n']), ('new', 7))

    def test_fixed_array_uses_the_class_and_snapshots_nested_arrays(self):
        with closing(Interpreter()) as vm:
            plan = vm.prepare('Inner=New Array; Inner.Add(1); A=New Array; A.Add(Inner); '
                              'F=New FixedArray(A); Inner[0]=9; R=F[0][0];')
            self.assertIn('f = _New_BSLFixedArray(a, _direct=True)', plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual(vm.variables['r'], 1)

    def test_user_message_calls_class_with_host_sink_argument(self):
        published = []
        with closing(Interpreter(user_message_sink=published.append)) as vm:
            plan = vm.prepare('M=New UserMessage; M.Text="host"; M.Message();')
            self.assertIn('m = _New_BSLUserMessage(_CheckedMessageContext(_C))',
                          plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual([notice.text for notice in published], ['host'])
