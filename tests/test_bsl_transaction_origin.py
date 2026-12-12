"""Origin-bound transaction admission across configured common-module calls."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from configuration_runtime_fixture import module_files, SERVER
from yadinassi.configuration.configuration_modules import MODULE_RUNTIME
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.configuration.configuration_runtime import ConfigurationApplication
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.sqlite.sqlite_migration_plan import prepare, apply
from yadinassi.forms.form_program import compile_form_module
from yadinassi.forms.form_runtime import FormSession
from yadinassi.types.errors import BSLError


TRANSACTION_REFUSED = r'CommonModules/Tools/Ext/Module\.bsl>.*Transactions require synchronous execution'


class TransactionOriginTests(unittest.TestCase):
    def app(self, *, global_tools=False, managed=False):
        source = ('Procedure Start() Export BeginTransaction(); CommitTransaction(); EndProcedure\n'
                  'Function Ping(Val X) Export Return X+1; EndFunction')
        alias = 'Procedure AliasStart() Export НачатьТранзакцию(); ОтменитьТранзакцию(); EndProcedure'
        flags = {'Server': 'true', 'Global': 'true' if global_tools else 'false'}
        target = 'Start()' if global_tools else 'Tools.Start()'
        modules = [('Tools', source + '\n' + alias, flags),
                   ('Gateway', 'Procedure Go() Export ' + target + '; EndProcedure', SERVER),
                   ('Middle', 'Procedure Go() Export Gateway.Go(); EndProcedure', SERVER)]
        config = import_configuration(module_files(modules), module_runtime=MODULE_RUNTIME)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'origin.sqlite'
        context = SQLiteDBContext.create(path, config); context.close()
        apply(path, prepare(path, maintenance=True), maintenance=True)
        context = SQLiteDBContext(path); self.addCleanup(context.close)
        app = (ConfigurationApplication._from_cli_database(context) if managed
               else ConfigurationApplication(config, database_context=context, output=lambda x: None))
        self.addCleanup(app.close, force=True)
        app.start()
        return app, context.backend

    def refused(self, backend, action, error):
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            with self.assertRaisesRegex(BSLError, error):
                action()
            begin.assert_not_called()
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def refused_in_form(self, command, *, global_tools=False, no_context_error=None):
        app, backend = self.app(global_tools=global_tools)
        if no_context_error is not None:
            body = 'Stateless();'
            helper = '\n&AtServerNoContext\nProcedure Stateless() ' + command + ' EndProcedure'
        else:
            body, helper = command, ''
        # OnCreateAtServer is a real server form event. Its NoContext helper
        # is detached from the application, unlike an inline command declaration.
        if no_context_error is not None:
            ping = '8'
        else:
            ping = 'Ping(7)' if global_tools else 'Tools.Ping(7)'
        source = ('&AtServer\nProcedure Created(Cancel, StandardProcessing) '
                  'Message(' + ping + '); ' + body + ' EndProcedure' + helper)
        form = FormSession(compile_form_module(source).server,
                           bindings={'OnCreateAtServer': 'Created'},
                           database_context=app.interpreter.database_context,
                           interpreter_factory=app.form_interpreter_factory)
        self.addCleanup(form.interpreter.close)
        self.refused(backend, form.open, no_context_error or TRANSACTION_REFUSED)
        self.assertEqual(form._messages, ['8'])
        app.execute('BeginTransaction(); RollbackTransaction();')

    def test_server_same_context_indirect_named_module(self):
        self.refused_in_form('Tools.Start();')

    def test_server_no_context_indirect_named_module(self):
        self.refused_in_form('Tools.Start();', no_context_error=r'<form-nocontext>.*не определена: Tools')

    def test_servercall_indirect_module_chain(self):
        app, backend = self.app(managed=True)
        self.refused(backend, lambda: app.execute('Middle.Go();'), TRANSACTION_REFUSED)
        app.execute('BeginTransaction(); RollbackTransaction();')

    def test_server_same_context_global_export(self):
        self.refused_in_form('Start();', global_tools=True)

    def test_server_no_context_global_export(self):
        self.refused_in_form('Start();', global_tools=True,
                             no_context_error=r'<form-nocontext>.*Host service is unavailable.*: Start')

    def test_server_alias_indirect(self):
        self.refused_in_form('Tools.AliasStart();')

    def test_caught_failure_restores_client_admission_same_execution(self):
        app, backend = self.app(managed=True)
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            result = app.execute('Caught=False; Try Middle.Go(); Except Caught=True; EndTry; '
                                 'BeginTransaction(); Active=TransactionActive(); RollbackTransaction(); '
                                 'Caught And Active And Not TransactionActive();')
            self.assertIs(result, True)
            begin.assert_called_once()
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def test_client_named_common_module_remains_allowed(self):
        app, backend = self.app()
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            app.execute('Tools.Start(); Tools.AliasStart();')
            self.assertEqual(begin.call_count, 2)
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))

    def test_client_global_common_module_remains_allowed(self):
        app, backend = self.app(global_tools=True)
        with patch.object(backend, 'begin_unit_of_work', wraps=backend.begin_unit_of_work) as begin:
            app.execute('Start(); AliasStart();')
            self.assertEqual(begin.call_count, 2)
        self.assertIsNone(getattr(backend, '_bsl_transaction', None))
