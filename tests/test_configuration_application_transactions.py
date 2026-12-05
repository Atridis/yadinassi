"""The host's independent form VM factories cannot acquire root transaction rights."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from configuration_runtime_fixture import module_files, SERVER
from yadinassi.configuration.configuration_modules import MODULE_RUNTIME
from yadinassi.configuration.configuration_runtime import ConfigurationApplication
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.types.errors import BSLError
from yadinassi.execution.direct.python_direct import PythonDirectUnsupported
from yadinassi.execution.invocation import InvocationError, InvocationPort, InvocationServer
from yadinassi.forms.form_runtime import FormSession
from yadinassi.db.sqlite.sqlite_migration_plan import prepare, apply


class ApplicationTransactionOriginTests(unittest.TestCase):
    def app(self, *, global_tools=False, side='client'):
        source = ('Procedure Start() Export BeginTransaction(); RollbackTransaction(); EndProcedure\n'
                  'Function Ping(Val X) Export Return X+1; EndFunction')
        flags = {'Server': 'true', 'Global': 'true' if global_tools else 'false'}
        target = 'Start()' if global_tools else 'Tools.Start()'
        files = module_files([
            ('Tools', source, flags),
            ('Gateway', 'Procedure Go() Export ' + target + '; EndProcedure', {'Server':'true'}),
        ])
        config = import_configuration(files, module_runtime=MODULE_RUNTIME)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'form-origin.sqlite'
        context = SQLiteDBContext.create(path, config); context.close()
        apply(path, prepare(path, maintenance=True), maintenance=True)
        context = SQLiteDBContext(path); self.addCleanup(context.close)
        app = ConfigurationApplication(config, side=side, database_context=context,
                                       output=lambda value: None)
        self.addCleanup(lambda: app.close(force=True))
        app.start()
        return app, context, target

    def assert_refused(self, backend, action, *, rejection=BSLError):
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            with self.assertRaises(rejection): action()
            begin.assert_not_called()
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def test_explicit_sqlite_sides_can_install_shared_modules_without_starting_a_transaction(self):
        for side in ('client', 'server'):
            with self.subTest(side=side):
                app, context, _ = self.app(side=side)
                self.assertEqual(app.state, 'running')
                self.assertIn(('tools', side), app._modules)
                self.assertIsNone(getattr(context.backend, '_bsl_transaction', None))

    def test_sqlite_server_exports_return_values_without_issuing_transaction_rights(self):
        source = ('Function Add(Val X) Export Message("server"); Return X + 1; EndFunction\n'
                  'Procedure Forbidden() Export BeginTransaction(); EndProcedure')
        config = import_configuration(module_files([('Tools', source, SERVER)]), module_runtime=MODULE_RUNTIME)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database = SQLiteDBContext.create(Path(temporary.name) / 'server.sqlite', config)
        self.addCleanup(database.close)
        app = ConfigurationApplication(config, side='server', database_context=database)
        self.addCleanup(lambda: app.close(force=True))
        self.assertTrue(app.start())
        wire = InvocationServer.from_handlers(app.server_endpoints, message_scope=app.event_messages)
        port = InvocationPort(wire.exchange)
        bindings = {binding.name.casefold(): binding for binding in app.server_bindings}
        output = []
        with patch.object(database.backend, 'begin_unit_of_work',
                          wraps=database.backend.begin_unit_of_work) as begin:
            self.assertEqual(port.invoke(bindings['add'], (7,), output=output.append), 8)
            self.assertEqual(output, ['server'])
            with self.assertRaisesRegex(InvocationError, 'server_error'):
                port.invoke(bindings['forbidden'], (), output=output.append)
            begin.assert_not_called()
        self.assertIsNone(getattr(database.backend, '_bsl_transaction', None))

    def test_root_command_lazily_owns_explicit_transactions(self):
        for side in (None, 'client'):
            for global_tools in (False, True):
                with self.subTest(side=side, global_tools=global_tools):
                    app, context, target = self.app(side=side, global_tools=global_tools)
                    backend = context.backend
                    with patch.object(backend, 'begin_unit_of_work',
                                      wraps=backend.begin_unit_of_work) as begin:
                        self.assertIs(app.execute('TransactionActive()'), False)
                        begin.assert_not_called()
                        self.assertIs(app.execute(
                            'НачатьТранзакцию(); Inside=TransactionActive(); '
                            'ОтменитьТранзакцию(); Inside;'), True)
                        self.assertEqual(begin.call_count, 1)
                        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
                        app.execute(target + ';')
                        app.execute('Gateway.Go();')
                        self.assertEqual(begin.call_count, 3)
                        with self.assertRaises(BSLError):
                            app.execute('BeginTransaction(); Raise "aborted";')
                        self.assertEqual(begin.call_count, 4)
                        self.assertIs(app.execute('TransactionActive()'), False)
                        self.assertEqual(begin.call_count, 4)
                        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
                        app.execute('BeginTransaction(); ЗафиксироватьТранзакцию();')
                        self.assertEqual(begin.call_count, 5)
                        with self.assertRaises((BackendError, BSLError)):
                            app.execute('BeginTransaction();')
                        self.assertEqual(begin.call_count, 6)
                        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
                        self.assertIs(app.execute('TransactionActive()'), False)

    def test_running_root_transaction_is_not_carried_by_copied_context(self):
        from contextvars import copy_context
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.execution.direct.python_direct_configuration import check_owner

        app, context, _ = self.app()
        copied = []
        def output(_):
            saved = copy_context()
            copied.append(saved)
            with self.assertRaises(BoundaryViolation):
                saved.run(check_owner, app, app.interpreter, allow_database=True)
        app.interpreter.output = output
        app.execute('BeginTransaction(); Message("copy"); RollbackTransaction();')
        self.assertEqual(len(copied), 1)
        with self.assertRaises(BoundaryViolation):
            copied[0].run(check_owner, app, app.interpreter, allow_database=True)
        self.assertIsNone(getattr(context.backend, '_bsl_transaction', None))

    def test_independent_factory_denies_direct_begin(self):
        app, context, _ = self.app()
        child = app.interpreter_factory(lambda value: None, database_context=context)
        self.addCleanup(child.close)
        self.assert_refused(context.backend, lambda: child.execute('BeginTransaction();'),
                            rejection=(BSLError, PythonDirectUnsupported))
        app.execute('BeginTransaction(); RollbackTransaction();')

    def test_independent_factory_denies_indirect_common_chain_and_restores_root(self):
        app, context, _ = self.app()
        child = app.interpreter_factory(lambda value: None, database_context=context)
        self.addCleanup(child.close)
        self.assert_refused(context.backend, lambda: child.execute('Gateway.Go();'),
                            rejection=(BSLError, PythonDirectUnsupported))
        app.execute('Gateway.Go();')

    def test_independent_factory_denies_global_common_export(self):
        app, context, target = self.app(global_tools=True)
        child = app.interpreter_factory(lambda value: None, database_context=context)
        self.addCleanup(child.close)
        self.assert_refused(context.backend, lambda: child.execute(target + ';'),
                            rejection=(BSLError, PythonDirectUnsupported))
        app.execute(target + ';')

    def test_server_factory_cannot_inherit_common_owner_admission(self):
        app, context, _ = self.app(side='server')
        child = app.interpreter_factory(lambda value: None, database_context=context)
        self.addCleanup(child.close)
        self.assertEqual(child.execution_context, 'server')
        self.assert_refused(context.backend, lambda: child.execute('Gateway.Go();'),
                            rejection=(BSLError, PythonDirectUnsupported))

    def test_same_database_form_calls_shared_module_without_transaction_rights(self):
        for side in (None, 'client'):
            with self.subTest(side=side):
                app, context, _ = self.app(side=side)
                form = FormSession(
                    '&AtClient\nProcedure Opening(Cancel) '
                    'Message(Tools.Ping(7)); Try Gateway.Go(); Except Message("blocked"); EndTry; '
                    'Message(Tools.Ping(8)); EndProcedure',
                    bindings={'OnOpen':'Opening'}, database_context=context,
                    interpreter_factory=app.form_interpreter_factory)
                self.addCleanup(form.interpreter.close)
                with patch.object(context.backend, 'begin_unit_of_work',
                                  wraps=context.backend.begin_unit_of_work) as begin:
                    form.open()
                    self.assertEqual(form._messages, ['8', 'blocked', '9'])
                    begin.assert_not_called()
                self.assertIsNone(getattr(context.backend, '_bsl_transaction', None))

    def test_form_open_denies_indirect_begin(self):
        app, context, _ = self.app()
        form = FormSession('&AtClient\nProcedure Opening(Cancel) Gateway.Go(); EndProcedure',
                           bindings={'OnOpen':'Opening'}, database_context=context,
                           interpreter_factory=app.form_interpreter_factory)
        self.addCleanup(form.interpreter.close)
        self.assert_refused(context.backend, form.open)
        self.assertEqual(form.state, 'failed')
        app.execute('Gateway.Go();')

    def test_caught_form_failure_does_not_widen_same_event(self):
        app, context, _ = self.app()
        form = FormSession('&AtClient\nProcedure Opening(Cancel) '
                           'Try Gateway.Go(); Except EndTry; BeginTransaction(); EndProcedure',
                           bindings={'OnOpen':'Opening'}, database_context=context,
                           interpreter_factory=app.form_interpreter_factory)
        self.addCleanup(form.interpreter.close)
        self.assert_refused(context.backend, form.open)
        app.execute('Gateway.Go();')
