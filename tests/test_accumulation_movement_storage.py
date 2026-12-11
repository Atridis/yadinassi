"""Borrowed-connection occurrence storage; no native profile is activated."""
from dataclasses import replace
from datetime import datetime
from decimal import Decimal, localcontext
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

from yadinassi.db.registers.accumulation_movements import (
    AccumulationDirection, AccumulationMovementRow, AccumulationRegisterSchema,
    AccumulationReplacement,
)
from yadinassi.db.catalog.catalog_backend import BackendError, FieldSchema
from yadinassi.db.document.document_backend import DocumentKey
from yadinassi.db.sqlite.sqlite_accumulation_movements import (
    ACCUMULATION_DDL, AccumulationMovementPort, _json, schema_data, accumulation_movement_ddls,
)


class AccumulationStorageTests(unittest.TestCase):
    def setUp(self):
        self.setup_storage()

    def setup_storage(self, *attributes):
        self.c = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.c.close)
        self.c.execute('PRAGMA foreign_keys=ON')
        self.c.execute('CREATE TABLE document_schema(identity TEXT PRIMARY KEY)')
        self.c.execute('CREATE TABLE document_record(document_id TEXT,record_id TEXT,PRIMARY KEY(document_id,record_id))')
        self.db, self.doc, self.reg = uuid4(), uuid4(), uuid4()
        self.schema = AccumulationRegisterSchema(self.reg, 'Stock', (self.doc,),
            (FieldSchema(uuid4(), 'Item', 'string', (8,)),),
            (FieldSchema(uuid4(), 'Quantity', 'number', (10, 2, 'Any')),),
            (FieldSchema(uuid4(), 'Verified', 'boolean'), *attributes))
        from yadinassi.db.sqlite.sqlite_movement_layout import references
        self.table, self.columns = references('accumulation', self.schema)
        for ddl in (*ACCUMULATION_DDL,*accumulation_movement_ddls((self.schema,),None)):
            self.c.execute(ddl)
        self.c.execute('INSERT INTO document_schema VALUES(?)', (str(self.doc),))
        self.c.execute('INSERT INTO accumulation_register_schema VALUES(?,?)',
                       (str(self.reg), _json(schema_data(self.schema))))
        self.c.execute('INSERT INTO accumulation_register_document VALUES(?,?)', (str(self.reg), str(self.doc)))
        self.key = DocumentKey(self.db, self.doc, uuid4())
        self.c.execute('INSERT INTO document_record VALUES(?,?)', (str(self.doc), str(self.key.record_id)))
        self.c.execute('BEGIN')
        self.port = AccumulationMovementPort(self.c, self.db, 1, (self.schema,))
        self.row = AccumulationMovementRow(1, datetime(2026, 1, 2, 3, 4, 5), True,
            AccumulationDirection.RECEIPT, ('A',), (Decimal('7.25'),), (False,))

    def request(self, key=None, rows=None):
        key = self.key if key is None else key
        return AccumulationReplacement(self.reg, key, (self.row,) if rows is None else rows,
                                       self.port.read(self.reg, key).snapshot)

    def other_key(self):
        key = replace(self.key, record_id=uuid4())
        self.c.execute('INSERT INTO document_record VALUES(?,?)', (str(self.doc), str(key.record_id)))
        return key

    def test_round_trip_keeps_period_direction_active_and_all_groups(self):
        rows = (self.row, replace(self.row, line_number=2, active=False,
                                direction=AccumulationDirection.EXPENSE, resources=(Decimal('-0.00'),)))
        request = self.request(rows=rows)
        outcome = self.port.replace(request)
        actual = self.port.read(self.reg, self.key)
        self.assertEqual(actual.rows, rows)
        self.assertIs(type(actual.rows[0].direction), AccumulationDirection)
        self.assertEqual(actual.rows[1].resources[0].as_tuple(), Decimal('0.00').as_tuple())
        self.assertEqual(actual.snapshot, outcome.snapshot)
        self.assertEqual(outcome.row_count, 2)

    def test_identical_dimensions_periods_payloads_are_occurrences_not_unique_keys(self):
        rows = (self.row, replace(self.row, line_number=2))
        self.port.replace(self.request(rows=rows))
        other = self.other_key()
        self.port.replace(self.request(other, rows))
        self.assertEqual(self.port.read(self.reg, self.key).rows, rows)
        self.assertEqual(self.port.read(self.reg, other).rows, rows)
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM ' + self.table).fetchone(), (4,))

    def test_corrupt_movements_rejected_after_write(self):
        request = self.request()
        self.port.replace(request)
        self.c.execute('PRAGMA ignore_check_constraints=ON')
        self.c.execute('UPDATE ' + self.table + ' SET ' + self.columns[1] + '=?', ('wrong',))
        with self.assertRaises(BackendError):
            self.port.read(self.reg, self.key)

    def test_empty_partition_revision_prevents_aba(self):
        original = self.request(rows=())
        self.port.replace(original)
        self.port.replace(self.request(rows=()))
        self.assertEqual(self.port.read(self.reg, self.key).revision, 2)
        with self.assertRaises(BackendError):
            self.port.replace(original)

    def test_stale_snapshot_cannot_replace(self):
        request = self.request()
        self.port.replace(request)
        with self.assertRaises(BackendError) as caught:
            self.port.replace(request)
        self.assertEqual(caught.exception.code, 'conflict')

    def test_outer_rollback_removes_rows_and_partition(self):
        request = self.request()
        self.port.replace(request)
        self.assertTrue(self.c.in_transaction)
        self.c.execute('ROLLBACK')
        self.c.execute('BEGIN')
        self.assertEqual(self.port.read(self.reg, self.key).revision, 0)

    def test_missing_recorder_fk_rolls_back_only_new_partition(self):
        original = self.port.replace(self.request())
        missing = replace(self.key, record_id=uuid4())
        request = self.request(missing)
        with self.assertRaises(sqlite3.IntegrityError):
            self.port.replace(request)
        self.assertTrue(self.c.in_transaction)
        self.assertEqual(self.port.read(self.reg, self.key).snapshot, original.snapshot)
        self.assertEqual(self.port.read(self.reg, missing).revision, 0)

    def test_requires_caller_transaction_and_never_creates_one(self):
        request = self.request()
        self.c.execute('ROLLBACK')
        for action in (lambda: self.port.read(self.reg, self.key),
                       lambda: self.port.scan(self.reg), lambda: self.port.replacement_identity(request),
                       lambda: self.port.replace(request)):
            with self.subTest(action=action), self.assertRaises(BackendError) as caught:
                action()
            self.assertEqual(caught.exception.code, 'closed')
            self.assertFalse(self.c.in_transaction)

    def test_construction_does_not_install_ddl_or_start_transaction(self):
        connection = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(connection.close)
        connection.execute('PRAGMA foreign_keys=ON')
        AccumulationMovementPort(connection, self.db, 1, (self.schema,))
        self.assertEqual(connection.execute('SELECT name FROM sqlite_master').fetchall(), [])
        self.assertFalse(connection.in_transaction)

    def test_foreign_keys_and_exact_constructor_inputs_are_required(self):
        connection = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(connection.close)
        with self.assertRaises(BackendError):
            AccumulationMovementPort(connection, self.db, 1, (self.schema,))
        for generation in (True, 0, -1, 2**63):
            with self.subTest(generation=generation), self.assertRaises(BackendError):
                AccumulationMovementPort(self.c, self.db, generation, (self.schema,))
        with self.assertRaises(BackendError):
            AccumulationMovementPort(self.c, self.db, 1, (self.schema, self.schema))

    def test_database_and_generation_are_snapshot_domains(self):
        snapshot = self.port.read(self.reg, self.key).snapshot
        changed_generation = AccumulationMovementPort(self.c, self.db, 2, (self.schema,))
        self.assertNotEqual(changed_generation.read(self.reg, self.key).snapshot, snapshot)
        other_db = uuid4()
        changed_database = AccumulationMovementPort(self.c, other_db, 1, (self.schema,))
        self.assertNotEqual(changed_database.read(self.reg, replace(self.key, database_id=other_db)).snapshot, snapshot)

    def test_scan_is_bounded_raw_occurrences_including_empty_partitions(self):
        other = self.other_key()
        self.port.replace(self.request())
        self.port.replace(self.request(other, ()))
        result = dict(self.port.scan(self.reg))
        self.assertEqual(result[self.key].rows, (self.row,))
        self.assertEqual(result[other].rows, ())
        self.assertEqual(result[other].revision, 1)

    def test_wrong_schema_definition_or_recorder_binding_is_integrity_error(self):
        self.c.execute("UPDATE accumulation_register_schema SET definition='[]'")
        with self.assertRaises(BackendError):
            self.port.read(self.reg, self.key)
        self.c.execute('UPDATE accumulation_register_schema SET definition=?', (_json(schema_data(self.schema)),))
        self.c.execute('DELETE FROM accumulation_register_document')
        with self.assertRaises(BackendError):
            self.port.read(self.reg, self.key)

    def test_corrupt_physical_scalar_or_payload_size_is_rejected(self):
        self.port.replace(self.request())
        self.c.execute('PRAGMA ignore_check_constraints=ON')
        for column, failed, original in (
                (self.columns[0], 'too long string', 'A'),
                (self.columns[1], 'NaN', 725),
                (self.columns[1], 7.25, 725),
                (self.columns[1], b'wrong', 725),
                (self.columns[2], 2, 0),
                ('payload_bytes', 0, None)):
            if original is None:
                original = self.c.execute('SELECT ' + column + ' FROM ' + self.table).fetchone()[0]
            with self.subTest(column=column, failed=failed):
                sql = 'UPDATE ' + self.table + ' SET ' + column + '=?'
                self.c.execute(sql, (failed,))
                with self.assertRaises(BackendError) as caught:
                    self.port.read(self.reg, self.key)
                self.assertEqual(caught.exception.code, 'integrity')
                self.c.execute(sql, (original,))

    def test_sql_sees_physical_scalar_columns(self):
        from yadinassi.db.sqlite.sqlite_movement_layout import references
        self.port.replace(self.request())
        text, number, boolean = self.columns
        sql = f'SELECT typeof({text}),typeof({number}),{number},typeof({boolean}) FROM {self.table}'
        self.assertEqual(self.c.execute(sql).fetchone(), ('text','integer',725,'integer'))
        wide = replace(self.schema, identity=uuid4(), name='Wide',
                       resources=(replace(self.schema.resources[0], identity=uuid4(),
                                          qualifiers=(38, 2, 'Any')),))
        for ddl in accumulation_movement_ddls((wide,), None):
            self.c.execute(ddl)
        self.c.execute('INSERT INTO accumulation_register_schema VALUES(?,?)',
                       (str(wide.identity), _json(schema_data(wide))))
        self.c.execute('INSERT INTO accumulation_register_document VALUES(?,?)',
                       (str(wide.identity), str(self.doc)))
        port = AccumulationMovementPort(self.c, self.db, 1, (wide,))
        values = (Decimal('-99999999999999999999999999999999999.97'),
                  Decimal('99999999999999999999999999999999999.98'))
        rows = tuple(replace(self.row, line_number=i, resources=(value,))
                     for i, value in enumerate(reversed(values), 1))
        old = port.read(wide.identity, self.key)
        outcome = port.replace(AccumulationReplacement(wide.identity, self.key, rows, old.snapshot))
        actual = port.read(wide.identity, self.key)
        self.assertEqual(actual.rows, rows)
        self.assertEqual(actual.snapshot, outcome.snapshot)
        table, (_, weight, _) = references('accumulation', wide)
        sql = f'SELECT typeof({weight}),line_number FROM {table} ORDER BY {weight}'
        self.assertEqual(self.c.execute(sql).fetchall(), [('blob',2),('blob',1)])
        from yadinassi.db.registers.accumulation_movements import _sum_resource_vectors
        with localcontext() as ambient:
            ambient.prec = 2
            self.assertEqual(_sum_resource_vectors(wide, tuple(r.resources for r in actual.rows), (1,1)),
                             (Decimal('0.01'),))

    def test_corrupt_period_direction_active_or_line_is_rejected(self):
        request = self.request()
        self.port.replace(request)
        self.c.execute('PRAGMA ignore_check_constraints=ON')
        for column, corrupt, original in (('period', '20260230000000', '20260102030405'),
                                          ('direction', 'Receipt', 'receipt'),
                                          ('active', 2, 1), ('line_number', 2, 1)):
            with self.subTest(column=column):
                self.c.execute('UPDATE ' + self.table + ' SET ' + column + '=?', (corrupt,))
                with self.assertRaises(BackendError):
                    self.port.read(self.reg, self.key)
                self.c.execute('UPDATE ' + self.table + ' SET ' + column + '=?', (original,))

    def test_orphaned_recorder_is_not_hidden_on_read_or_scan(self):
        self.port.replace(self.request())
        self.c.execute('PRAGMA defer_foreign_keys=ON')
        self.c.execute('DELETE FROM document_record')
        with self.assertRaises(BackendError):
            self.port.read(self.reg, self.key)
        with self.assertRaises(BackendError):
            self.port.scan(self.reg)

    def test_large_single_movement_survives_write_read_scan_and_new_port(self):
        fields=tuple(FieldSchema(uuid4(), f'Memo{i}', 'string', (65_536,)) for i in range(3))
        self.setup_storage(*fields)
        row=replace(self.row, attributes=(False, *('Ж'*65_536 for _ in fields)))
        self.port.replace(self.request(rows=(row,)))
        self.assertGreater(self.c.execute('SELECT payload_bytes FROM '+self.table).fetchone()[0], 1024*1024)
        reopened=AccumulationMovementPort(self.c,self.db,1,(self.schema,))
        self.assertEqual(reopened.read(self.reg,self.key).rows,(row,))
        self.assertEqual(reopened.scan(self.reg)[0][1].rows,(row,))

    def test_large_partition_is_not_limited_by_total_payload_bytes(self):
        self.setup_storage(FieldSchema(uuid4(), 'Memo', 'string', (4096,)))
        # Each Cyrillic letter occupies six bytes in the canonical persisted
        # payload-size witness but every row is small on its own.
        memo = 'Ж' * 4096
        rows = tuple(replace(self.row, line_number=i, attributes=(False, memo))
                     for i in range(1, 701))
        result = self.port.replace(self.request(rows=rows))
        self.assertGreater(self.c.execute('SELECT SUM(payload_bytes) FROM ' + self.table).fetchone()[0], 16 * 1024 * 1024)
        self.assertEqual(self.port.read(self.reg, self.key).rows, rows)
        key, part = self.port.scan(self.reg)[0]
        self.assertEqual((key, part.snapshot, part.rows), (self.key, result.snapshot, rows))

    def test_rejected_insert_rolls_back_replacement(self):
        original = self.port.replace(self.request())
        self.c.execute('CREATE TEMP TRIGGER refuse_movement BEFORE INSERT ON ' + self.table
                       + " BEGIN SELECT RAISE(ABORT,'fixture failure'); END")
        request = self.request(rows=(self.row, replace(self.row,line_number=2)))
        with self.assertRaisesRegex(sqlite3.IntegrityError,'fixture failure'):
            self.port.replace(request)
        self.assertEqual(self.port.read(self.reg,self.key).snapshot,original.snapshot)

    def test_scan_retains_empty_partitions(self):
        other = self.other_key()
        self.port.replace(self.request(rows=()))
        self.port.replace(self.request(other, ()))
        self.assertEqual({key: part.revision for key,part in self.port.scan(self.reg)},
                         {self.key:1,other:1})

    def test_read_and_scan_reject_invalid_payload_witness(self):
        self.port.replace(self.request())
        self.c.execute('UPDATE '+self.table+' SET payload_bytes=payload_bytes+1')
        with self.assertRaises(BackendError): self.port.read(self.reg,self.key)
        with self.assertRaises(BackendError): self.port.scan(self.reg)

    def test_decimal_round_trip_ignores_host_precision_and_traps(self):
        request = self.request()
        with localcontext() as context:
            context.prec = 1
            context.Emin, context.Emax = -1, 1
            for signal in context.traps:
                context.traps[signal] = True
            self.port.replace(request)
            self.assertEqual(self.port.read(self.reg, self.key).rows, request.rows)

    def test_accumulation_tables_do_not_touch_recorder_ir_storage(self):
        self.c.execute('CREATE TABLE recorder_movement(marker TEXT)')
        self.c.execute("INSERT INTO recorder_movement VALUES('unchanged')")
        self.port.replace(self.request())
        self.assertEqual(self.c.execute('SELECT * FROM recorder_movement').fetchall(), [('unchanged',)])
        columns = {row[1] for row in self.c.execute('PRAGMA table_info(' + self.table + ')')}
        self.assertNotIn('dimension_key', columns)
