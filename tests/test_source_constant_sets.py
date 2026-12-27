"""Source-owned scalar set buffers; no inferred native defaults or handlers."""
from contextlib import closing
from pathlib import Path
import tempfile
import sqlite3
import unittest
from test_source_constant_store import configuration
from test_source_constants_runtime import package
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.db.metadata.source_constant_store import SourceConstantStore
from yadinassi.db.metadata.source_constants_runtime import SourceConstants, SourceConstantSet, ConstantSetCall
from yadinassi.types.errors import BSLError


class SourceConstantSetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'scratch.sqlite'

    def app(self, body, extra=None, simple=False, *, allow_extensions=False):
        source = package(body) if simple else configuration({
            'Ext/SessionModule.bsl': ('Procedure SessionParametersSetting(Names) ' + body + ' EndProcedure').encode(),
            **(extra or {})})
        app = SourceApplication(source, scratch_database=self.path, allow_extensions=allow_extensions)
        self.addCleanup(app.close)
        return app

    def count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT COUNT(*) FROM constant_value').fetchone()[0]

    def test_explicit_set_write_persists_together(self):
        app = self.app('S = Constants.CreateSet("Flag, Text"); S.Flag = True; S.Text = "saved"; S.Write();')
        app.start()
        self.assertTrue(app.constant_store.get('Flag'))
        self.assertEqual(app.constant_store.get('Text'), 'saved')

    def test_buffer_operations_and_actual_reads_writes_have_separate_admission(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        from yadinassi.db.metadata import source_constant_managers
        from yadinassi.db.metadata.source_constant_managers import SourceConstantValueManager

        app=self.app(
            'S=Constants.CreateSet("Flag,Text"); S.Flag=True; S.Text="saved"; S.Write(); '
            'S.Read(); If Not S.Flag Or S.Text<>"saved" Then Raise "set"; EndIf; '
            'M=Constants.Flag.CreateValueManager(); M.Value=False; M.Write(); M.Read(); '
            'If M.Value Then Raise "manager"; EndIf;')
        statements=[]; calls={}
        connection=app.constant_store._connection
        def track(fn,label):
            def call(receiver,*args,**kwargs):
                start=len(statements)
                result=fn(receiver,*args,**kwargs)
                trace=statements[start:]
                key=label(receiver) if callable(label) else label
                checks=tuple(sum('FROM '+table in sql for sql in trace)
                             for table in ('sqlite_master','source_binding','constant_schema'))
                data=(sum('INSERT INTO constant_value' in sql for sql in trace),
                      sum('FROM constant_value' in sql for sql in trace))
                calls.setdefault(key,[]).append((checks,data))
                return result
            return call

        connection.set_trace_callback(statements.append)
        try:
            with ExitStack() as stack:
                for cls,name,label in (
                    (ConstantSetCall,'invoke',lambda receiver:receiver.operation),
                    (SourceConstantSet,'write_property','set_buffer'),
                    (SourceConstantValueManager,'value_write','manager_buffer'),
                    (source_constant_managers,'create_manager','manager_create'),
                    (source_constant_managers,'write_managers','manager_write'),
                    (SourceConstantStore,'_write_constant_value','data_write'),
                    (SourceConstantStore,'get','data_read'),
                    (SourceConstantStore,'get_many','batch_read'),
                ):
                    stack.enter_context(patch.object(cls,name,track(getattr(cls,name),label)))
                app.start()
        finally:
            connection.set_trace_callback(None)

        for label,expected,count in (
            ('create',((0,0,0),(0,0)),1),
            ('set_buffer',((0,0,0),(0,0)),2),
            ('manager_buffer',((0,0,0),(0,0)),3),
            ('manager_create',((0,0,0),(0,0)),3),
            ('data_write',((0,0,0),(1,0)),3),
            ('data_read',((1,1,1),(0,1)),1),
            ('batch_read',((1,1,1),(0,1)),1),
        ):
            with self.subTest(operation=label):
                self.assertEqual(calls[label],[expected]*count)
        self.assertEqual(calls['manager_write'],[((1,1,1),(2,0)),((3,3,3),(1,0))])
        self.assertFalse(app.constant_store.get('Flag'))
        self.assertEqual(app.constant_store.get('Text'),'saved')

    def test_buffer_changes_do_not_bypass_later_storage_admission(self):
        from yadinassi.db.metadata.source_constant_managers import create_manager, ValueManagerCall

        app=self.app('Constants.Flag.Set(False);')
        app.start()
        caller=app._session_owner
        caller._context_stack.append('server')
        self.addCleanup(caller._context_stack.pop)
        owner=SourceConstants(app)
        receiver=ConstantSetCall(owner,'create').invoke(caller,['Flag'])
        manager=create_manager(caller,owner,'Flag')
        receiver.write_property(caller,'Flag',False)
        manager.value_write(caller,False)

        # Buffer operations are not SQL. A later real data operation must
        # still refuse the modified storage, including when the value is valid.
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
        receiver.write_property(caller,'Flag',True)
        manager.value_write(caller,True)
        self.assertIs(receiver.read_property(caller,'Flag'),True)
        self.assertIs(manager.value_read(caller),True)
        for operation in (
            lambda:ConstantSetCall(receiver,'read').dispatch(caller,[]),
            lambda:ConstantSetCall(receiver,'write').dispatch(caller,[]),
            lambda:ValueManagerCall(manager,'read').invoke(caller,[]),
            lambda:ValueManagerCall(manager,'write').invoke(caller,[]),
            lambda:app.constant_store.set('Flag',True),
        ):
            with self.assertRaisesRegex(ValueError,'binding'):
                operation()
            self.assertFalse(app.constant_store.transaction_active)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT value_json FROM constant_value').fetchone()[0],
                             '["boolean",false]')

    def test_russian_aliases_and_read_refresh(self):
        app = self.app('Константы.Flag.Установить(Истина); Н = Константы.СоздатьНабор("Flag"); Н.Прочитать(); Если Не Н.Flag Тогда ВызватьИсключение "bad"; КонецЕсли; Н.Flag = Ложь; Н.Записать();')
        app.start(); self.assertFalse(app.constant_store.get('Flag'))

    def test_no_argument_selects_all_declared_constants(self):
        app = self.app('S = Constants.CreateSet(); S.Flag = True; S.Write();', simple=True)
        app.start(); self.assertTrue(app.constant_store.get('Flag'))

    def test_external_transaction_not_committed_by_set(self):
        app = self.app('BeginTransaction(); S = Constants.CreateSet("Flag, Text"); S.Flag = True; S.Text = "pending"; S.Write(); If Not TransactionActive() Then Raise "bad"; EndIf; RollbackTransaction();')
        app.start(); self.assertEqual(self.count(), 0)

    def test_read_sees_pending_transaction_values(self):
        app = self.app('BeginTransaction(); Constants.Flag.Set(True); S = Constants.CreateSet("Flag"); S.Read(); If Not S.Flag Then Raise "bad"; EndIf; RollbackTransaction();')
        app.start(); self.assertEqual(self.count(), 0)

    def test_fields_must_all_be_initialized(self):
        app = self.app('S = Constants.CreateSet("Flag,Text"); S.Flag=True; S.Write();')
        with self.assertRaisesRegex(BSLError, 'all selected'): app.start()
        self.assertEqual(self.count(), 0)

    def test_uninitialized_field_read_not_fake_undefined(self):
        app = self.app('S=Constants.CreateSet("Flag"); X=S.Flag;')
        with self.assertRaisesRegex(BSLError, 'uninitialized'): app.start()

    def test_undefined_is_not_coerced(self):
        app = self.app('S=Constants.CreateSet("Flag"); S.Flag=Undefined;')
        with self.assertRaisesRegex(BSLError, 'Boolean'): app.start()
        self.assertEqual(self.count(), 0)

    def test_qualifiers_checked_before_buffer_assignment(self):
        app = self.app('S=Constants.CreateSet("Text"); S.Text="original"; Try S.Text="12345678901234567"; Except EndTry; S.Write();')
        app.start(); self.assertEqual(app.constant_store.get('Text'), 'original')

    def test_read_failure_keeps_previous_buffer(self):
        app = self.app('Constants.Flag.Set(True); S=Constants.CreateSet("Flag,Text"); S.Flag=False; S.Text="buffer"; Try S.Read(); Except EndTry; S.Write();')
        app.start(); self.assertFalse(app.constant_store.get('Flag'))
        self.assertEqual(app.constant_store.get('Text'), 'buffer')

    def test_late_write_blocker_rolls_back_earlier_value(self):
        app = self.app('S=Constants.CreateSet("Flag,Text"); S.Flag=True; S.Text="value"; S.Write();',
                       {'Constants/Text/Ext/ValueManagerModule.bsl': b'Procedure FillCheckProcessing(Cancel, Fields) EndProcedure'})
        with self.assertRaisesRegex(BSLError, 'FillCheckProcessing'): app.start()
        self.assertEqual(self.count(), 0)

    def test_failed_set_inside_transaction_aborts_whole_transaction(self):
        app = self.app('BeginTransaction(); Constants.Flag.Set(False); S=Constants.CreateSet("Flag,Text"); S.Flag=True; S.Text="value"; Try S.Write(); Except EndTry;',
                       {'Constants/Text/Ext/ValueManagerModule.bsl': b'Procedure FillCheckProcessing(Cancel, Fields) EndProcedure'})
        app.start(); self.assertEqual(self.count(), 0)

    def test_index_and_iteration_manager_calls(self):
        app = self.app('Constants["Flag"].Set(True); For Each C In Constants Do C.Set(False); EndDo;', simple=True)
        app.start(); self.assertFalse(app.constant_store.get('Flag'))

    def test_invalid_selections_refused(self):
        for text in ('Flag,flag', 'Flag,', '', 'Unknown', 'Unsupported'):
            with self.subTest(text=text):
                app = SourceApplication(configuration(), scratch_database=self.path.with_name('case'+str(len(text))+text.replace(',', '_')+'.sqlite'))
                try:
                    app.start()
                    # A missing SessionModule has no server owner: use root with explicit context for host-only validation.
                    caller=app.interpreter; caller._context_stack.append('server')
                    with self.assertRaises((ValueError,TypeError)):
                        ConstantSetCall(SourceConstants(app), 'create').invoke(caller, [text])
                finally: app.close()

    def test_closed_and_client_captured_set_methods_denied(self):
        app = self.app('', allow_extensions=True); app.start()
        receiver = SourceConstantSet(SourceConstants(app), ('Flag',))
        marker = ConstantSetCall(receiver, 'read')
        app.interpreter.register_function('CapturedRead', marker.descriptor(), returns_value=False)
        with self.assertRaisesRegex(BSLError, 'owning synchronous server'): app.interpreter.execute('CapturedRead();')
        app.close()
        with self.assertRaises(ValueError): marker.invoke(app.interpreter, [])

    def test_foreign_captured_set_denied(self):
        app = self.app(''); app.start()
        other = SourceApplication(package('')); self.addCleanup(other.close); other.start()
        other._session_owner._context_stack.append('server')
        try:
            with self.assertRaisesRegex(ValueError, 'owning synchronous server'):
                ConstantSetCall(SourceConstantSet(SourceConstants(app), ('Flag',)), 'read').invoke(other._session_owner, [])
        finally: other._session_owner._context_stack.pop()

    def test_safe_mode_denies_create_and_access(self):
        app = self.app('S=Constants.CreateSet("Flag"); SetSafeMode(True); S.Flag=True;')
        with self.assertRaisesRegex(BSLError, 'safe mode'): app.start()
        self.assertEqual(self.count(), 0)

    def test_no_implicit_database(self):
        app = SourceApplication(package('S=Constants.CreateSet("Flag");')); self.addCleanup(app.close)
        with self.assertRaisesRegex(BSLError, 'scratch database'): app.start()

    def test_saved_set_can_be_written_repeatedly(self):
        app = self.app('S=Constants.CreateSet("Flag"); S.Flag=True; S.Write(); S.Flag=False; S.Write();')
        app.start(); self.assertFalse(app.constant_store.get('Flag'))

    def test_store_batch_failure_rolls_back_prior_updates(self):
        store = SourceConstantStore.create(self.path, configuration()); self.addCleanup(store.close)
        store.set('Flag', False)
        with self.assertRaises(TypeError): store.set_many({'Flag': True, 'Text': 42})
        self.assertFalse(store.get('Flag')); self.assertEqual(self.count(), 1)

    def test_client_property_access_denied(self):
        app=self.app(''); app.start()
        receiver=SourceConstantSet(SourceConstants(app), ('Flag',)); receiver.values['flag']=True
        app.interpreter.set_variable('SavedSet', receiver)
        with self.assertRaisesRegex(BSLError, 'owning synchronous server'): app.interpreter.execute('X=SavedSet.Flag;')

    def test_createset_name_conflict_refused_for_direct_call(self):
        from yadinassi.configuration.configuration_source import import_source
        original = package('S=Constants.CreateSet("CreateSet");')
        files = {item.path.replace('Flag', 'CreateSet'): item.content.replace(b'Flag', b'CreateSet') for item in original.files}
        app = SourceApplication(import_source(files), scratch_database=self.path)
        self.addCleanup(app.close)
        with self.assertRaisesRegex(BSLError, 'conflicts with CreateSet'): app.start()
