"""Binding a possible ByRef actual must not duplicate its expression tree."""
import unittest
from unittest.mock import patch

from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.execution.codegen.direct_emitter import Emit, compile_owned
from yadinassi.syntax import ast
from yadinassi.syntax.parser import parse

from test_configuration_source_runtime import source
from test_python_direct_source import common_module


class DirectEmitterArgumentScalingTests(unittest.TestCase):
    def test_nested_dynamic_actual_is_lowered_once_in_each_profile(self):
        original = Emit.expression
        for source_dispatch in (False, True):
            for wrapper in ('A.F({})', 'A.F(A[{}])', 'A.F(A[{}].Value)', 'omitted'):
                sizes = []
                for depth in (2, 4, 8, 16):
                    with self.subTest(source_dispatch=source_dispatch, wrapper=wrapper, depth=depth):
                        visits = []
                        def observed(emitter, node, want_value):
                            if (type(node) is ast.Call and type(node.callee) is ast.Name
                                    and node.callee.name == 'Leaf'):
                                visits.append(node)
                            return original(emitter, node, want_value)

                        expression = 'Leaf()'
                        prefix = ''
                        externals = ()
                        if wrapper == 'omitted':
                            if source_dispatch:
                                template = 'Helpers.F(,{})'
                                externals = ('Helpers',)
                            else:
                                template = 'F(,{})'
                                prefix = 'Function F(Val A=0, Val B=0) Return B; EndFunction\n'
                        else:
                            template = wrapper
                        for _ in range(depth):
                            expression = template.format(expression)
                        text = prefix + 'R=' + expression + ';'
                        with patch.object(Emit, 'expression', observed):
                            plan = compile_owned(parse(text), source_text=text,
                                                 source_name='<scaling>',
                                                 external_names=externals,
                                                 source_scopes=source_dispatch,
                                                 source_dispatch=source_dispatch)
                        self.assertEqual(len(visits), 1)
                        sizes.append(len(plan.generated_source))
                if len(sizes) == 4:
                    self.assertLess(sizes[-1], sizes[0] * 10)
                    if wrapper == 'omitted':
                        # Doubling depth only adds another linear stretch of code.
                        self.assertLessEqual(sizes[-1] - sizes[-2], 3 * (sizes[-2] - sizes[-3]))

    def test_dynamic_actual_selects_value_or_reference_without_replaying_index(self):
        code = b'''
Procedure OnStart()
    A=New Array; A.Add(4);
    Helpers.Change(A[Index()]);
    Message(Helpers.Read(A[Index()]));
    Message(A[0]);
EndProcedure
Function Index()
    Message("index"); Return 0;
EndFunction
'''
        helper = b'''
Procedure Change(X) Export X=X+1; EndProcedure
Function Read(Val X) Export Return X; EndFunction
'''
        output = []
        app = SourceApplication(source(code, common_module(helper)), output=output.append)
        self.addCleanup(app.close)
        app.start()
        self.assertEqual(output, ['index', 'index', '5', '5'])
