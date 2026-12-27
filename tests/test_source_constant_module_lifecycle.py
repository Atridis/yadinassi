"""Local synchronous constant object-module execution, not native parity."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from test_source_constant_store import configuration
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.metadata.source_constant_managers import _ValueInterpreter
from yadinassi.types.errors import BSLError


class SourceConstantModuleLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        self.path=Path(directory.name)/'scratch.sqlite'

    def app(self,body,module,extra=None, *, allow_extensions=False):
        files={'Ext/SessionModule.bsl':('Procedure SessionParametersSetting(Names) '+body+' EndProcedure').encode(),'Constants/Text/Ext/ValueManagerModule.bsl':module.encode()}
        files.update(extra or {})
        app=SourceApplication(configuration(files),scratch_database=self.path, allow_extensions=allow_extensions);self.addCleanup(app.close);return app

    def count(self):
        with closing(sqlite3.connect(self.path)) as db:return db.execute('SELECT COUNT(*) FROM constant_value').fetchone()[0]

    def test_initializer_once_and_exported_function_state(self):
        app=self.app('M=Constants.Text.CreateValueManager();If M.Counter<>1 Then Raise "init";EndIf;If M.Next()<>2 Then Raise "next";EndIf;If M.Next()<>3 Then Raise "repeat";EndIf;', 'Var Counter Export; Function Next() Export Counter=Counter+1;Return Counter;EndFunction Counter=1;')
        app.start();self.assertEqual(self.count(),0)

    def test_storage_admitted_before_actual_initializer_and_beforewrite(self):
        from yadinassi.db.metadata.source_constant_managers import create_manager, write_managers, SourceConstantValueManager
        from yadinassi.db.metadata.source_constants_runtime import SourceConstants
        from yadinassi.execution.direct.source import python_direct_source_constants as runtime

        captured=[]
        app=self.app(
            'M=Constants.Text.CreateValueManager(); M.Value="input"; M.Write();',
            'Value="init"; Procedure BeforeWrite(Cancel) Value="handler"; EndProcedure')
        original=SourceConstantValueManager.__init__
        def init(manager,*args):
            original(manager,*args)
            captured.append(manager)
        with patch.object(SourceConstantValueManager,'__init__',init):
            app.start()
        self.assertEqual(len(captured),1)
        caller=app._session_owner
        caller._context_stack.append('server')
        self.addCleanup(caller._context_stack.pop)
        owner=SourceConstants(app)
        store=app.constant_store
        manager=captured[0]
        manager.value_write(caller,'buffer')

        store.begin_transaction()
        store._connection.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
        with patch.object(runtime,'prepare_and_execute',side_effect=AssertionError('initializer ran')):
            with self.assertRaisesRegex(ValueError,'binding'):
                create_manager(caller,owner,'Text')
        store.rollback_transaction()

        store.begin_transaction()
        store._connection.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
        with patch.object(runtime,'invoke_event',side_effect=AssertionError('handler ran')):
            with self.assertRaisesRegex(ValueError,'binding'):
                write_managers(caller,owner,[manager])
        self.assertFalse(store.transaction_active)
        self.assertEqual(self.count(),1)
        self.assertEqual(store.get('Text'),'handler')

    def test_mixed_set_keeps_handler_order_and_pending_values(self):
        out=[]
        app=self.app(
            'Constants.Amount.Set(1); S=Constants.CreateSet("Flag,Text,Amount"); '
            'S.Flag=True; S.Text="input"; S.Amount=3; S.Write(); Message(Constants.Amount.Get());',
            'Procedure BeforeWrite(Cancel) Message(Constants.Flag.Get()); Value="changed"; EndProcedure '
            'Procedure OnWrite(Cancel) Message(Constants.Text.Get()); Message(Constants.Amount.Get()); EndProcedure')
        app.output=out.append
        app.interpreter.output=out.append
        app.start()
        self.assertEqual(out,['Да','changed','1','3'])
        self.assertEqual(app.constant_store.get('Text'),'changed')
        self.assertTrue(app.constant_store.get('Flag'))
        self.assertEqual(app.constant_store.get('Amount'),3)

    def test_mixed_set_readmits_after_actual_before_or_onwrite_callback(self):
        original=_ValueInterpreter.__init__
        for event in ('BeforeWrite','OnWrite'):
            with self.subTest(event=event):
                # Isolate both event variants in independent admitted DBs.
                self.path=self.path.with_name(event+'.sqlite')
                out=[];trace=[]
                app=self.app(
                    'S=Constants.CreateSet("Flag,Text,Amount"); S.Flag=True; S.Text="input"; S.Amount=3; '
                    'Try S.Write(); Except Message("refused"); EndTry;',
                    'Procedure '+event+'(Cancel) Tamper(); EndProcedure',allow_extensions=True)
                store=app.constant_store
                def tamper():
                    store._connection.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
                def init(vm,*args,**kwargs):
                    original(vm,*args,**kwargs)
                    vm.register_function('Tamper',tamper,returns_value=False)
                app.output=out.append
                app.interpreter.output=out.append
                store._connection.set_trace_callback(trace.append)
                try:
                    with patch.object(_ValueInterpreter,'__init__',init):self.assertTrue(app.start())
                finally:
                    store._connection.set_trace_callback(None)
                self.assertEqual(out,['refused'])
                # Tamper ran after earlier staged writes, but no subsequent
                # write proceeds using the previous admission.
                writes=[q for q in trace if q.startswith('INSERT INTO constant_value')]
                self.assertEqual(len(writes),1 if event=='BeforeWrite' else 2)
                self.assertFalse(store.transaction_active)
                self.assertEqual(self.count(),0)
                self.assertTrue(store.has('Flag'))  # rollback restored binding.

    def test_later_manager_uses_module_inventory_changed_by_actual_initializer(self):
        original=_ValueInterpreter.__init__
        for supported in (True,False):
            with self.subTest(supported=supported):
                self.path=self.path.with_name(('supported' if supported else 'unsupported')+'.sqlite')
                app=self.app(
                    'S=Constants.CreateSet("Flag,Text,Amount"); S.Flag=True; S.Text="input"; S.Amount=3; '
                    'Try S.Write(); Except Message("refused"); EndTry;',
                    'AddModule();',allow_extensions=True)
                path='Constants/Amount/Ext/'+('ValueManagerModule.bsl' if supported else 'OtherModule.bsl')
                def add_module():
                    app.files[path]=b'Procedure BeforeWrite(Cancel) Value=9; EndProcedure'
                def init(vm,*args,**kwargs):
                    original(vm,*args,**kwargs)
                    vm.register_function('AddModule',add_module,returns_value=False)
                out=[];app.output=out.append;app.interpreter.output=out.append
                with patch.object(_ValueInterpreter,'__init__',init):self.assertTrue(app.start())
                if supported:
                    self.assertEqual(out,[])
                    self.assertEqual(app.constant_store.get('Amount'),9)
                    self.assertEqual(self.count(),3)
                else:
                    self.assertEqual(out,['refused'])
                    self.assertEqual(self.count(),0)
                self.assertFalse(app.constant_store.transaction_active)

    def test_exported_procedure_byref_and_defaults(self):
        app=self.app('M=Constants.Text.CreateValueManager();X="old";M.Change(X);If X<>"changed" Then Raise "ref";EndIf;If M.Prefix()<>"default" Then Raise "default";EndIf;', 'Procedure Change(V) Export V="changed";EndProcedure Function Prefix(Val P="default") Export Return P;EndFunction')
        app.start()

    def test_exported_fields_are_live_and_writable(self):
        app=self.app('M=Constants.Text.CreateValueManager();M.Counter=5;If M.GetCounter()<>5 Then Raise "bad";EndIf;', 'Var Counter Export; Function GetCounter() Export Return Counter;EndFunction Counter=1;')
        app.start()

    def test_declared_export_does_not_intercept_array_or_compile_unused_manager(self):
        app = self.app(
            'M=Constants.Text.CreateValueManager(); A=New Array; A.Add(1); '
            'X=0; If M.Count(X,,5)<>9 Or X<>4 Or A.Count()<>1 Then Raise "binding"; EndIf;',
            'Function Count(X, Val Start=4, Val EndValue=2) Export '
            'X=Start; Return Start+EndValue; EndFunction',
            {'Constants/Flag/Ext/ValueManagerModule.bsl':
             b'Procedure Invalid() Export X=; EndProcedure'})
        app.start()
        self.assertEqual(self.count(), 0)

    def test_manager_properties_byref_preserve_typed_value(self):
        body='M=Constants.Text.CreateValueManager();M.Value="initial";Change(M.Value);M.Write();'
        app=self.app(body,'')
        # Shared helper lives in the session module to exercise actual external caller.
        from yadinassi.configuration.configuration_source import import_source
        files={item.path:item.content for item in app.source.files};app.close();self.path.unlink()
        files['Ext/SessionModule.bsl']=('Procedure Change(V) V="helper";EndProcedure Procedure SessionParametersSetting(Names) '+body+' EndProcedure').encode()
        app=SourceApplication(import_source(files),scratch_database=self.path);self.addCleanup(app.close)
        app.start();self.assertEqual(app.constant_store.get('Text'),'helper')

    def test_thisobject_calls_own_export_during_initializer(self):
        app=self.app('M=Constants.Text.CreateValueManager();If M.Counter<>7 Then Raise "self";EndIf;', 'Var Counter Export; Procedure Initialize() Export ThisObject.Counter=7;EndProcedure ThisObject.Initialize();')
        app.start()

    def test_export_can_call_standard_write_and_handlers(self):
        app=self.app('M=Constants.Text.CreateValueManager();M.Save("input");', 'Procedure Save(Val V) Export Value=V;ThisObject.Write();EndProcedure Procedure BeforeWrite(Cancel) Value="handler";EndProcedure')
        app.start();self.assertEqual(app.constant_store.get('Text'),'handler')

    def test_private_procedure_not_exported(self):
        app=self.app('M=Constants.Text.CreateValueManager();M.Hidden();','Procedure Hidden() EndProcedure')
        with self.assertRaisesRegex(BSLError,'Метод объекта'):app.start()

    def test_private_field_not_exported(self):
        app=self.app('M=Constants.Text.CreateValueManager();X=M.Hidden;','Var Hidden;Hidden=1;')
        with self.assertRaisesRegex(BSLError,'Поле объекта'):app.start()

    def test_builtin_name_conflict_rejected(self):
        app=self.app('M=Constants.Text.CreateValueManager();','Procedure Write() Export EndProcedure')
        with self.assertRaisesRegex(BSLError,'reserved'):app.start()

    def test_direct_set_includes_initializer_side_writes_in_atomic_unit(self):
        app=self.app('Constants.Text.Set("input");', 'Constants.Flag.Set(True);Procedure BeforeWrite(Cancel) Value="changed";EndProcedure')
        app.start();self.assertTrue(app.constant_store.get('Flag'));self.assertEqual(app.constant_store.get('Text'),'changed')

    def test_set_cancel_rolls_back_initializer_and_primary_write(self):
        app=self.app('Try Constants.Text.Set("input");Except EndTry;', 'Constants.Flag.Set(True);Procedure OnWrite(Cancel) Cancel=True;EndProcedure')
        app.start();self.assertEqual(self.count(),0)

    def test_initializer_exception_rolls_back_side_writes(self):
        app=self.app('Try M=Constants.Text.CreateValueManager();Except EndTry;','Constants.Flag.Set(True);Raise "init failure";')
        app.start();self.assertEqual(self.count(),0)

    def test_public_creation_commits_successful_initializer_only(self):
        app=self.app('M=Constants.Text.CreateValueManager();','Constants.Flag.Set(True);Value="buffer";')
        app.start();self.assertTrue(app.constant_store.get('Flag'))
        with self.assertRaisesRegex(ValueError,'uninitialized'):app.constant_store.get('Text')

    def test_initializer_keeps_external_transaction_uncommitted(self):
        app=self.app('BeginTransaction();M=Constants.Text.CreateValueManager();RollbackTransaction();','Constants.Flag.Set(True);')
        app.start();self.assertEqual(self.count(),0)

    def test_initializer_cannot_commit_owned_transaction(self):
        app=self.app('M=Constants.Text.CreateValueManager();','Constants.Flag.Set(True);CommitTransaction();')
        with self.assertRaises(BSLError):app.start()
        self.assertEqual(self.count(),0)

    def test_caught_initializer_storage_error_cannot_autocommit(self):
        app=self.app('Constants.Text.Set("input");','Try Constants.Date.Get();Except EndTry;Constants.Flag.Set(True);')
        with self.assertRaisesRegex(BSLError,'initialization transaction aborted'):app.start()
        self.assertEqual(self.count(),0)

    def test_recursive_constructor_refused_and_rolled_back(self):
        app=self.app('M=Constants.Text.CreateValueManager();','Constants.Flag.Set(True);M=Constants.Text.CreateValueManager();')
        with self.assertRaisesRegex(BSLError,'recursive'):app.start()
        self.assertEqual(self.count(),0)

    def test_initializer_safe_mode_is_scoped(self):
        app=self.app('M=Constants.Text.CreateValueManager();Constants.Flag.Set(True);','SetSafeMode(True);')
        app.start();self.assertTrue(app.constant_store.get('Flag'))

    def test_initializer_safe_mode_prevents_writes(self):
        app=self.app('M=Constants.Text.CreateValueManager();','SetSafeMode(True);Constants.Flag.Set(True);')
        with self.assertRaisesRegex(BSLError,'safe mode'):app.start()
        self.assertEqual(self.count(),0)

    def test_leaked_failed_manager_is_retired(self):
        leaked=[];original=_ValueInterpreter.__init__
        def init(vm,*args,**kwargs):
            original(vm,*args,**kwargs);vm.register_function('Capture',leaked.append,returns_value=False)
        app=self.app('Try M=Constants.Text.CreateValueManager();Except EndTry;','Capture(ThisObject);Raise "fail";', allow_extensions=True)
        with patch.object(_ValueInterpreter,'__init__',init):app.start()
        self.assertEqual(len(leaked),1);caller=app._session_owner;caller._context_stack.append('server')
        try:
            with self.assertRaisesRegex(ValueError,'failed'):leaked[0].authorize(caller)
        finally:caller._context_stack.pop()

    def test_saved_manager_export_rejects_client(self):
        app=self.app('','Function Answer() Export Return 1;EndFunction');app.start()
        from yadinassi.db.metadata.source_constant_managers import create_manager
        from yadinassi.db.metadata.source_constants_runtime import SourceConstants
        caller=app._session_owner;caller._context_stack.append('server')
        try:
            manager=create_manager(caller,SourceConstants(app),'Text')
        finally:caller._context_stack.pop()
        app.interpreter.variables['saved']=manager
        with self.assertRaisesRegex(BSLError,'owning synchronous server'):app.interpreter.execute('X=Saved.Answer();')

    def test_set_batch_initialization_failure_rolls_back_previous_members(self):
        app=self.app('S=Constants.CreateSet("Flag,Text");S.Flag=True;S.Text="input";Try S.Write();Except EndTry;','Raise "failure";')
        app.start();self.assertEqual(self.count(),0)
