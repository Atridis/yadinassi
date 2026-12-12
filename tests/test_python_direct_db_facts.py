"""Database capabilities do not disable independent pure module facts."""
from decimal import Decimal
import unittest
from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_emitter import compile_owned
from yadinassi.syntax.parser import parse
from yadinassi.execution.codegen.direct_boundaries import BoundaryContext
from yadinassi.execution.direct.python_direct_database import NAMES
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.types.errors import BSLRuntimeError
import test_python_direct_database as dbfixture

KERNEL='a=New Array;For i=0 To 99 Do a.Add(i);EndDo;s=0;For j=0 To 99 Do s=s+a.Get(j);EndDo;'
class IndependentFactsTests(unittest.TestCase):
    def plan(self,source,**kwargs):
        return compile_owned(parse(source),source_text=source,source_name='facts.bsl',external_names=('External',),**kwargs)
    def test_db_namespace_generates_same_pure_code(self):
        plain=compile_owned(parse(KERNEL),source_text=KERNEL,source_name='facts.bsl')
        db=compile_owned(parse(KERNEL),source_text=KERNEL,source_name='facts.bsl',external_names=tuple(NAMES))
        self.assertEqual(plain.generated_source,db.generated_source)
        numeric=self.plan('s=0;For i=1 To 100 Do s=s+i;EndDo;')
        self.assertEqual(numeric.run({},context=BoundaryContext())['s'],5050)
    def test_external_get_and_set_clear_array_facts(self):
        for effect in ('x=External;', 'External=1;'):
            for valid, replacement in ((True, PlainArray([9])), (False, object())):
                with self.subTest(effect=effect, valid=valid):
                    state, originals = {}, []
                    class Context(BoundaryContext):
                        def replace(self):
                            originals.append(state['a'])
                            state['a'] = replacement

                        def external_get(self, name):
                            self.replace()
                            return Decimal(1)

                        def external_set(self, name, value):
                            self.replace()

                    p = self.plan('a=New Array;' + effect + 'a.Add(2);')
                    if valid:
                        p.run(state, context=Context())
                        self.assertEqual(list(replacement), [9, 2])
                    else:
                        with self.assertRaises(BSLRuntimeError):
                            p.run(state, context=Context())
                    self.assertEqual(len(originals), 1)
                    self.assertEqual(list(originals[0]), [])
                    self.assertIs(state['a'], replacement)

    def test_external_read_deletion_invalidates_scalar_right_operand(self):
        state={}
        class Context(BoundaryContext):
            def external_get(self,name):state.pop('x');return Decimal(2)
        p=self.plan('x=1;y=External+x;')
        with self.assertRaisesRegex(Exception,'не определена'):p.run(state,context=Context())
        self.assertNotIn('y',state)
    def test_external_loop_counter_cannot_prove_body(self):
        for valid, replacement in ((True, PlainArray([9])), (False, object())):
            with self.subTest(valid=valid):
                state, seen = {}, []
                class Context(BoundaryContext):
                    def external_set(self, name, value):
                        seen.append((value, state['a']))
                        self.counter = value
                        state['a'] = replacement

                    def external_get(self, name):
                        return self.counter

                p = self.plan('a=New Array;For External=0 To 1 Do a.Add(External);EndDo;')
                if valid:
                    p.run(state, context=Context())
                    self.assertEqual([value for value, _ in seen], [0, 1, 2])
                    self.assertEqual(list(replacement), [9, 0, 1])
                else:
                    with self.assertRaises(BSLRuntimeError):
                        p.run(state, context=Context())
                    self.assertEqual([value for value, _ in seen], [0])
                self.assertEqual(list(seen[0][1]), [])
                self.assertIs(state['a'], replacement)

    def test_query_constructor_callback_clears_existing_facts(self):
        for valid, replacement in ((True, PlainArray([9])), (False, object())):
            with self.subTest(valid=valid):
                state, originals = {}, []
                def query():
                    originals.append(state['a'])
                    state['a'] = replacement
                    return None

                p = self.plan('a=New Array;q=New Query;a.Add(1);')
                context = BoundaryContext(services={'new:query': query})
                if valid:
                    p.run(state, context=context)
                    self.assertEqual(list(replacement), [9, 1])
                else:
                    with self.assertRaises(BSLRuntimeError):
                        p.run(state, context=context)
                self.assertEqual(len(originals), 1)
                self.assertEqual(list(originals[0]), [])
                self.assertIs(state['a'], replacement)

    def test_actual_db_query_with_array_preprocessing_and_host_mutation(self):
        f=dbfixture.DirectDatabaseTests();f.setUp();self.addCleanup(f.doCleanups)
        f.vm.execute('Before=Catalogs;'+KERNEL+'Q=New Query("SELECT COUNT(*) AS N FROM Catalog.Склады");S1=Q.Execute().Select();S1.Next();Rows=S1.N;')
        self.assertEqual(f.vm.variables['s'],4950);self.assertEqual(f.vm.variables['rows'],0)
        extension_vm=f.interpreter(allow_extensions=True)
        def reset():extension_vm.variables.pop('x',None)
        extension_vm.register_function('Reset',reset)
        with self.assertRaisesRegex(Exception,'не определена'):extension_vm.execute('x=1;Reset();y=x;')
        self.assertNotIn('y',extension_vm.variables)

    def test_impure_get_argument_cannot_infer_old_scalar_contents(self):
        state, effects, originals = {}, [], []
        replacement = object()

        class Payload:
            def __add__(self, other):
                effects.append(other)
                originals.append(state['b'])
                state['b'] = replacement
                return Decimal(3)

        payload = Payload()

        class Context(BoundaryContext):
            def external_get(self, name):
                state['a'][0] = payload
                return Decimal(0)

        p = self.plan('a=New Array;a.Add(1);x=a.Get(External);b=New Array;y=x+1;b.Add(2);')
        with self.assertRaises(BSLRuntimeError):
            p.run(state, context=Context())
        self.assertEqual(effects, [1])
        self.assertIs(state['x'], payload)
        self.assertEqual(state['y'], 3)
        self.assertIs(state['b'], replacement)
        self.assertEqual(len(originals), 1)
        self.assertEqual(list(originals[0]), [])
