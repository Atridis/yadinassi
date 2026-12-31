from decimal import Decimal, Inexact, Rounded, getcontext, localcontext
from operator import eq, ge, gt, le, lt, ne
import sqlite3
import unittest
from uuid import UUID

from yadinassi.db.catalog.catalog_backend import BackendError, FieldSchema
from yadinassi.db.sqlite.sqlite_typed_rows import attribute_definitions, encode_number, decode_number


class ScaledNumberTests(unittest.TestCase):
    def field(self, precision, scale, sign='Any'):
        return FieldSchema(UUID(int=1),'Amount','number',(precision,scale,sign))

    def test_integer_exact_scale_and_validation(self):
        field = self.field(18,2)
        with localcontext() as context:
            context.prec = 2
            value = Decimal('9999999999999999.99')
            raw = encode_number(value,field)
            self.assertIs(type(raw),int)
            self.assertEqual(raw,999999999999999999)
            self.assertEqual(decode_number(raw,field).as_tuple(),value.as_tuple())
            self.assertEqual(encode_number(Decimal('1.2300'),field),123)
            self.assertEqual(encode_number(Decimal('-0.00'),field),0)
        for value in ('0.001','10000000000000000.00','Infinity','NaN','1E+10000'):
            with self.subTest(value=value), self.assertRaisesRegex(BackendError,'invalid_input'):
                encode_number(Decimal(value),field)
        for raw in (True, '1', 10**18, 1.0, None):
            with self.subTest(raw=raw), self.assertRaisesRegex(BackendError,'integrity'):
                decode_number(raw,field)

    def test_physical_number_tags_keep_exact_fixed_point_text(self):
        from yadinassi.db.sqlite.sqlite_typed_rows import PhysicalFields, decode_typed_columns

        ambient_flags = dict(getcontext().flags)
        with localcontext() as context:
            context.prec = 2
            # Decimal flags are sticky and localcontext copies them. Test only
            # flags raised by the codec, not by earlier tests in the same process.
            context.clear_flags()
            context.traps[Inexact] = context.traps[Rounded] = True
            for precision in range(1,39):
                high = 10**precision-1
                for scale in range(precision+1):
                    for sign in ('Any','Nonnegative'):
                        field = self.field(precision,scale,sign)
                        schema = PhysicalFields((field,))
                        coefficients = (0,1,high,-1,-high) if sign=='Any' else (0,1,high)
                        for coefficient in coefficients:
                            raw = (coefficient if precision<=18 else
                                   (coefficient+(1<<127)).to_bytes(16,'big'))
                            expected = Decimal(f'{coefficient}e-{scale}')
                            self.assertEqual(decode_typed_columns((raw,),schema),
                                             [['n',format(expected,'f')]])
                            self.assertEqual(decode_number(raw,field).as_tuple(),
                                             expected.as_tuple())
            self.assertFalse(any(context.flags.values()))

        for precision in (18,19):
            schema = PhysicalFields((self.field(precision,2,'Nonnegative'),))
            invalid = (True,None,'1',1.0,b'123',b'\xff'*16,
                       -1,10**18) if precision==18 else (
                           True,None,'1',1.0,0,b'123',b'\xff'*16,
                           ((1<<127)-1).to_bytes(16,'big'))
            for raw in invalid:
                with self.subTest(precision=precision,raw=raw),self.assertRaisesRegex(
                        BackendError,'integrity'):
                    decode_typed_columns((raw,),schema)
        self.assertEqual(dict(getcontext().flags),ambient_flags)

    def test_scaled_predicates_match_sqlite_at_integer_blob_boundary(self):
        from yadinassi.db.sqlite.sqlite_catalog_numbers import comparison

        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.execute('CREATE TABLE cells(v, i INTEGER)')
        for precision in (18, 19):
            for sign in ('Any', 'Nonnegative'):
                field = self.field(precision, 2, sign)
                limit = 10**precision - 1
                coefficients = [-limit, -1, 0, 1, limit] if sign == 'Any' else [0, 1, limit]
                values = [Decimal(f'{c}e-2') for c in coefficients]
                conn.execute('DELETE FROM cells')
                conn.executemany('INSERT INTO cells VALUES(?,?)',
                                 ((encode_number(v, field), i) for i, v in enumerate(values)))
                for op, compare in (('eq', eq), ('ne', ne), ('lt', lt), ('le', le), ('gt', gt), ('ge', ge)):
                    for operand in (*values, Decimal('-0.005'), Decimal('0.005'),
                                    Decimal('-1E-999999999'), Decimal('1E-999999999'),
                                    Decimal('-1E+999999999'), Decimal('1E+999999999')):
                        with self.subTest(precision=precision, sign=sign, op=op, operand=operand):
                            where, args = comparison('v', field, op, operand)
                            if args:
                                self.assertIs(type(args[0]), int if precision == 18 else bytes)
                            self.assertEqual(list(conn.execute('SELECT i FROM cells WHERE '+where+' ORDER BY i', args)),
                                             [(i,) for i, v in enumerate(values) if compare(v, operand)])
                if sign == 'Any':
                    negative = -1 if precision == 18 else ((1 << 127) - 1).to_bytes(16, 'big')
                    self.assertEqual(comparison('v', field, 'lt', Decimal('-0.005')), ('(v <= ?)', (negative,)))

    def test_wide_is_exact_and_sorts_with_sqlites_native_blob_order(self):
        narrow,wide = self.field(18,0),self.field(38,17)
        values = tuple(map(Decimal,(
            '-999999999999999999999.12345678901234567', '-2', '-0.00000000000000001',
            '0', '0.00000000000000001', '2', '999999999999999999999.12345678901234567')))
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        names = attribute_definitions((wide,),None)
        conn.execute('CREATE TABLE wide('+names[0]+')')
        conn.executemany('INSERT INTO wide VALUES(?)',((encode_number(value,wide),) for value in reversed(values)))
        ordered = conn.execute('SELECT typeof('+names[0].split()[0]+'),* FROM wide ORDER BY '+names[0].split()[0]).fetchall()
        self.assertEqual(tuple(kind for kind,_ in ordered),('blob',)*len(values))
        self.assertEqual(tuple(decode_number(value,wide) for _,value in ordered),values)
        self.assertTrue(all(len(value)==16 for _,value in ordered))
        conn.execute('CREATE TABLE narrow('+attribute_definitions((narrow,),None)[0]+')')
        conn.execute('INSERT INTO narrow VALUES(?)',(encode_number(Decimal(2),narrow),))
        self.assertEqual(conn.execute('SELECT typeof('+names[0].split()[0]+'),* FROM narrow').fetchone(),('integer',2))


class PhysicalDateTests(unittest.TestCase):
    def test_canonical_dates_keep_calendar_and_lexical_boundaries(self):
        from datetime import datetime
        from yadinassi.db.sqlite.sqlite_catalog import _decode, _encode

        field = FieldSchema(UUID(int=1),'Date','datetime',('DateTime',))
        database = UUID(int=2)
        for value in (datetime.min, datetime(1,2,3,4,5,6), datetime(2000,2,29,23,59,59),
                      datetime(9999,12,31,23,59,59)):
            raw = _encode(value,field,database)
            self.assertEqual(_decode(raw,field,database),value)
        for text in ('00000101000000','19000229000000','20240230000000',
                     '20240101240000','20240101006000','20240101000060',
                     '2024010100000','202401010000000','2024010100000 ',
                     '202401010000+1','202401010000 1','202401010000٠١',
                     '２０２４０１０１００００００'):
            with self.subTest(text=text), self.assertRaisesRegex(BackendError,'integrity'):
                _decode(['d',text],field,database)
        wrong = FieldSchema(UUID(int=3),'Amount','number',(12,2,'Any'))
        with self.assertRaisesRegex(BackendError,'integrity'):
            _decode(['d','20240101000000'],wrong,database)
