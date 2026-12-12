"""Posting and movement storage without database-wide application quotas."""
from decimal import Decimal
import sqlite3
import unittest
from uuid import UUID, uuid4

from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.db.document.document_backend import DocumentKey
from yadinassi.db.document.document_movements import RecorderMovementRow
from yadinassi.db.sqlite.sqlite_document_posting_state import PostedIntent, read_posted, stage_posted
import test_recorder_movement_storage as movement_fixture
import test_document_posting_state as posted_fixture


class GlobalMovementCapacityTests(unittest.TestCase):
    def setUp(self):
        self.f = movement_fixture.RecorderStorageTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_two_recorders_exceed_former_total_without_global_scans(self):
        f = self.f
        other = DocumentKey(f.db, f.doc, uuid4())
        f.c.execute('INSERT INTO document_record VALUES(?,?)', (str(f.doc), str(other.record_id)))
        pending = []
        for key, count in ((f.key,10001),(other,5000)):
            rows = tuple(RecorderMovementRow(i,True,(Decimal(7),)) for i in range(1,count+1))
            pending.append(f.request(key,rows))
        trace = []
        f.c.set_trace_callback(trace.append)
        try:
            for request in pending: f.port.replace(request)
        finally:
            f.c.set_trace_callback(None)
        self.assertFalse(any('SUM(payload_bytes)' in sql or
                             'SELECT COUNT(*) FROM recorder_partition' in sql for sql in trace))
        self.assertEqual({k: len(part.rows) for k, part in f.port.scan(f.reg)},
                         {f.key: 10001, other: 5000})
        f.port.replace(f.request(other,()))
        self.assertEqual(f.port.read(f.reg,other).rows, ())
        self.assertEqual(f.port.read(f.reg,f.key).rows, pending[0].rows)

    def test_rejected_insert_rolls_back_replacement_not_owner(self):
        f = self.f
        f.port.replace(f.request())
        original = f.port.read(f.reg,f.key)
        f.c.execute('CREATE TEMP TRIGGER refuse_movement BEFORE INSERT ON ' + f.table
                    + " BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError,'fixture failure'):
            f.port.replace(f.request())
        self.assertTrue(f.c.in_transaction)
        self.assertEqual(f.port.read(f.reg,f.key), original)


class GlobalPostedCapacityTests(unittest.TestCase):
    def setUp(self):
        self.f = posted_fixture.PostedStorageTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_more_than_ten_thousand_states_without_global_scans(self):
        f = self.f
        doc = str(f.key.document_id)
        identities = [str(UUID(int=i)) for i in range(1,10001)]
        f.c.executemany('INSERT INTO document_record VALUES(?,?,1)', ((doc,k) for k in identities))
        f.c.executemany('INSERT INTO document_posting_state VALUES(?,?,1,0)',
                        ((doc,k) for k in identities))
        trace=[]
        f.c.set_trace_callback(trace.append)
        try:
            stage_posted(f.c,f.db,PostedIntent(f.key,1,True))
            with self.assertRaises(BackendError):
                stage_posted(f.c,f.db,PostedIntent(f.key,2,False))
        finally:
            f.c.set_trace_callback(None)
        self.assertFalse(any('COUNT(' in sql for sql in trace))
        self.assertEqual(f.c.execute('SELECT COUNT(*) FROM document_posting_state').fetchone()[0],10001)
        self.assertTrue(read_posted(f.c,f.db,f.key))
