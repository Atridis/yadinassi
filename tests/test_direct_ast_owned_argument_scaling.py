"""Each nested actual is lowered once, for native and owning-host selections."""
import unittest
from unittest.mock import patch
from yadinassi.execution.codegen.direct_emitter import Emit,compile_owned
from yadinassi.syntax.parser import parse
from yadinassi.syntax import ast

class OwnedArgumentScalingTests(unittest.TestCase):
    def test_nested_actuals_lower_once_in_both_profiles(self):
        for source_scopes in (False,True):
            sizes=[]
            for depth in (2,4,8,16):
                hits=[];original=Emit.expr
                def observed(emitter,node,*args,**kwargs):
                    if type(node) is ast.Call and type(node.callee) is ast.Name and node.callee.name=='Leaf':hits.append(1)
                    return original(emitter,node,*args,**kwargs)
                text='R='+'A.F('*depth+'Leaf()'+')'*depth+';'
                with patch.object(Emit,'expr',observed):
                    plan=compile_owned(parse(text),source_text=text,source_name='<scaling>',source_scopes=source_scopes,source_dispatch=source_scopes)
                self.assertEqual(len(hits),1,(source_scopes,depth))
                sizes.append(len(plan.generated_source))
            self.assertLess(sizes[-1],sizes[0]*10)

    def test_nested_omitted_source_actuals_lower_once(self):
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        from test_configuration_source_runtime import source
        from test_python_direct_source import common_module

        hits = []
        original = Emit.expr

        def observed(emitter, node, *args, **kwargs):
            if type(node) is ast.Call and type(node.callee) is ast.Name and node.callee.name == 'Leaf':
                hits.append(node)
            return original(emitter, node, *args, **kwargs)

        for depth in (2, 4, 8, 16):
            with self.subTest(depth=depth):
                hits.clear()
                expression = 'Helpers.F(,' * depth + 'Leaf()' + ')' * depth
                code = (
                    f'Procedure OnStart() Message({expression}); EndProcedure\n'
                    'Function Leaf() Message("leaf"); Return 42; EndFunction'
                )
                helper = b'Function F(Val A=1, Val B=0) Export Return A+B; EndFunction'
                output = []
                app = SourceApplication(source(code.encode(), common_module(helper)), output=output.append)
                with patch.object(Emit, 'expr', observed):
                    try:
                        self.assertTrue(app.start())
                    finally:
                        app.close()
                self.assertEqual(len(hits), 1)
                self.assertEqual(output, ['leaf', str(42 + depth)])

    def test_unknown_omitted_operation_does_not_route_to_a_dispatcher(self):
        text = 'R=A.F(,Leaf());'
        for source_dispatch in (False, True):
            with self.subTest(source_dispatch=source_dispatch):
                plan = compile_owned(parse(text), source_text=text, source_name='<unknown-omission>',
                                     source_scopes=source_dispatch, source_dispatch=source_dispatch)
                self.assertIn('_InvalidOmissions()', plan.generated_source)
                self.assertNotIn('resolve_source_member', plan.generated_source)
                self.assertNotIn('Leaf', plan.generated_source)

    def test_native_selected_callable_skips_host_protocol_and_preserves_arity_effects(self):
        from decimal import Decimal
        from yadinassi.execution.codegen.direct_boundaries import BoundaryContext
        from yadinassi.types.values import HostFunction
        for source_scopes in (False,True):
            effects=[]
            context=BoundaryContext(services={'touch':HostFunction('Touch',lambda x:effects.append(x) or x)})
            text='A=New Array;A.Add(0);R=A.Get(A.Get(Touch(0)));Try A.Add(Touch(1),Touch(2));Except Caught=True;EndTry;'
            plan=compile_owned(parse(text),source_text=text,source_name='<native-selection>',source_scopes=source_scopes,source_dispatch=source_scopes)
            state=plan.run({},context=context)
            self.assertEqual(state['r'],0);self.assertEqual(list.copy(state['a']),[0]);self.assertTrue(state['caught'])
            self.assertEqual(effects,[Decimal(0),Decimal(1),Decimal(2)])
