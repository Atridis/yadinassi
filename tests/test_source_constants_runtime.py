from contextlib import closing
import contextlib
import io
from pathlib import Path
import tempfile
import sqlite3
import unittest
from test_configuration_source_runtime import source
from test_source_session_parameters import declaration
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError
from yadinassi.cli import main


def package(body):
    xml = declaration('Flag', '<v8:Type>xs:boolean</v8:Type>').replace(b'SessionParameter', b'Constant')
    configuration_xml = source().files[0].content
    configuration_xml = configuration_xml.replace(b'</Configuration>', b'<ChildObjects><Constant>Flag</Constant></ChildObjects></Configuration>')
    return source(extra={'Configuration.xml': configuration_xml, 'Constants/Flag.xml': xml, 'Ext/SessionModule.bsl':
        ('Procedure SessionParametersSetting(Names) ' + body + ' EndProcedure').encode()})


class SourceConstantsRuntimeTests(unittest.TestCase):
    def test_explicit_real_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scratch.sqlite'
            output = []
            app = SourceApplication(package('Constants.Flag.Set(True); Message(Constants.Flag.Get());'),
                                    output=output.append, scratch_database=path)
            try:
                self.assertTrue(app.start())
                self.assertEqual(output, ['Да'])
                self.assertTrue(path.is_file())
                self.assertIs(app.constant_store.get('Flag'), True)
            finally: app.close()
            self.assertTrue(path.is_file())  # Owned artifact is not silently deleted.

    def test_constant_metadata_lookup_has_no_sql_before_data_operations(self):
        with tempfile.TemporaryDirectory() as directory:
            output=[];trace=[]
            app=SourceApplication(package(
                'Message(Constants.Flag.Get()); Message(Constants["Flag"].Get()); '
                'C=Constants.Flag; Message(C.Get()); M=C.CreateValueManager(); M.Read(); Message(M.Value); '
                'S=Constants.CreateSet(); S.Read(); Message(S.Flag);'),
                scratch_database=Path(directory)/'scratch.sqlite',output=output.append)
            try:
                store=app.constant_store
                store.set('Flag',True)
                store._connection.set_trace_callback(trace.append)
                self.assertTrue(app.start())
                store._connection.set_trace_callback(None)
                self.assertEqual(output,['Да']*5)
                self.assertEqual(sum('FROM constant_value' in q for q in trace),5)
                for table in ('sqlite_master','source_binding','constant_schema'):
                    self.assertEqual(sum('FROM '+table in q for q in trace),5)
                self.assertEqual(trace.count('BEGIN'),5)
                self.assertEqual(trace.count('ROLLBACK'),5)
            finally:
                app.close()

    def test_metadata_only_buffers_cannot_bypass_storage_admission(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'scratch.sqlite'
            output=[];trace=[]
            app=SourceApplication(package(
                'C=Constants.Flag; M=C.CreateValueManager(); M.Value=False; '
                'S=Constants.CreateSet("Flag"); S.Flag=True; '
                'Message(M.Value); Message(S.Flag); '
                'Try C.Get(); Except Message("get refused"); EndTry; '
                'Try M.Read(); Except Message("read refused"); EndTry; '
                'Try S.Write(); Except Message("write refused"); EndTry; '
                'Try C.Set(False); Except Message("set refused"); EndTry;'),
                scratch_database=path,output=output.append)
            try:
                store=app.constant_store
                store.set('Flag',True)
                with closing(sqlite3.connect(path)) as db,db:
                    db.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
                store._connection.set_trace_callback(trace.append)
                self.assertTrue(app.start())
                store._connection.set_trace_callback(None)
                self.assertEqual(output,['Нет','Да','get refused','read refused','write refused','set refused'])
                self.assertEqual(sum('FROM constant_value' in q or 'INSERT INTO constant_value' in q for q in trace),0)
                self.assertFalse(store.transaction_active)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute('SELECT value_json FROM constant_value').fetchone(),('["boolean",true]',))
            finally:
                app.close()

    def test_no_implicit_database(self):
        app = SourceApplication(package('Constants.Flag.Get();'))
        try:
            with self.assertRaisesRegex(BSLError, 'scratch database'): app.start()
        finally: app.close()

    def test_safe_frame_cannot_write_database(self):
        with tempfile.TemporaryDirectory() as directory:
            app = SourceApplication(package('SetSafeMode(True); Constants.Flag.Set(True);'),
                                    scratch_database=Path(directory)/'scratch.sqlite')
            try:
                with self.assertRaisesRegex(BSLError, 'safe mode'): app.start()
                with closing(sqlite3.connect(Path(directory)/'scratch.sqlite')) as db, db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM constant_value').fetchone(), (0,))
            finally: app.close()

    def test_existing_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'existing.sqlite'; path.write_bytes(b'owner bytes')
            with self.assertRaises((ValueError, OSError)):
                SourceApplication(package(''), scratch_database=path)
            self.assertEqual(path.read_bytes(), b'owner bytes')

    def test_scratch_cli_requires_source_and_explicit_startup(self):
        for args in (['--source-scratch-db','unused.sqlite'],
                     ['--configuration-source','unused','--source-scratch-db','unused.sqlite']):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit): main(args)

    def test_saved_method_rejects_client_and_foreign_actual_caller(self):
        from yadinassi.db.metadata.source_constants_runtime import SourceConstants
        with tempfile.TemporaryDirectory() as directory:
            app = SourceApplication(package('Constants.Flag.Set(False);'),
                                    scratch_database=Path(directory)/'scratch.sqlite', allow_extensions=True)
            other = SourceApplication(package(''), allow_extensions=True)
            try:
                app.start(); other.start()
                app._session_owner._context_stack.append('server')
                try:
                    manager = SourceConstants(app).member(app._session_owner, 'Flag')
                finally:
                    app._session_owner._context_stack.pop()
                setter = manager.get_member('Set')
                app.interpreter.register_function('CapturedSetter', setter.function, returns_value=False)
                with self.assertRaisesRegex(BSLError, 'owning synchronous server'):
                    app.interpreter.execute('CapturedSetter(True);')
                other._session_owner.register_function('CapturedSetter', setter.function, returns_value=False)
                other._session_owner._context_stack.append('server')
                try:
                    # Direct storage rejects foreign capabilities before invoking
                    # their authorization callbacks; legacy reports a BSL error.
                    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                    direct=other._session_owner.execution_backend=='python-direct'
                    with self.assertRaisesRegex(BoundaryViolation if direct else BSLError,
                                                'foreign source constants' if direct else 'owning synchronous server'):
                        other._session_owner.execute('CapturedSetter(True);')
                finally:
                    other._session_owner._context_stack.pop()
                self.assertIs(app.constant_store.get('Flag'), False)
            finally:
                app.close(); other.close()
