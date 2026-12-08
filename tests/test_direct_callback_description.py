import unittest
from dataclasses import FrozenInstanceError
from decimal import Decimal
from yadinassi import Interpreter, BSLError
from yadinassi.application.direct_callbacks import CallbackDescription
from yadinassi.types.values import BSLType
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

class DirectCallbackDescriptionTests(unittest.TestCase):
    def test_constructor_properties_bilingual_and_passive(self):
        for prepared in (False,True):
            vm=Interpreter()
            source='''Count=0; Procedure Handler(A,B) Count=Count+1;EndProcedure;
Extra=New Array;Extra.Add(1);
C=New ОписаниеОповещения("Handler",Undefined,Extra);
Name=C.ИмяПроцедуры;Copy=C.ДополнительныеПараметры;
Kind=TypeOf(C);Text=String(C);'''
            if prepared:vm.execute_prepared(vm.prepare(source))
            else:vm.execute(source)
            self.assertEqual(vm.variables['count'],0)
            self.assertEqual(vm.variables['name'],'Handler')
            self.assertIs(vm.variables['copy'],vm.variables['extra'])
            self.assertIs(vm.variables['kind'],BSLType.CALLBACK_DESCRIPTION)
            self.assertEqual(vm.variables['text'],'ОписаниеОповещения')
            with self.assertRaises(FrozenInstanceError):vm.variables['c'].procedure_name='Other'
    def test_static_constructor_calls_passive_class_without_service_dispatch(self):
        from contextlib import closing
        from unittest.mock import patch

        from test_configuration_source_runtime import source
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        from yadinassi.execution.codegen.direct_emitter import compile_owned
        from yadinassi.execution.direct.python_direct_services import ServicesBoundary
        from yadinassi.syntax.parser import parse

        code = 'C=New ОписаниеОповещения("Handler",,3); Neighbor=1+2;'
        calls = []
        original = CallbackDescription.__init__
        resolve = ServicesBoundary.resolve_service

        def count(instance, *args):
            calls.append(args)
            return original(instance, *args)

        def without_dispatch(context, name, *args, **kwargs):
            self.assertNotIn(name, ('new:callbackdescription', 'new:описаниеоповещения'))
            return resolve(context, name, *args, **kwargs)

        with patch.object(CallbackDescription, '__init__', count), \
                patch.object(ServicesBoundary, 'resolve_service', without_dispatch):
            for mode in ('plain', 'embedding', 'source'):
                with self.subTest(mode=mode):
                    app = SourceApplication(source(), output=lambda _: None) if mode == 'source' else None
                    vm = Interpreter(allow_extensions=mode == 'embedding') if app is None else app.interpreter
                    with closing(app if app is not None else vm):
                        if app is None:
                            plan = vm.prepare(code)
                            generated = plan._plan.generated_source
                            vm.execute_prepared(plan)
                        else:
                            app.start()
                            plan = compile_owned(parse(code), source_text=code, source_name='callback-mode.bsl',
                                                 source_dispatch=True, source_scopes=True, meter_loops=True)
                            generated = plan.generated_source
                            vm.execute(code)
                        self.assertIn('_New_CallbackDescription(', generated)
                        self.assertIn('neighbor = 1 + 2', generated)
                        self.assertIs(type(vm.variables['c']), CallbackDescription)
                        self.assertEqual(vm.variables['c'].additional_parameters, 3)
        self.assertEqual(calls, [('Handler', None, 3)] * 3)

    def test_static_callback_registration_denial_precedes_argument(self):
        from contextlib import closing
        from yadinassi.types.values import HostFunction

        effects = []
        with closing(Interpreter(allow_extensions=True)) as vm:
            vm.register_function('Mark', lambda: effects.append('argument') or 'Handler')
            plan = vm.prepare('C=New CallbackDescription(Mark());')
            vm.types['callbackdescription'] = HostFunction('CallbackDescription', lambda *_: None, returns_value=True)
            with self.assertRaises(BoundaryViolation):
                vm.execute_prepared(plan)
            self.assertEqual(effects, [])
            self.assertNotIn('c', vm.variables)

    def test_empty_omissions_and_validation(self):
        vm=Interpreter()
        for expression in ('New CallbackDescription','New CallbackDescription(,,,,)','New CallbackDescription(Undefined,Undefined)'):
            vm.execute('C='+expression+';');self.assertIsNone(vm.variables['c'].procedure_name)
        for expression in ('New CallbackDescription(1)','New CallbackDescription("P",Undefined,Undefined,"Error")','New CallbackDescription(1,2,3,4,5,6)'):
            with self.assertRaises(BSLError):vm.execute('C='+expression+';')
    def test_no_dispatch_or_host_target_lookup(self):
        class Opaque:
            def __getattr__(self,name):raise AssertionError('target reflection')
        opaque=Opaque();vm=Interpreter();vm.variables['target']=opaque
        vm.execute('C=New CallbackDescription("Handler",Target,7);')
        self.assertIs(vm.variables['c'].module,opaque)
        with self.assertRaises(BSLError):vm.execute('RunCallback(C,1);')
    def test_prepared_dispatch_accepts_only_ready_current_module(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Var Seen; Procedure Store(V,E) Export Seen=V+E; EndProcedure '
                   'Function Add(V,E,Tail=3) Export Return V+E+Tail; EndFunction '
                   'Proc=New CallbackDescription("Store",ThisObject,5); '
                   'Fun=New CallbackDescription("Add",ThisObject,2); Seen=0;')
        call = vm.prepare('P=RunCallback(Proc,7); F=ВыполнитьОбработкуОповещения(Fun,4);')
        vm.execute_prepared(call)
        self.assertEqual((vm.variables['seen'], vm.variables['p'], vm.variables['f']), (12, None, 9))

    def test_eval_and_execute_call_same_module_without_service_capture(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Function Add(V,E) Export Return V+E; EndFunction '
                   'D=New CallbackDescription("Add",ThisObject,5); A=0;')
        self.assertEqual(vm.execute('Eval("RunCallback(D,3)")'), 8)
        vm.execute('Execute("A=RunCallback(D,4);");')
        self.assertEqual(vm.variables['a'], 9)

    def test_argument_closing_owner_blocks_prepared_dispatch(self):
        events = []
        def output(message):
            events.append(message)
            vm.close()

        vm = Interpreter(output)
        self.addCleanup(vm.close)
        vm.execute('Var Seen; Seen=0; '
                   'Procedure Store(V,E) Export Seen=1; EndProcedure '
                   'Function Value() Message("close"); Return 2; EndFunction '
                   'D=New CallbackDescription("Store",ThisObject);')
        call = vm.prepare('RunCallback(D,Value());')
        with self.assertRaises(BoundaryViolation):
            vm.execute_prepared(call)
        self.assertEqual(events, ['close'])
        self.assertEqual(vm.variables['seen'], 0)

    def test_capture_is_bilingual_in_plain_prepared_execution_and_shadows_locals(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Function Add(V,E) Export Return V+E; EndFunction '
                   'Function Local(Val RunCallback) Return RunCallback; EndFunction '
                   'D=New CallbackDescription("Add",ThisObject,2);')
        plan = vm.prepare('Dispatch=ВЫПОЛНИТЬОбработкуОповещения; '
                          'A=Dispatch(D,4); B=Local("local value");')
        vm.execute_prepared(plan)
        vm.execute_prepared(plan)
        self.assertEqual((vm.variables['a'], vm.variables['b']), (6, 'local value'))
        self.assertFalse(callable(vm.variables['dispatch']))
        with self.assertRaises(BSLError):
            vm.execute('ValueToStringInternal(Dispatch);')

    def test_capture_name_still_respects_module_bindings_without_extensions(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Dispatch=ВыполнитьОбработкуОповещения;')
        vm.execute('RunCallback=17; ВыполнитьОбработкуОповещения=23;')
        vm.execute_prepared(vm.prepare('R=RunCallback; S=ВыполнитьОбработкуОповещения;'))
        self.assertEqual((vm.variables['r'], vm.variables['s']), (17, 23))
        other = Interpreter()
        self.addCleanup(other.close)
        with self.assertRaises(BSLError):
            other.execute('Function RunCallback(Val X) Return X; EndFunction R=RunCallback;')

    def test_captured_alias_checks_arity_before_arguments(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Var Seen; Seen=0; Dispatch=RunCallback; '
                   'Function Arg() Seen=Seen+1; Return 1; EndFunction')
        with self.assertRaisesRegex(BSLError, 'от 1 до 2 аргументов'):
            vm.execute('Dispatch(Arg(),Arg(),Arg());')
        self.assertEqual(vm.variables['seen'],0)

    def test_captured_dispatch_cannot_move_between_owners(self):
        owner, other = Interpreter(), Interpreter()
        self.addCleanup(owner.close)
        self.addCleanup(other.close)
        owner.execute('Dispatch=RunCallback;')
        other.execute('Var Seen; Seen=0; Procedure P(V,E) Export Seen=1; EndProcedure '
                      'D=New CallbackDescription("P",ThisObject);')
        other.variables['dispatch'] = owner.variables['dispatch']
        with self.assertRaises(BoundaryViolation):
            other.execute('Dispatch(D);')
        self.assertEqual(other.variables['seen'], 0)

    def test_captured_dispatch_can_call_already_imported_owner(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        vm = Interpreter()
        self.addCleanup(vm.close)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'Receiver.bsl').write_text(
                'Function Work(V,E) Export Return V+E; EndFunction', encoding='utf-8')
            vm.execute('// #Import Receiver.bsl\n'
                       'D=New CallbackDescription("Work",Receiver,3); Dispatch=RunCallback;',
                       str(root/'Main.bsl'))
            self.assertEqual(vm.execute('Dispatch(D,7)'), 10)

    def test_readonly_and_private_attributes_closed(self):
        vm=Interpreter();vm.execute('C=New CallbackDescription("P");')
        for expr in ('C.ProcedureName="Other"','C.__class__','C.procedure_name','C.ProcedureName()'):
            with self.subTest(expr=expr),self.assertRaises((BSLError,BoundaryViolation)):vm.execute(expr)
        self.assertEqual(vm.variables['c'].procedure_name,'P')
