"""Private host primitive tests, not native posting or activated profile tests."""
from decimal import Decimal
import sqlite3
import unittest
from uuid import UUID,uuid4
from yadinassi.db.catalog.catalog_backend import BackendError,FieldSchema
from yadinassi.db.document.document_backend import DocumentKey
from yadinassi.db.document.document_movements import RecorderRegisterSchema,RecorderReplacement,RecorderMovementRow
from yadinassi.db.sqlite.sqlite_recorder_movements import RecorderMovementPort,RECORDER_DDL,schema_data,_json,recorder_movement_ddls

class RecorderStorageTests(unittest.TestCase):
    def setUp(self):
        self.setup_storage((FieldSchema(uuid4(),'Amount','number',(10,0,'Any')),))

    def setup_storage(self, fields):
        self.c=sqlite3.connect(':memory:',isolation_level=None);self.addCleanup(self.c.close)
        self.c.execute('PRAGMA foreign_keys=ON')
        self.c.execute('CREATE TABLE document_schema(identity TEXT PRIMARY KEY)')
        self.c.execute('CREATE TABLE document_record(document_id TEXT,record_id TEXT,PRIMARY KEY(document_id,record_id))')
        self.db=uuid4();self.doc=uuid4();self.reg=uuid4()
        self.schema=RecorderRegisterSchema(self.reg,(self.doc,),fields)
        from yadinassi.db.sqlite.sqlite_movement_layout import references
        self.table, self.columns = references('recorder', self.schema)
        for ddl in (*RECORDER_DDL,*recorder_movement_ddls((self.schema,))):self.c.execute(ddl)
        self.c.execute('INSERT INTO document_schema VALUES(?)',(str(self.doc),))
        self.c.execute('INSERT INTO recorder_register_schema VALUES(?,?)',(str(self.reg),_json(schema_data(self.schema,self.db))))
        self.c.execute('INSERT INTO recorder_register_document VALUES(?,?)',(str(self.reg),str(self.doc)))
        self.key=DocumentKey(self.db,self.doc,uuid4())
        self.c.execute('INSERT INTO document_record VALUES(?,?)',(str(self.doc),str(self.key.record_id)))
        self.c.execute('BEGIN')
        self.port=RecorderMovementPort(self.c,self.db,1,(self.schema,))
    def request(self,key=None,rows=None):
        key=key or self.key;snapshot=self.port.read(self.reg,key).snapshot
        return RecorderReplacement(self.reg,key,(RecorderMovementRow(1,True,(Decimal(7),)),) if rows is None else rows,snapshot)
    def test_replace_read_and_new_revision(self):
        req=self.request();out=self.port.replace(req)
        self.assertEqual(self.port.read(self.reg,self.key).rows,req.rows)
        self.assertEqual(self.port.read(self.reg,self.key).snapshot,out.snapshot)
        self.port.replace(self.request(rows=()))
        self.assertEqual(self.port.read(self.reg,self.key).revision,out.revision+1)
    def test_schema_serializes_more_than_256_document_types(self):
        documents=(self.doc,)+tuple(uuid4() for _ in range(256))
        schema=RecorderRegisterSchema(self.reg,documents,self.schema.fields)
        data=schema_data(schema,self.db)
        self.assertIn(str(documents[-1]),_json(data))

    def test_large_single_movement_survives_write_read_and_scan(self):
        fields=tuple(FieldSchema(uuid4(), f'Memo{i}', 'string', (65_536,)) for i in range(3))
        self.setup_storage(fields)
        row=RecorderMovementRow(1,True,('Ж'*65_536,)*3)
        self.port.replace(self.request(rows=(row,)))
        self.assertGreater(self.c.execute('SELECT payload_bytes FROM '+self.table).fetchone()[0], 1024*1024)
        port=RecorderMovementPort(self.c,self.db,1,(self.schema,))
        self.assertEqual(port.read(self.reg,self.key).rows,(row,))
        self.assertEqual(port.scan(self.reg)[0][1].rows,(row,))

    def test_empty_partition_revision_prevents_aba(self):
        before=self.request(rows=());self.port.replace(before)
        after=self.port.read(self.reg,self.key)
        self.assertNotEqual(before.expected_snapshot,after.snapshot)
        with self.assertRaises(BackendError):self.port.replace(before)
    def test_two_recorders_same_register_are_disjoint(self):
        other=DocumentKey(self.db,self.doc,uuid4())
        self.c.execute('INSERT INTO document_record VALUES(?,?)',(str(self.doc),str(other.record_id)))
        left,right=self.request(),self.request(other)
        self.assertNotEqual(self.port.replacement_identity(left),self.port.replacement_identity(right))
        self.port.replace(left);self.port.replace(right)
        self.assertEqual(len(self.port.read(self.reg,other).rows),1)
    def test_missing_recorder_fk_rolls_back_child_journal(self):
        key=DocumentKey(self.db,self.doc,uuid4());req=self.request(key)
        with self.assertRaises(sqlite3.IntegrityError):self.port.replace(req)
        self.assertEqual(self.port.read(self.reg,key).revision,0)
    def test_outer_rollback_removes_rows(self):
        req=self.request();self.port.replace(req)
        self.c.execute('ROLLBACK');self.c.execute('BEGIN')
        self.assertEqual(self.port.read(self.reg,self.key).revision,0)
    def test_requires_owned_transaction(self):
        self.c.execute('ROLLBACK')
        with self.assertRaises(BackendError):self.port.read(self.reg,self.key)
    def test_corrupt_scalar_never_hidden_by_partition_read(self):
        self.port.replace(self.request())
        self.c.execute('PRAGMA ignore_check_constraints=ON')
        self.c.execute('UPDATE ' + self.table + ' SET ' + self.columns[0] + '=?', ('bad',))
        with self.assertRaises(BackendError):self.port.read(self.reg,self.key)

class RecorderJournalTests(RecorderStorageTests):
    def setUp(self):
        super().setUp()
        from types import SimpleNamespace
        from contextlib import contextmanager
        owner=self
        class View:
            _backend=SimpleNamespace(storage_version=8,format_version=13,_recorder_schemas=(owner.schema,))
            database_id=owner.db;configuration_generation=1
            _connection=owner.c
            def __init__(self,operation):self._operation_id=operation;self.closed=False
            def _require(self,write=False):
                if self.closed or not self._connection.in_transaction:raise BackendError('closed')
            @contextmanager
            def _atomic_record(self):
                self._connection.execute('SAVEPOINT root_stage')
                try:
                    yield
                    self._connection.execute('RELEASE root_stage')
                except BaseException:
                    self._connection.execute('ROLLBACK TO root_stage');self._connection.execute('RELEASE root_stage');raise
            def close(self):
                if self._connection.in_transaction:self._connection.execute('ROLLBACK')
                self.closed=True
        self.View=View
    def test_root_batch_assigns_distinct_in_memory_tickets(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.transaction_backend import TransactionRequest
        other=DocumentKey(self.db,self.doc,uuid4())
        self.c.execute('INSERT INTO document_record VALUES(?,?)',(str(self.doc),str(other.record_id)))
        op=uuid4();tx=UnitOfWork(self.View(op))
        tx.stage(TransactionRequest('recorder_replace',self.request()))
        tx.stage(TransactionRequest('recorder_replace',self.request(other)))
        outcomes=tx.commit()
        self.assertEqual(len(outcomes),2)
        self.assertEqual([(r.ticket.operation_id,r.ticket.index) for r in outcomes],[(op,0),(op,1)])
        self.c.execute('BEGIN')
        self.assertEqual(self.port.read(self.reg,self.key).revision,1)
        self.assertEqual(self.port.read(self.reg,other).revision,1)
    def test_outer_stage_failure_keeps_other_partition_and_root_bookkeeping(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.transaction_backend import TransactionRequest
        tx=UnitOfWork(self.View(uuid4()));tx.stage(TransactionRequest('recorder_replace',self.request()))
        missing=DocumentKey(self.db,self.doc,uuid4())
        with self.assertRaises(BackendError):tx.stage(TransactionRequest('recorder_replace',self.request(missing)))
        self.assertEqual(len(tx.requests),1)
        self.assertEqual(self.port.read(self.reg,self.key).revision,1)
        tx.rollback()
        self.c.execute('BEGIN');self.assertEqual(self.port.read(self.reg,self.key).revision,0)
    def test_same_partition_repeated_write_requires_fresh_snapshot(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.transaction_backend import TransactionRequest
        tx=UnitOfWork(self.View(uuid4()));old=self.request();tx.stage(TransactionRequest('recorder_replace',old))
        with self.assertRaises(BackendError):tx.stage(TransactionRequest('recorder_replace',old))
        tx.stage(TransactionRequest('recorder_replace',self.request(rows=())))
        self.assertEqual(self.port.read(self.reg,self.key).rows,())
        self.assertEqual(len(tx.requests),2)
        tx.rollback()
    def test_unactivated_backend_refuses_before_recorder_table_access(self):
        from types import SimpleNamespace
        from yadinassi.db.sqlite.sqlite_transactions import _recorder_port
        with self.assertRaises(BackendError):_recorder_port(SimpleNamespace(_backend=SimpleNamespace()))
    def test_fresh_only_profile_cannot_enter_additive_update_planner(self):
        from unittest.mock import patch,Mock
        from yadinassi.db.sqlite.sqlite_configuration_update import prepare
        backend=Mock(format_version=13,activated=True)
        with patch('yadinassi.configuration.configuration_evolution.canonical',return_value=object()), patch('yadinassi.db.sqlite.sqlite_catalog.SQLiteCatalogBackend',return_value=backend), patch('yadinassi.db.sqlite.sqlite_migration_plan._open') as writer:
            with self.assertRaises(BackendError):prepare('unused',object(),maintenance=True)
            backend.begin_read.assert_not_called();writer.assert_not_called()
            backend.close.assert_called_once()
    def test_group_savepoint_rolls_back_rows_and_all_root_journal_fields(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.transaction_backend import TransactionRequest
        tx=UnitOfWork(self.View(uuid4()))
        with self.assertRaises(RuntimeError):
            with tx.savepoint():
                tx.stage(TransactionRequest('recorder_replace',self.request()))
                raise RuntimeError('handler cancelled')
        self.assertEqual(tx.requests,());self.assertEqual(tx._results,())
        self.assertEqual(tx._identities,frozenset())
        self.assertEqual(self.port.read(self.reg,self.key).rows,())
        tx.stage(TransactionRequest('recorder_replace',self.request()));self.assertEqual(len(tx.commit()),1)
    def test_commit_inside_operation_group_is_forbidden(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.transaction_backend import TransactionRequest
        tx=UnitOfWork(self.View(uuid4()))
        with tx.savepoint():
            tx.stage(TransactionRequest('recorder_replace',self.request()))
            with self.assertRaises(BackendError):tx.commit()
        self.assertEqual(len(tx.commit()),1)
    def test_posted_state_requires_document_write_in_same_root(self):
        from yadinassi.db.sqlite.sqlite_transactions import UnitOfWork
        from yadinassi.db.sqlite.sqlite_document_posting_state import PostedIntent
        from yadinassi.db.transaction_backend import TransactionRequest
        tx=UnitOfWork(self.View(uuid4()))
        with self.assertRaises(BackendError):tx.stage(TransactionRequest('document_set_posted',PostedIntent(self.key,1,True)))
        self.assertEqual(tx.requests,())
    def test_catalog_reference_dimension_is_not_part_of_this_recorder_profile(self):
        from dataclasses import replace
        schema=replace(self.schema,name='Rows',dimension_count=1,
                       fields=(FieldSchema(uuid4(),'Warehouse','catalog_ref',(),uuid4()),))
        # Refuse the schema before any movement exists: neither empty nor live
        # CatalogRefs can enter a recorder partition in the scalar profile.
        with self.assertRaises(BackendError) as error:
            RecorderMovementPort(self.c,self.db,1,(schema,))
        self.assertEqual(error.exception.code,'unsupported')

    def test_dimension_collision_between_recorders_rolls_back_only_new_partition(self):
        from dataclasses import replace
        schema=replace(self.schema,name='Rows',dimension_count=1)
        self.c.execute('DROP TABLE ' + self.table)
        for ddl in recorder_movement_ddls((schema,)):self.c.execute(ddl)
        self.c.execute('UPDATE recorder_register_schema SET definition=?',(_json(schema_data(schema,self.db)),))
        self.port=RecorderMovementPort(self.c,self.db,1,(schema,))
        other=DocumentKey(self.db,self.doc,uuid4());self.c.execute('INSERT INTO document_record VALUES(?,?)',(str(self.doc),str(other.record_id)))
        initial=(RecorderMovementRow(1,True,(Decimal('-0'),)),)
        self.port.replace(self.request(rows=initial))
        same=(RecorderMovementRow(1,True,(Decimal('0'),)),)
        with self.assertRaises(sqlite3.IntegrityError):self.port.replace(self.request(other,same))
        first=self.port.read(self.reg,self.key).rows
        self.assertEqual(len(first),1);self.assertFalse(first[0].values[0].is_signed())
        self.assertEqual(self.port.read(self.reg,other).rows,())
        unique=(RecorderMovementRow(1,True,(Decimal(8),)),)
        self.port.replace(self.request(other,unique));self.assertEqual(self.port.read(self.reg,other).rows,unique)
