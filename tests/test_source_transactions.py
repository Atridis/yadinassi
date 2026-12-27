from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from test_source_constant_store import configuration
from test_source_constants_runtime import package
from yadinassi.db.metadata.source_constant_store import SourceConstantStore
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError


class SourceTransactionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)/'scratch.sqlite'

    def store(self):
        store = SourceConstantStore.create(self.path, configuration())
        self.addCleanup(store.close)
        return store

    def app(self, body, *, allow_extensions=False):
        app = SourceApplication(package(body), scratch_database=self.path, allow_extensions=allow_extensions)
        self.addCleanup(app.close)
        return app

    def count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT COUNT(*) FROM constant_value').fetchone()[0]

    def test_multi_constant_commit_and_reopen(self):
        store = self.store(); store.begin_transaction()
        store.set('Flag', True); store.set('Text', 'saved'); store.set('Amount', Decimal('3'))
        self.assertTrue(store.get('Flag')); self.assertEqual(self.count(), 0)
        store.commit_transaction(); self.assertEqual(self.count(), 3)
        store.close()
        reopened = SourceConstantStore.reopen(self.path, configuration()); self.addCleanup(reopened.close)
        self.assertEqual(reopened.get('Text'), 'saved')

    def test_rollback_preserves_previous_values(self):
        store = self.store(); store.set('Flag', False)
        store.begin_transaction(); store.set('Flag', True); store.set('Text', 'temporary')
        store.rollback_transaction(); self.assertFalse(store.get('Flag')); self.assertEqual(self.count(), 1)

    def test_validation_failure_rolls_back_whole_transaction(self):
        store = self.store(); store.begin_transaction(); store.set('Flag', True)
        with self.assertRaises((TypeError, ValueError)): store.set('Text', 1)
        self.assertFalse(store.transaction_active); self.assertEqual(self.count(), 0)

    def test_read_failure_rolls_back_transaction(self):
        store = self.store(); store.begin_transaction(); store.set('Flag', True)
        with self.assertRaises(ValueError): store.get('Text')
        self.assertFalse(store.transaction_active); self.assertEqual(self.count(), 0)

    def test_nested_begin_rejected_without_committing(self):
        store = self.store(); store.begin_transaction(); store.set('Flag', True)
        with self.assertRaisesRegex(ValueError, 'nested'): store.begin_transaction()
        self.assertEqual(self.count(), 0); store.rollback_transaction()

    def test_close_rolls_back(self):
        store = self.store(); store.begin_transaction(); store.set('Flag', True); store.close()
        self.assertEqual(self.count(), 0)

    def test_commit_and_rollback_require_active(self):
        store = self.store()
        for action in (store.commit_transaction, store.rollback_transaction):
            with self.assertRaisesRegex(ValueError, 'no active'): action()

    def test_bsl_commit_aliases(self):
        app = self.app('НачатьТранзакцию(); Constants.Flag.Set(True); ЗафиксироватьТранзакцию();')
        self.assertTrue(app.start()); self.assertEqual(self.count(), 1)

    def test_bsl_rollback_and_status(self):
        app = self.app('If TransactionActive() Then Raise "bad"; EndIf; BeginTransaction(); If Not TransactionActive() Then Raise "bad"; EndIf; Constants.Flag.Set(True); RollbackTransaction();')
        self.assertTrue(app.start()); self.assertEqual(self.count(), 0)

    def test_bsl_transaction_and_registry_use_one_admission_per_snapshot(self):
        from test_source_catalog_records import package as catalog
        from test_source_document_records import package as document
        from test_source_document_sections import package as section
        body=('BeginTransaction(); Message(ConfigurationExtensions.Get().Count()); '
              'CommitTransaction(); Message(ConfigurationExtensions.GetSessionApplicationIssuesInformation().Count()); '
              'BeginTransaction(); RollbackTransaction();')
        for factory,flags in (
            (package,{}),(catalog,{'source_catalog_records':True}),
            (document,{'source_document_records':True}),
            (section,{'source_document_sections':True}),
        ):
            with self.subTest(flags=flags):
                path=self.path.with_name(factory.__module__+'.sqlite')
                out=[];trace=[]
                app=SourceApplication(factory(body),scratch_database=path,output=out.append,**flags)
                self.addCleanup(app.close)
                store=app.constant_store
                store._connection.set_trace_callback(trace.append)
                try:
                    self.assertTrue(app.start())
                finally:
                    store._connection.set_trace_callback(None)
                self.assertEqual(out,['0','0'])
                # Track actual SQL snapshots, not implementation method calls.
                blocks=[];block=None
                for sql in trace:
                    if sql in ('BEGIN','BEGIN IMMEDIATE'):
                        self.assertIsNone(block);block=[sql]
                    elif block is not None:
                        block.append(sql)
                        if sql in ('COMMIT','ROLLBACK'):
                            blocks.append(block);block=None
                self.assertIsNone(block)
                self.assertEqual([b[0] for b in blocks],['BEGIN IMMEDIATE','BEGIN','BEGIN IMMEDIATE'])
                for block,expected in zip(blocks,(3,1,1)):
                    for table in ('sqlite_master','source_binding','constant_schema'):
                        self.assertEqual(sum('FROM '+table in sql for sql in block),expected)
                self.assertEqual(sum('FROM source_binding' in sql for sql in trace),5)
                self.assertEqual(sum('FROM source_extension_registry' in sql for sql in trace),2)
                self.assertEqual(sum('FROM source_extension_issues' in sql for sql in trace),2)
                self.assertFalse(store.transaction_active)
                self.assertFalse(store._connection.in_transaction)

    def test_record_writes_do_not_read_metadata_again_after_dml(self):
        from test_source_catalog_records import package as catalog
        from test_source_document_records import package as document
        from test_source_document_sections import package as section
        for factory,flags,create,field,table,section_code in (
            (catalog,{'source_catalog_records':True},'O=Catalogs.Items.CreateItem();','Code','source_catalog_record',''),
            (document,{'source_document_records':True},'O=Documents.Invoice.CreateDocument(); O.Date=Date(2026,1,1);','Number','source_document_record',''),
            (section,{'source_document_sections':True},'O=Documents.Invoice.CreateDocument(); O.Date=Date(2026,1,1);','Number','source_document_record',
             'R=O.Lines.Add(); R.Flag=True;'),
        ):
            with self.subTest(flags=flags):
                body=(create+section_code+f'O.{field}="A"; O.Write(); O.{field}="B"; O.Write(); '
                      f'BeginTransaction(); O.{field}="C"; O.Write(); RollbackTransaction(); '
                      f'Message(O.Ref.{field});')
                path=self.path.with_name(factory.__module__+'.sqlite')
                out=[];trace=[]
                app=SourceApplication(factory(body),scratch_database=path,output=out.append,**flags)
                self.addCleanup(app.close)
                store=app.constant_store
                store._connection.set_trace_callback(trace.append)
                try:
                    self.assertTrue(app.start())
                finally:
                    store._connection.set_trace_callback(None)
                self.assertEqual(out,['B'])
                blocks=[];block=None
                for sql in trace:
                    if sql=='BEGIN IMMEDIATE':block=[]
                    elif block is not None:
                        block.append(sql)
                        if sql in ('COMMIT','ROLLBACK'):
                            blocks.append(block);block=None
                self.assertEqual(len(blocks),3)
                for block,expected in zip(blocks,(3,3,2)):
                    self.assertEqual(sum(q.startswith(('INSERT INTO '+table,'UPDATE '+table)) for q in block),1)
                    self.assertEqual(sum('FROM source_binding' in q for q in block),expected)
                    if section_code:
                        self.assertEqual(sum(q.startswith('SELECT section_identity,payload') for q in block),1)
                self.assertFalse(store.transaction_active)

    def test_record_write_still_refuses_damaged_binding_before_dml(self):
        from test_source_catalog_records import package as catalog
        from test_source_document_records import package as document
        from test_source_document_sections import package as section
        for factory,flags,create,table in (
            (catalog,{'source_catalog_records':True},'O=Catalogs.Items.CreateItem(); O.Code="A";','source_catalog_record'),
            (document,{'source_document_records':True},'O=Documents.Invoice.CreateDocument(); O.Number="A"; O.Date=Date(2026,1,1);','source_document_record'),
            (section,{'source_document_sections':True},'O=Documents.Invoice.CreateDocument(); O.Number="A"; O.Date=Date(2026,1,1); R=O.Lines.Add(); R.Flag=True;','source_document_record'),
        ):
            with self.subTest(flags=flags):
                path=self.path.with_name(factory.__module__+'.sqlite')
                out=[];trace=[]
                app=SourceApplication(factory(create+'Try O.Write(); Except Message("refused"); EndTry;'),
                                      scratch_database=path,output=out.append,**flags)
                self.addCleanup(app.close)
                store=app.constant_store
                with closing(sqlite3.connect(path)) as db,db:
                    db.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
                store._connection.set_trace_callback(trace.append)
                try:
                    self.assertTrue(app.start())
                finally:
                    store._connection.set_trace_callback(None)
                self.assertEqual(out,['refused'])
                self.assertFalse(any(q.startswith(('INSERT INTO '+table,'UPDATE '+table)) for q in trace))
                self.assertFalse(store.transaction_active)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone(),(0,))

    def test_begin_refuses_tampered_binding_and_releases_writer_lock(self):
        store=self.store()
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
        with self.assertRaisesRegex(ValueError,'binding'):
            store.begin_transaction()
        self.assertFalse(store.transaction_active)
        self.assertFalse(store._connection.in_transaction)
        with closing(sqlite3.connect(self.path,timeout=0)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.rollback()

    def test_begin_does_not_enter_competing_writer_transaction(self):
        store=self.store()
        store._connection.execute("PRAGMA busy_timeout=0")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(sqlite3.OperationalError,'locked'):
                store.begin_transaction()
            self.assertFalse(store.transaction_active)
            self.assertFalse(store._connection.in_transaction)
            db.rollback()
        store.begin_transaction()
        store.set('Flag',True)
        store.commit_transaction()
        self.assertTrue(store.get('Flag'))

    def test_registry_admission_failure_preserves_existing_transaction(self):
        store=self.store();store.begin_transaction()
        store.set('Flag',True)
        store._connection.execute("UPDATE source_binding SET source_sha256=?",('0'*64,))
        with self.assertRaisesRegex(ValueError,'binding'):
            store.require_empty_extension_registry()
        # The prior admission failed before the registry data read; caller
        # still owns the transaction and can roll back its pending mutations.
        self.assertTrue(store.transaction_active)
        store.rollback_transaction()
        self.assertEqual(self.count(),0)

    def test_registry_payload_failure_aborts_existing_transaction(self):
        store=self.store();store.begin_transaction()
        store.set('Flag',True)
        store._connection.execute('INSERT INTO source_extension_registry VALUES(?,?)',('x',b'data'))
        with self.assertRaisesRegex(ValueError,'populated extension registry'):
            store.require_empty_extension_registry()
        self.assertFalse(store.transaction_active)
        self.assertEqual(self.count(),0)

    def test_registry_read_has_no_writer_reservation(self):
        store=self.store()
        with closing(sqlite3.connect(self.path,timeout=0)) as db:
            db.execute("BEGIN IMMEDIATE")
            store.require_empty_extension_registry()
            self.assertFalse(store._connection.in_transaction)
            db.rollback()

    def test_unhandled_exception_rolls_back(self):
        app = self.app('BeginTransaction(); Constants.Flag.Set(True); Raise "stop";')
        with self.assertRaises(BSLError): app.start()
        self.assertEqual(self.count(), 0)

    def test_unfinished_execution_rolls_back(self):
        app = self.app('BeginTransaction(); Constants.Flag.Set(True);')
        with self.assertRaisesRegex(ValueError, 'boundary|unfinished'): app.start()
        self.assertEqual(self.count(), 0)

    def test_no_implicit_database(self):
        app = SourceApplication(package('BeginTransaction();')); self.addCleanup(app.close)
        with self.assertRaisesRegex(BSLError, 'scratch database'): app.start()

    def test_safe_mode_denied(self):
        app = self.app('SetSafeMode(True); BeginTransaction();')
        with self.assertRaisesRegex(BSLError, 'safe mode'): app.start()
        self.assertEqual(self.count(), 0)

    def test_lock_mode_argument_is_not_silently_ignored(self):
        app = self.app('BeginTransaction(Undefined);')
        with self.assertRaisesRegex(BSLError, 'lock modes unsupported'): app.start()

    def test_foreign_and_client_captured_call_denied(self):
        from yadinassi.db.source_transactions import SourceTransactionCall
        app = self.app('', allow_extensions=True); app.start()
        app.interpreter.register_function('Captured', SourceTransactionCall(app, 'begin'), returns_value=False)
        with self.assertRaisesRegex(BSLError, 'owning synchronous server'): app.interpreter.execute('Captured();')

    def test_transfer_guard(self):
        from yadinassi.db.source_transactions import execution
        from yadinassi.db.database_transactions import forbid_transfer
        app = self.app(''); app.start()
        with execution(app):
            app.constant_store.begin_transaction()
            with self.assertRaisesRegex(ValueError, 'boundary'): forbid_transfer(None)
            app.constant_store.rollback_transaction()

    def test_extension_registry_read_preserves_transaction(self):
        store = self.store(); store.begin_transaction(); store.set('Flag', True)
        store.require_empty_extension_registry(); store.set('Text', 'temporary')
        self.assertTrue(store.transaction_active); self.assertEqual(self.count(), 0)
        store.rollback_transaction(); self.assertEqual(self.count(), 0)

    def test_bsl_extension_read_and_caught_error_do_not_commit(self):
        app = self.app('BeginTransaction(); Constants.Flag.Set(True); ConfigurationExtensions.Get(); Try Raise "caught"; Except EndTry; Constants.Flag.Set(False); RollbackTransaction();')
        self.assertTrue(app.start()); self.assertEqual(self.count(), 0)
