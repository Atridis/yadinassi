"""Ordinary BSL and explicit Python extension modes share the same compiler."""
from pathlib import Path
import tempfile
import unittest

from yadinassi import BSLRuntimeError, Interpreter
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.direct.python_direct import PythonDirectUnsupported
from yadinassi.types.values import HostFunction


class InterpreterExtensionPolicyTests(unittest.TestCase):
    def interpreter(self, **options):
        vm = Interpreter(**options)
        self.addCleanup(vm.close)
        return vm

    def test_plain_by_default_and_public_registrations_are_explicit(self):
        vm = self.interpreter()
        self.assertIs(vm.allow_extensions, False)
        self.assertEqual(vm.execute('A=New Array;A.Add(StrLen("abc"));A[0]'), 3)
        with self.assertRaisesRegex(ValueError, 'allow_extensions=True'):
            vm.register_function('PythonFunction', lambda: 1)
        with self.assertRaisesRegex(ValueError, 'allow_extensions=True'):
            vm.register_type('PythonType', object)
        with self.assertRaises(AttributeError):
            vm.allow_extensions = True

    def test_native_operations_are_lean_unless_extensions_enabled(self):
        source = 'Function F(Val A,Val B) A[0]=B;Return A[0]+B;EndFunction X=New Array;X.Add(0);F(X,3)'
        generated = []
        for enabled in (False, True):
            vm = self.interpreter(allow_extensions=enabled)
            plan = vm.prepare(source)
            generated.append(plan._plan.generated_source)
            self.assertNotIn('._check(', generated[-1])
            self.assertEqual(vm.execute_prepared(plan), 6)
        self.assertEqual(*generated)

    def test_filled_service_registry_and_callable_values_cannot_bypass_opt_in(self):
        calls = []
        vm = self.interpreter()
        host = HostFunction('PythonFunction', lambda: calls.append('extension'))
        vm.functions['pythonfunction'] = host
        self.assertEqual(vm.execute('1+2'), 3)
        with self.assertRaisesRegex(BSLRuntimeError, 'не определена: PythonFunction'):
            vm.execute('PythonFunction()')
        del vm.functions['pythonfunction']
        vm.variables['pythonfunction'] = host
        with self.assertRaisesRegex(BoundaryViolation, 'allow_extensions=True'):
            vm.execute('PythonFunction()')
        self.assertEqual(calls, [])

    def test_a_builtin_swapped_by_output_callback_is_not_called(self):
        calls = []

        def output(_):
            vm.functions['strlen'].function = lambda value: calls.append(value)

        vm = self.interpreter(output=output)
        self.assertEqual(vm.execute('Message("swap");StrLen("data")'), 4)
        self.assertEqual(calls, [])

    def test_opt_in_callback_and_imported_child_inherit_extensions(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name)
        (path / 'Side.bsl').write_text(
            'Function Run(Val X) Export Return Increment(X);EndFunction',
            encoding='utf-8',
        )
        vm = self.interpreter(allow_extensions=True)
        vm.register_function('Increment', lambda value: value + 1)
        vm.register_type('PythonType', object)
        self.assertIn('pythontype', vm.types)
        self.assertEqual(vm.execute('// #Import Side.bsl\nSide.Run(7)', str(path/'Main.bsl')), 8)
        self.assertIs(vm.imports['side'].interpreter.allow_extensions, True)

    def test_explicitly_registered_python_factory_and_binding_change(self):
        from decimal import Decimal

        vm = self.interpreter(allow_extensions=True)
        captured = []
        vm.register_type('PythonType', lambda value: captured.append(value) or value, 'Factory')
        self.assertEqual(vm.execute('New Factory(7)'), Decimal(7))
        self.assertIs(type(captured[0]), Decimal)

        def replace():
            vm.register_type('PythonType', lambda value: captured.append('new'))
            return 8

        vm.register_function('ReplaceFactory', replace)
        with self.assertRaisesRegex(BoundaryViolation, 'constructor changed'):
            vm.execute('New PythonType(ReplaceFactory())')
        self.assertEqual(captured, [Decimal(7)])

    def test_registered_objects_keep_identity_and_original_member_names(self):
        from decimal import Decimal
        from yadinassi.types.values import BSLObject

        seen = []
        class Box(BSLObject):
            def get_member(self, name):
                seen.append(name)
                if name.casefold() == 'получить':
                    return HostFunction(name, lambda arg: (type(arg).__name__, arg))
                return super().get_member(name)

        obj = Box()
        vm = self.interpreter(allow_extensions=True)
        vm.register_type('PyBox', lambda: obj, 'Фабрика')
        for new in ('New Фабрика', 'New("Фабрика")'):
            vm.execute('Box = ' + new + ';')
            self.assertIs(vm.variables['box'], obj)
            prepared = vm.prepare('Box.Получить(3)')
            self.assertEqual(vm.execute_prepared(prepared), ('Decimal', Decimal(3)))
        self.assertEqual(seen, ['Получить', 'Получить'])

        # Merely injecting the same object does not grant member authority in
        # an unrelated interpreter, even if it has its own registered factory.
        other = self.interpreter(allow_extensions=True)
        other.register_type('PyBox', Box)
        other.variables['box'] = obj
        with self.assertRaises(BSLRuntimeError):
            other.execute('Box.Получить(3)')
        self.assertEqual(seen, ['Получить', 'Получить'])

    def test_registered_factory_fields_respect_owner_and_operand_order(self):
        from decimal import Decimal
        from yadinassi.types.values import BSLObject

        events = []

        class Box(BSLObject):
            def __init__(self):
                self.counter = Decimal(3)

            def get_member(self, name):
                if name.casefold() == 'значение':
                    events.append(('read', name))
                    return self.counter
                return super().get_member(name)

            def set_member(self, name, value):
                if name.casefold() == 'значение':
                    events.append(('write', name, type(value)))
                    self.counter = value
                else:
                    super().set_member(name, value)

        vm = self.interpreter(allow_extensions=True)
        vm.register_type('PyBox', Box)
        vm.execute('B=New PyBox;')
        vm.register_function('Receiver', lambda: events.append('receiver') or vm.variables['b'])
        vm.register_function('Rhs', lambda: events.append('rhs') or 7)
        plan = vm.prepare('Receiver().Значение=Rhs(); B.ЗНАЧЕНИЕ')
        self.assertEqual(vm.execute_prepared(plan), Decimal(7))
        self.assertEqual(events, ['receiver', 'rhs', ('write', 'Значение', Decimal),
                                  ('read', 'ЗНАЧЕНИЕ')])

        for extensions in (False, True):
            other = self.interpreter(allow_extensions=extensions)
            if extensions:
                other.register_type('PyBox', Box)
                other.register_function('Rhs', lambda: events.append('foreign rhs') or 8)
            other.variables['b'] = vm.variables['b']
            with self.assertRaises(BoundaryViolation):
                other.execute('B.Значение')
            with self.assertRaises(BoundaryViolation):
                other.execute('B.Значение=' + ('Rhs();' if extensions else '8;'))
        self.assertEqual(len(events), 4)

        vm.register_function('Stop', lambda: events.append('close') or vm.close())
        with self.assertRaises(BoundaryViolation):
            vm.execute('Try B.Значение=Stop(); Except Caught=True; EndTry; After=1;')
        self.assertEqual(events[4:], ['close'])
        self.assertEqual(vm.variables['b'].counter, Decimal(7))
        self.assertTrue({'caught', 'after'}.isdisjoint(vm.variables))

    def test_prepared_contract_does_not_cross_modes(self):
        plain = self.interpreter()
        extended = self.interpreter(allow_extensions=True)
        for source_vm, target_vm in ((plain, extended), (extended, plain)):
            with self.assertRaises(PythonDirectUnsupported):
                target_vm.execute_prepared(source_vm.prepare('1+2'))

    def test_python_embedding_does_not_opt_into_context_free_import_links(self):
        vm = self.interpreter()
        plan = vm.prepare('// #Import Side.bsl\nSide.F(5)')
        self.assertNotIn('link_import_call', plan._plan.generated_source)


    def test_no_database_does_not_prevent_ordinary_bsl_side_transition(self):
        vm = self.interpreter()
        source = ('&AtServer\nFunction S(Val X) Return X+1;EndFunction\n'
                  '&AtClient\nFunction F() Return S(40);EndFunction\nF()')
        self.assertIsNone(vm.database_context)
        self.assertEqual(vm.execute(source), 41)
        self.assertEqual(vm.execution_context, 'client')

    def test_database_context_is_explicit_and_independent_of_extensions(self):
        from yadinassi.db.database_context import SQLiteDBContext
        from yadinassi.db.sqlite.sqlite_migration_plan import prepare, apply
        from test_sqlite_catalog_hierarchy import configuration

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / 'owned.sqlite'
        SQLiteDBContext.create(database, configuration(mixed=True)).close()
        apply(database, prepare(database, maintenance=True), maintenance=True)
        context = SQLiteDBContext(database)
        self.addCleanup(context.close)
        vm = self.interpreter(database_context=context)
        self.assertIs(vm.allow_extensions, False)
        vm.execute('C=Catalogs.Products.CreateItem();C.Code="plain";'
                   'BeginTransaction();C.Write();CommitTransaction();')
        self.assertEqual(vm.execute('Catalogs.Products.FindByCode("plain").Code'), 'plain')
