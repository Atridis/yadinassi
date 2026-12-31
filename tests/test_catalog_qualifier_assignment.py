"""Authored qualifier/atomicity tests; not CatalogObject native observations."""
from contextlib import closing, contextmanager
from dataclasses import replace
import decimal
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from yadinassi import Interpreter
from yadinassi.db.catalog.catalog_backend import (BackendError, CatalogDraft, CatalogKey,
    CatalogSchema, FieldSchema, TabularRow, TabularSectionRows, TabularSectionSchema)
from yadinassi.db.catalog.catalog_qualifiers import (normalize_string, normalize_number,
    validate_string)
from yadinassi.configuration.configuration_xml import ConfigurationImport, ConfigurationFile, import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend, _View, _encode, _decode, _json
from yadinassi.db.sqlite.sqlite_catalog_layout import quote_identifier
from catalog_sections_fixture import configuration_files_with_sections


@contextmanager
def _sqlite_mutation(path):
    # sqlite3.Connection.__exit__ ends a transaction but does not close the
    # underlying handle. Close deterministically before TemporaryDirectory cleanup.
    with closing(sqlite3.connect(path)) as connection, connection:
        yield connection


class ScalarQualifierTests(unittest.TestCase):
    def test_utf16_variable_truncation_and_strict_validation(self):
        for text, length, expected in [('abcdef', 3, 'abc'), ('Я😀AB', 3, 'Я😀'),
                ('😀z', 2, '😀'), ('abc', 0, ''), ('', 3, ''), ('a\x00bc', 3, 'a\x00b'),
                ('e\u0301x', 1, 'e'), ('e\u0301x', 2, 'e\u0301')]:
            with self.subTest(text=text, length=length):
                self.assertEqual(normalize_string(text, length), expected)
                validate_string(expected, length)
                self.assertEqual(normalize_string(expected, length), expected)
        with self.assertRaises(ValueError): validate_string('😀', 1)

    def test_split_surrogate_and_malformed_suffix_are_never_replaced(self):
        for text, length in [('Я😀Z', 2), ('😀', 1), ('x\ud800', 1),
                             ('\udfff', 3), ('\ud83d\ude00', 2)]:
            with self.subTest(text=repr(text)), self.assertRaises(UnicodeError):
                normalize_string(text, length)

    def test_long_input_is_truncated_to_field_width(self):
        text = 'Я😀' + 'a' * 70_000
        self.assertEqual(normalize_string(text, 3), 'Я😀')
        with self.assertRaises(UnicodeError):
            normalize_string(text + '\ud800', 3)
        with self.assertRaisesRegex(ValueError, 'String length'):
            validate_string(text, 3)
        for value in (None, True, 123, Decimal(1), b'abc'):
            with self.subTest(value=value), self.assertRaises(TypeError):
                normalize_string(value, 3)
        for length in (True, -1, 65537, Decimal(3), '3'):
            with self.subTest(length=length), self.assertRaises(ValueError):
                normalize_string('x', length)

    def test_number_half_up_saturation_sign_and_fraction_only(self):
        examples = [('1.235', '1.24'), ('1.245', '1.25'), ('-1.245', '-1.25'),
                    ('999.995', '999.99'), ('1000', '999.99'), ('-1000', '-999.99'),
                    ('12.344', '12.34'), ('-0.005', '-0.01'), ('-0.004', '0')]
        for source, expected in examples:
            with self.subTest(source=source):
                actual = normalize_number(Decimal(source), (5, 2, 'Any'))
                self.assertEqual(actual, Decimal(expected))
                self.assertEqual(normalize_number(actual, (5, 2, 'Any')), actual)
        self.assertEqual(normalize_number(Decimal('-1.235'), (5, 2, 'Nonnegative')), 0)
        self.assertEqual(normalize_number(Decimal('1.5'), (1, 1, 'Any')), Decimal('.9'))
        self.assertEqual(normalize_number(Decimal('9.5'), (1, 0, 'Any')), 9)

    def test_extreme_exponents_are_bounded_and_zero_sign_is_preserved(self):
        for text, expected in [('1E+999999999', '999.99'), ('-1E+999999999', '-999.99'),
                               ('1E-999999999', '0'), ('-1E-999999999', '0')]:
            self.assertEqual(normalize_number(Decimal(text), (5, 2, 'Any')), Decimal(expected))
        for sign in (0, 1):
            value = Decimal((sign, (0,), -999999999))
            self.assertEqual(normalize_number(value, (5, 2, 'Any')).as_tuple(),
                             Decimal((sign, (0,), -2)).as_tuple())

    def test_ambient_decimal_context_has_no_effect_or_flags(self):
        with decimal.localcontext() as context:
            context.prec = 1; context.rounding = decimal.ROUND_DOWN
            context.Emin = -1; context.Emax = 1
            for signal in context.traps: context.traps[signal] = True
            context.clear_flags()
            field = FieldSchema(uuid4(), 'Amount', 'number', (5, 2, 'Any'))
            for source, expected in [('1.245', '1.25'), ('999.995', '999.99'), ('-0.004', '0.00')]:
                value = normalize_number(Decimal(source), field.qualifiers)
                self.assertEqual(_encode(value, field, uuid4()), ['n', expected])
            self.assertFalse(any(context.flags.values()))

    def test_number_exact_type_finiteness_and_qualifier_limits(self):
        for value in (True, 1, 1.25, '1.25', None, Decimal('NaN'), Decimal('sNaN'), Decimal('Infinity')):
            with self.subTest(value=repr(value)), self.assertRaises((TypeError, ValueError)):
                normalize_number(value, (5, 2, 'Any'))
        self.assertEqual(normalize_number(Decimal('1' * 10_000), (5, 2, 'Any')), Decimal('999.99'))
        self.assertEqual(normalize_number(Decimal('1.235' + '0' * 10_000), (5, 2, 'Any')), Decimal('1.24'))
        for qualifiers in ((True, 2, 'Any'), (5, True, 'Any'), (39, 2, 'Any'),
                           (5, 6, 'Any'), (0, 0, 'Any'), (5, 2, 'Unknown'), [5, 2, 'Any']):
            with self.subTest(qualifiers=qualifiers), self.assertRaises(ValueError):
                normalize_number(Decimal(1), qualifiers)

    def test_hostile_default_and_current_decimal_context_are_untouched(self):
        default = decimal.DefaultContext; saved = default.copy()
        attributes = ('prec', 'rounding', 'Emin', 'Emax', 'capitals', 'clamp', 'flags', 'traps')
        try:
            with decimal.localcontext() as current:
                for context in (default, current):
                    context.prec = 1; context.rounding = decimal.ROUND_DOWN
                    context.Emin = 0; context.Emax = 0; context.clamp = 1
                    for signal in context.traps: context.traps[signal] = True
                    context.clear_flags(); context.flags[decimal.Inexact] = True
                snapshots = [context.copy() for context in (default, current)]
                field = FieldSchema(uuid4(), 'Amount', 'number', (5, 2, 'Any'))
                for source, expected in [('1.245', '1.25'), ('999.995', '999.99'), ('-0', '-0.00')]:
                    value = normalize_number(Decimal(source), field.qualifiers)
                    self.assertEqual(_encode(value, field, uuid4()), ['n', expected])
                for scale in (0, 19, 38):
                    field = FieldSchema(uuid4(), 'Wide', 'number', (38, scale, 'Any'))
                    maximum = Decimal((0, (9,) * 38, -scale))
                    actual = normalize_number(Decimal('1E+999999999'), field.qualifiers)
                    self.assertEqual(actual, maximum)
                    self.assertEqual(_encode(actual, field, uuid4()), ['n', format(maximum, 'f')])
                for context, snapshot in zip((default, current), snapshots):
                    for attribute in attributes:
                        self.assertEqual(getattr(context, attribute), getattr(snapshot, attribute))
        finally:
            for attribute in attributes: setattr(default, attribute, getattr(saved, attribute))

    def test_storage_number_codec_exact_coefficient_and_signed_zero(self):
        database = uuid4()
        with decimal.localcontext() as context:
            context.prec = 1
            context.rounding = decimal.ROUND_UP
            context.Emin = context.Emax = 0
            for signal in context.traps: context.traps[signal] = True
            context.clear_flags()
            for precision, scale in ((18, 0), (19, 2), (38, 38)):
                maximum = Decimal((0, (9,) * precision, -scale))
                smallest = Decimal((0, (1,), -scale))
                for sign in ('Any', 'Nonnegative'):
                    field = FieldSchema(uuid4(), 'Amount', 'number', (precision, scale, sign))
                    max_text = ('9'*(precision-scale) or '0') + ('.'+'9'*scale if scale else '')
                    min_text = '0.'+'0'*(scale-1)+'1' if scale else '1'
                    zero_text = '0'+('.'+'0'*scale if scale else '')
                    values = [(maximum, max_text), (smallest, min_text),
                              (Decimal('-0E+999999999'), '-'+zero_text),
                              (Decimal('0E-999999999'), zero_text),
                              (Decimal(min_text+'0' if scale else min_text+'.0'), min_text)]
                    if sign == 'Any':
                        values.extend([(maximum.copy_negate(), '-'+max_text),
                                       (smallest.copy_negate(), '-'+min_text)])
                    for value, expected in values:
                        with self.subTest(field=field.qualifiers, value=value):
                            self.assertEqual(_encode(value, field, database), ['n', expected])
                            self.assertEqual(_decode(['n', expected], field, database).as_tuple(),
                                             Decimal(expected).as_tuple())
                    invalid = [Decimal('1E+999999999'), Decimal('1E-999999999'),
                               Decimal((0, (1,), precision-scale)),
                               Decimal((0, (1,), -scale-1))]
                    if sign == 'Nonnegative':
                        invalid.append(smallest.copy_negate())
                    for value in invalid:
                        with self.subTest(field=field.qualifiers, value=value), self.assertRaisesRegex(
                                BackendError, 'invalid_input'):
                            _encode(value, field, database)
            self.assertFalse(any(context.flags.values()))

    def test_numeric_decode_keeps_exact_canonical_text_and_sign(self):
        database = uuid4()
        for precision, scale in ((2,0),(3,2),(3,3),(38,38)):
            for sign in ('Any','Nonnegative'):
                field = FieldSchema(uuid4(),'Amount','number',(precision,scale,sign))
                for value in (Decimal('-0'),Decimal(0),Decimal((0,(9,)*precision,-scale))):
                    encoded = _encode(value,field,database)
                    self.assertEqual(_decode(encoded,field,database).as_tuple(),
                                     Decimal(encoded[1]).as_tuple())
        field = FieldSchema(uuid4(),'Amount','number',(3,2,'Nonnegative'))
        for text in ('+1.00','01.00','1.0','1.000','1.','1','1e0','1_0.00',' 1.00',
                     '1.00 ','١.00','１.00','10.00','-1.00','NaN','Infinity','0E-2'):
            with self.subTest(text=text), self.assertRaisesRegex(BackendError,'integrity'):
                _decode(['n',text],field,database)
        field = FieldSchema(uuid4(),'Amount','number',(3,3,'Any'))
        with self.assertRaisesRegex(BackendError,'integrity'):
            _decode(['n','1.000'],field,database)

    def test_catalog_reference_decode_keeps_canonical_identity(self):
        database = uuid4()
        target = UUID('12345678-9abc-def0-1111-222233334444')
        record = UUID('abcd1234-5678-9abc-def0-123456789abc')
        field = FieldSchema(uuid4(),'Owner','catalog_ref',target_catalog_id=target)
        for identity in (record,UUID(int=0)):
            key = CatalogKey(database,target,identity)
            self.assertEqual(_decode(_encode(key,field,database),field,database),key)

        valid = ['r',str(target),str(record)]
        wrong_field = FieldSchema(uuid4(),'Owner','number',(12,2,'Any'))
        with self.assertRaisesRegex(BackendError,'integrity'):
            _decode(valid,wrong_field,database)
        for wrong in (str(uuid4()),target.hex,str(target).upper(),'{'+str(target)+'}',
                      'urn:uuid:'+str(target),'broken',None):
            with self.subTest(target=wrong),self.assertRaisesRegex(BackendError,'integrity'):
                _decode(['r',wrong,str(record)],field,database)
        for wrong in (record.hex,str(record).upper(),'{'+str(record)+'}',
                      'urn:uuid:'+str(record),'broken',None):
            with self.subTest(record=wrong),self.assertRaisesRegex(BackendError,'integrity'):
                _decode(['r',str(target),wrong],field,database)

    def test_text_boolean_decode_keeps_strict_tags_types_and_qualifiers(self):
        database = uuid4()
        text = FieldSchema(uuid4(),'Text','string',(3,))
        boolean = FieldSchema(uuid4(),'Active','boolean')

        class Text(str):
            pass

        for encoded,field,expected in ((['s',''],text,''),
                (['s','Я😀'],text,'Я😀'),(['s','a\x00b'],text,'a\x00b'),
                (['b',True],boolean,True),(['b',False],boolean,False),
                ([Text('s'),'abc'],text,'abc'),([Text('b'),True],boolean,True)):
            with self.subTest(encoded=encoded):
                actual = _decode(encoded,field,database)
                self.assertIs(type(actual),type(expected))
                self.assertEqual(actual,expected)
        for encoded,field in ((['s','😀😀'],text),(['s','\ud800'],text),
                (['s',Text('abc')],text),(['s',True],text),(['s',b'abc'],text),
                (['b',1],boolean),(['b',0],boolean),(['b','False'],boolean),
                (['b',None],boolean),(['s',False],boolean),(['b','abc'],text),
                (['s','abc'],replace(text,qualifiers=())),
                (['s','abc'],replace(text,qualifiers=(True,))),
                (['s','abc'],replace(text,qualifiers=(3,3))),
                (['s','abc'],replace(text,qualifiers=(-1,)))):
            with self.subTest(encoded=repr(encoded),field=field),self.assertRaisesRegex(
                    BackendError,'integrity'):
                _decode(encoded,field,database)

    def test_storage_codecs_remain_strict_not_normalizing(self):
        number = FieldSchema(uuid4(), 'Amount', 'number', (5, 2, 'Nonnegative'))
        text = FieldSchema(uuid4(), 'Text', 'string', (3,))
        for value, field in [(Decimal('1.234'), number), (Decimal('-1'), number),
                             (Decimal('1000'), number), ('four', text), ('😀😀', text)]:
            with self.subTest(value=value), self.assertRaisesRegex(BackendError, 'invalid_input'):
                _encode(value, field, uuid4())
        for encoded, field in [(['n', '1.234'], number), (['n', '-1.00'], number),
                               (['n', '1.230'], number), (['s', 'four'], text), (['s', '😀😀'], text)]:
            with self.subTest(encoded=encoded), self.assertRaisesRegex(BackendError, 'integrity'):
                _decode(encoded, field, uuid4())


class RuntimeQualifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'qualifiers.sqlite'
        self.files = {name: data.replace(b'<v8:Length>32', b'<v8:Length>3')
                .replace(b'<v8:Length>128', b'<v8:Length>3')
                .replace(b'<v8:Digits>12', b'<v8:Digits>5')
                .replace(b'<CodeLength>8', b'<CodeLength>3')
                .replace(b'<DescriptionLength>64', b'<DescriptionLength>3')
            for name, data in configuration_files_with_sections().items()}
        self.context = SQLiteDBContext.create(self.path, import_configuration(self.files))
        self.addCleanup(lambda: self.context.close())
        self.vm = Interpreter(database_context=self.context)
        self.vm.execute('O=Catalogs.Products.CreateItem(); O.Code="10"; R=O.Lines.Add();')
        self.obj = self.vm.execute('O'); self.section = self.vm.execute('O.Lines'); self.row = self.vm.execute('R')

    def test_assignments_change_detached_values_before_write_and_survive_reopen(self):
        import cProfile
        from yadinassi.db.catalog import catalog_qualifiers

        prepared = self.vm.prepare('O.Code="123456"; O.Text="abcdef"; R.Text="Я😀";')
        profile = cProfile.Profile()
        profile.runcall(self.vm.execute_prepared,prepared)
        self.assertEqual(self.obj.get_member('Code'), '123')
        self.assertEqual(self.obj.get_member('Text'), 'abc')
        self.assertEqual(self.row.get_member('Text'), 'Я😀')
        counts = {name: sum(call.callcount for stat in profile.getstats()
                            if getattr(stat.code,'co_filename','') == catalog_qualifiers.__file__
                            for call in stat.calls or () if call.code == name)
                  for name in ("<method 'encode' of 'str' objects>",
                               "<method 'decode' of 'bytes' objects>")}
        # ASCII slicing needs no UTF-16 buffer; fitting Unicode still needs
        # strict surrogate validation, not a second decoding allocation.
        self.assertEqual(tuple(counts.values()),(1,0))
        self.vm.execute('O.Code="123456"; O.Description="Я😀AB"; O.Text="abcdef";'
                        'O.Amount=1.245; R.Text="Я😀AB"; R.Amount=-1.245;')
        self.assertEqual(self.obj.get_member('Code'), '123')
        self.assertEqual(self.obj.get_member('Description'), 'Я😀')
        self.assertEqual(self.obj.get_member('Text'), 'abc')
        self.assertEqual(self.obj.get_member('Amount'), Decimal('1.25'))
        self.assertEqual(self.row.get_member('Text'), 'Я😀')
        self.assertEqual(self.row.get_member('Amount'), Decimal('-1.25'))
        self.obj.write(); self.context.close(); self.context = SQLiteDBContext(self.path)
        vm = Interpreter(database_context=self.context)
        saved = vm.execute('Catalogs.Products.FindByCode("123").GetObject()')
        self.assertEqual(saved.get_member('Description'), 'Я😀')
        self.assertEqual(saved.get_member('Amount'), Decimal('1.25'))
        self.assertEqual(saved.get_member('Lines').get(Decimal(0)).get_member('Amount'), Decimal('-1.25'))
        self.assertEqual(self.context.backend.export_configuration(), self.files)

    def test_numeric_fields_accept_native_integer_without_dispatcher(self):
        for receiver, value, expected in ((self.obj, 23, '23.00'),
                                          (self.row, -1000, '-999.99')):
            with self.subTest(receiver=type(receiver).__name__):
                receiver.set_member('Amount', Decimal(value))
                reference = receiver.get_member('Amount')
                receiver.set_member('Amount', value)
                result = receiver.get_member('Amount')
                self.assertIs(type(result), Decimal)
                self.assertEqual(result, Decimal(expected))
                self.assertEqual(result.as_tuple(), reference.as_tuple())
                with self.assertRaises(TypeError):
                    receiver.set_member('Amount', True)
                self.assertEqual(receiver.get_member('Amount'), result)

    def test_bad_assignments_preserve_values_dirty_revision_and_operation(self):
        self.row.set_member('Text', 'old'); self.obj.write()
        for target, name, value in [(self.obj, 'Code', 'ab😀'), (self.obj, 'Description', 'ab😀'),
                (self.obj, 'Text', 'ab😀'), (self.row, 'Text', 'ab😀'),
                (self.row, 'Text', 'abc\ud800'), (self.obj, 'Text', 'x' * 65537 + '\ud800'),
                (self.obj, 'Amount', True),
                (self.row, 'Amount', Decimal('NaN'))]:
            before = (dict(self.obj._values), dict(self.row._values),
                      self.section._dirty, self.obj._revision, self.obj._operation_id)
            with self.subTest(name=name, value=repr(value)[:80]), self.assertRaises((TypeError, ValueError)):
                target.set_member(name, value)
            self.assertEqual((dict(self.obj._values), dict(self.row._values),
                      self.section._dirty, self.obj._revision, self.obj._operation_id), before)
            self.assertIsNone(self.obj._pending_write)

    def test_conversion_exception_is_before_mutation(self):
        self.obj.write()
        before = (self.section._dirty, dict(self.row._values))
        with patch('yadinassi.db.catalog.catalogs.normalize_field', side_effect=MemoryError('injected')):
            with self.assertRaises(MemoryError): self.row.set_member('Amount', Decimal('1.245'))
        self.assertEqual((self.section._dirty, dict(self.row._values)), before)

    def test_nonnegative_owner_and_row_conversion_is_on_assignment(self):
        files = {name: data.replace(b'<v8:AllowedSign>Any', b'<v8:AllowedSign>Nonnegative')
                 for name, data in self.files.items()}
        context = SQLiteDBContext.create(Path(self.temp.name) / 'positive.sqlite', import_configuration(files))
        try:
            vm = Interpreter(database_context=context)
            vm.execute('O=Catalogs.Products.CreateItem(); O.Amount=-1.235; '
                       'R=O.Lines.Add(); R.Amount=-3;')
            self.assertEqual(vm.execute('O.Amount'), Decimal(0))
            self.assertEqual(vm.execute('R.Amount'), Decimal(0))
        finally: context.close()

    def test_normalized_code_collision_preserves_second_buffer(self):
        self.obj.set_member('Code', '123first'); self.obj.write()
        other = self.vm.execute('Catalogs.Products.CreateItem()')
        other.set_member('Code', '123second')
        with self.assertRaisesRegex(BackendError, 'duplicate_code'): other.write()
        self.assertTrue(other.is_new()); self.assertEqual(other.get_member('Code'), '123')
        self.assertIsNone(other._pending_write)

    def test_uncertainty_requires_fresh_read_of_normalized_owner_and_rows(self):
        self.obj.set_member('Code', '123tail'); self.obj.set_member('Amount', Decimal('999.995'))
        self.row.set_member('Text', 'Я😀AB'); self.row.set_member('Amount', Decimal('1.245'))
        commit = _View.commit
        def lose_response(tx, **kwargs):
            commit(tx, **kwargs)
            raise BackendError('uncertain_commit')
        with patch.object(_View, 'commit', lose_response), self.assertRaises(BackendError): self.obj.write()
        self.assertTrue(self.obj._uncertain_write)
        self.assertIsNone(self.obj._pending_write)
        for target in (self.obj, self.row):
            with self.assertRaisesRegex(BackendError, 'uncertain_commit'): target.set_member('Text', 'new')
        with patch.object(_View, 'commit', side_effect=AssertionError('must not recommit')):
            with self.assertRaisesRegex(BackendError, 'uncertain_commit'):
                self.obj.write()
        fresh = self.vm.execute('Catalogs.Products.FindByCode("123").GetObject()')
        self.assertEqual(fresh.get_member('Amount'), Decimal('999.99'))
        row = fresh._sections['lines']._rows[0]
        self.assertEqual((row.get_member('Text'), row.get_member('Amount')), ('Я😀', Decimal('1.25')))


class BackendQualifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'qualifiers.sqlite'
        fields = (FieldSchema(uuid4(), 'Text', 'string', (3,)),
                  FieldSchema(uuid4(), 'Amount', 'number', (5, 2, 'Any')),
                  FieldSchema(uuid4(), 'Positive', 'number', (5, 2, 'Nonnegative')))
        self.section = TabularSectionSchema(uuid4(), 'Lines', fields)
        self.schema = CatalogSchema(uuid4(), 'Products', 3, 3, fields, (self.section,))
        self.config = ConfigurationImport(config_uuid=uuid4(), name='Owned', activation_issues=(),
            catalogs=(self.schema,), files=(ConfigurationFile('Configuration.xml', b'<owned/>', 'xml'),), modules=())
        self.backend = SQLiteCatalogBackend.create(self.path, self.config)
        self.addCleanup(lambda: self.backend.close())

    def test_sqlite_mutation_closes_on_success_and_exception(self):
        path = self.path.with_name('mutation-check.sqlite')
        with _sqlite_mutation(path) as connection:
            connection.execute('CREATE TABLE probe(value INTEGER)')
        for fail in (False, True):
            connection = None
            try:
                with _sqlite_mutation(path) as connection:
                    connection.execute('INSERT INTO probe VALUES(?)', (2 if fail else 1,))
                    if fail: raise RuntimeError('test rollback')
            except RuntimeError:
                self.assertTrue(fail)
            self.assertIsNotNone(connection)
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute('SELECT 1')
        with _sqlite_mutation(path) as connection:
            self.assertEqual(connection.execute('SELECT value FROM probe').fetchall(), [(1,)])
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute('SELECT 1')

    def draft(self, code='123tail', *, sections=True):
        values = ('Я😀tail', Decimal('1.245'), Decimal('-1.235'))
        return CatalogDraft(CatalogKey(self.backend.database_id, self.schema.identity, uuid4()),
            code, 'abcdef', False, values,
            (TabularSectionRows(self.section.identity, (TabularRow(uuid4(), values),)),) if sections else None)

    def create(self, draft, operation=None):
        tx = self.backend.begin_write(operation or uuid4())
        try:
            tx.create(draft); return tx.commit()[0]
        finally: tx.close()

    def read(self, key):
        view = self.backend.begin_read()
        try: return view.read_catalog(key)
        finally: view.close()

    def test_direct_create_and_update_normalize_without_mutating_input(self):
        draft = self.draft(); original = repr(draft); revision = self.create(draft)
        card = self.read(draft.key)
        self.assertEqual((card.code, card.description), ('123', 'abc'))
        self.assertEqual(card.values, ('Я😀', Decimal('1.25'), Decimal(0)))
        self.assertEqual(card.tabular_sections[0].rows[0].values, card.values)
        self.assertEqual(repr(draft), original)
        changed = replace(draft, values=('xyzmore', Decimal('-1000'), Decimal('1000')))
        tx = self.backend.begin_write(uuid4())
        try: tx.update(changed, revision); tx.commit()
        finally: tx.close()
        self.assertEqual(self.read(draft.key).values, ('xyz', Decimal('-999.99'), Decimal('999.99')))

    def test_equivalent_normalized_update_has_its_own_revision(self):
        draft = self.draft(); revision = self.create(draft)
        card = self.read(draft.key)
        equivalent = replace(draft, code=card.code, description=card.description,
                             values=card.values, tabular_sections=card.tabular_sections)
        with closing(self.backend.begin_write(uuid4())) as tx:
            tx.update(equivalent, revision)
            updated, = tx.commit()
        self.assertEqual(int(updated.token), int(revision.token) + 1)
        self.assertEqual(self.read(draft.key), replace(card, revision=updated))

    def test_update_normalizes_with_the_expected_revision(self):
        draft = self.draft(); previous = self.create(draft)
        changed = replace(draft, values=('longer', Decimal('999.995'), Decimal('-1000')))
        with closing(self.backend.begin_write(uuid4())) as tx:
            tx.update(changed, previous)
            revision, = tx.commit()
        card = self.read(draft.key)
        self.assertEqual((card.revision, card.values), (revision, ('lon', Decimal('999.99'), Decimal(0))))
        with closing(self.backend.begin_write(uuid4())) as tx:
            with self.assertRaisesRegex(BackendError, 'conflict'):
                tx.update(changed, previous)

    def test_normalization_keeps_row_uuid_order_significant(self):
        draft = self.draft()
        first = draft.tabular_sections[0].rows[0]
        second = TabularRow(uuid4(), ('abcdef', Decimal('999.995'), Decimal('-1000')))
        draft = replace(draft, tabular_sections=(TabularSectionRows(self.section.identity, (first, second)),))
        revision = self.create(draft)
        card = self.read(draft.key)
        self.assertEqual([r.identity for r in card.tabular_sections[0].rows], [first.identity, second.identity])
        self.assertEqual(card.tabular_sections[0].rows[1].values, ('abc', Decimal('999.99'), Decimal(0)))
        reordered = replace(draft, tabular_sections=(TabularSectionRows(self.section.identity, (second, first)),))
        with closing(self.backend.begin_write(uuid4())) as tx:
            tx.update(reordered, revision); tx.commit()
        self.assertEqual([r.identity for r in self.read(draft.key).tabular_sections[0].rows],
                         [second.identity, first.identity])

    def test_signed_zero_has_the_single_physical_numeric_zero(self):
        draft = replace(self.draft(sections=False), code='123', description='abc',
                        values=('old', Decimal('-0.00'), Decimal('1.23000')))
        self.create(draft)
        value = self.read(draft.key).values[1]
        self.assertEqual(value.as_tuple(), Decimal('0.00').as_tuple())
        table = quote_identifier(self.backend._layout.table_name(self.schema.identity))
        field = quote_identifier(self.backend._layout.field_name(self.schema.identity, self.schema.fields[1].identity))
        with _sqlite_mutation(self.path) as connection:
            self.assertEqual(connection.execute(f'SELECT typeof({field}),{field} FROM {table}').fetchone(),('integer',0))

    def test_bad_late_row_does_not_mutate_owner_and_prior_change_can_commit(self):
        prior = self.draft('old'); operation = uuid4(); tx = self.backend.begin_write(operation)
        try:
            tx.create(prior)
            bad = self.draft('new')
            rows = bad.tabular_sections[0].rows
            bad = replace(bad, tabular_sections=(TabularSectionRows(self.section.identity,
                rows + (TabularRow(uuid4(), ('ab😀', Decimal(0), Decimal(0))),)),))
            before = (list(tx._changes), list(tx._outcomes))
            with self.assertRaisesRegex(BackendError, 'invalid_input'): tx.create(bad)
            self.assertEqual((tx._changes, tx._outcomes), before)
            self.assertIsNone(tx.read_catalog(bad.key))
            self.assertEqual(len(tx.commit()), 1)
        finally: tx.close()
        self.assertIsNotNone(self.read(prior.key))

    def test_duplicate_code_and_stale_revision_leave_normalized_rows_unchanged(self):
        draft = self.draft(); revision = self.create(draft)
        with self.assertRaisesRegex(BackendError, 'duplicate_code'): self.create(self.draft('123different'))
        tx = self.backend.begin_write(uuid4())
        try: tx.update(draft, revision); tx.commit()
        finally: tx.close()
        before = self.read(draft.key)
        tx = self.backend.begin_write(uuid4())
        try:
            with self.assertRaisesRegex(BackendError, 'conflict'):
                tx.update(replace(draft, description='newer'), revision)
            self.assertEqual(tx._changes, []); self.assertEqual(tx._outcomes, [])
        finally: tx.close()
        self.assertEqual(self.read(draft.key), before)

    def test_write_large_inputs_still_honors_schema_width_and_precision(self):
        draft = replace(self.draft(), code='123' + 'x' * 70_000,
                        values=('Я😀' + 'x' * 70_000, Decimal('1' * 10_000), Decimal(0)))
        self.create(draft)
        card = self.read(draft.key)
        self.assertEqual(card.code, '123')
        self.assertEqual(card.values, ('Я😀', Decimal('999.99'), Decimal(0)))

    def test_unicode_and_type_failures_before_sql(self):
        base = self.draft()
        for draft in (replace(base, code='x' * 65537 + '\ud800'),
                replace(base, description='abc\ud800'),
                replace(base, values=('ok', Decimal('NaN'), Decimal(0))),
                replace(base, values=('ok', True, Decimal(0)))):
            tx = self.backend.begin_write(uuid4())
            try:
                with self.assertRaisesRegex(BackendError, 'invalid_input'): tx.create(draft)
                self.assertEqual(tx._changes, []); self.assertEqual(tx._outcomes, [])
                self.assertIsNone(tx.read_catalog(draft.key))
            finally: tx.close()

    def test_conversion_exception_before_sql_and_outcomes(self):
        draft = self.draft(); tx = self.backend.begin_write(uuid4())
        try:
            with patch('yadinassi.db.sqlite.sqlite_catalog.normalize_field', side_effect=MemoryError('injected')):
                with self.assertRaises(MemoryError): tx.create(draft)
            self.assertEqual(tx._changes, []); self.assertEqual(tx._outcomes, [])
            self.assertIsNone(tx.read_catalog(draft.key))
        finally: tx.close()

    def test_late_row_conversion_exception_preserves_prior_success(self):
        draft = self.draft(); tx = self.backend.begin_write(uuid4())
        try:
            tx.create(self.draft('old'))
            before = (list(tx._changes), list(tx._outcomes))
            from yadinassi.db.catalog.catalog_qualifiers import normalize_field
            calls = 0
            def fail_on_section(value, field):
                nonlocal calls
                calls += 1
                if calls == len(self.schema.fields) + 2: raise MemoryError('injected in row')
                return normalize_field(value, field)
            with patch('yadinassi.db.sqlite.sqlite_catalog.normalize_field', side_effect=fail_on_section):
                with self.assertRaises(MemoryError): tx.create(draft)
            self.assertEqual((tx._changes, tx._outcomes), before)
            self.assertIsNone(tx.read_catalog(draft.key))
            self.assertEqual(len(tx.commit()), 1)
        finally: tx.close()

    def test_bookkeeping_faults_rollback_sql_and_all_partial_journal_updates(self):
        from contextlib import nullcontext
        import yadinassi.db.sqlite.sqlite_catalog as storage
        original = _View._record_change
        stages = ('Revision', 'CatalogWriteOutcome', 'changes_copy', 'outcomes_copy',
                  '_changes', '_outcomes', 'after_all')
        case = 0
        for updating in (False, True):
            for stage in stages:
                for error_type in (MemoryError, KeyboardInterrupt):
                    case += 1
                    with self.subTest(updating=updating, stage=stage, error=error_type.__name__):
                        target = self.draft('t%02d' % case)
                        revision = self.create(target) if updating else None
                        expected = self.read(target.key) if updating else None
                        operation = uuid4(); prior = self.draft('p%02d' % case)
                        tx = self.backend.begin_write(operation)
                        try:
                            tx.create(prior)
                            before = (tx._changes, tx._outcomes)
                            def fail(view, *args, **kwargs):
                                if stage in ('Revision', 'CatalogWriteOutcome'):
                                    guard = patch.object(storage, stage, side_effect=error_type('injected'))
                                elif stage in ('changes_copy', 'outcomes_copy'):
                                    attribute = {'changes_copy': '_changes', 'outcomes_copy': '_outcomes'}[stage]
                                    class FailingCopy(list):
                                        def __iter__(self): raise error_type('list allocation fault')
                                    setattr(view, attribute, FailingCopy(getattr(view, attribute)))
                                    guard = nullcontext()
                                elif stage.startswith('_'):
                                    def setter(instance, name, value):
                                        if name == stage: raise error_type('journal assignment fault')
                                        object.__setattr__(instance, name, value)
                                    guard = patch.object(_View, '__setattr__', setter, create=True)
                                else: guard = nullcontext()
                                with guard: original(view, *args, **kwargs)
                                if stage == 'after_all': raise error_type('post-bookkeeping fault')
                            with patch.object(_View, '_record_change', fail), self.assertRaises(error_type):
                                if updating: tx.update(replace(target, description='new'), revision)
                                else: tx.create(target)
                            self.assertIs(tx._changes, before[0]); self.assertIs(tx._outcomes, before[1])
                            self.assertFalse(tx._poisoned)
                            self.assertEqual(tx.read_catalog(target.key), expected)
                            revisions = tx.commit()
                            self.assertEqual(tuple(r.record_id for r in revisions), (prior.key.record_id,))
                        finally: tx.close()
                        self.assertEqual(self.read(prior.key).revision, revisions[0])

    def test_bookkeeping_cleanup_baseexception_poison_prevents_commit_even_if_close_fails(self):
        from test_sqlite_catalog_sections import ConnectionFault
        for fail_close in (False, True):
            operation = uuid4(); draft = self.draft()
            tx = self.backend.begin_write(operation)
            def fail_rollback(connection, sql, args):
                if sql.startswith('ROLLBACK TO '): raise KeyboardInterrupt('rollback interrupted')
                return connection.execute(sql, args)
            tx._connection = ConnectionFault(tx._connection, fail_rollback)
            try:
                from contextlib import nullcontext
                close = patch.object(tx, 'close', side_effect=OSError('close interrupted')) if fail_close else nullcontext()
                with close, patch.object(_View, '_record_change', side_effect=MemoryError('bookkeeping fault')):
                    with self.assertRaises((MemoryError, OSError)): tx.create(draft)
                self.assertTrue(tx._poisoned)
                with self.assertRaisesRegex(BackendError, 'closed'): tx.commit()
            finally: tx.close()
            self.assertIsNone(self.read(draft.key))

    def test_persisted_out_of_range_strings_and_numbers_are_not_repaired(self):
        draft = self.draft(); self.create(draft)
        table = quote_identifier(self.backend._layout.table_name(self.schema.identity))
        field = quote_identifier(self.backend._layout.field_name(self.schema.identity, self.schema.fields[1].identity))
        for column, bad, good in [('code', '😀😀', '123'), (field, 10**self.schema.fields[1].qualifiers[0], 125)]:
            with _sqlite_mutation(self.path) as connection:
                connection.execute('PRAGMA ignore_check_constraints=ON')
                connection.execute('UPDATE %s SET %s=?' % (table, column), (bad,))
            with self.assertRaisesRegex(BackendError, 'integrity'): self.read(draft.key)
            with _sqlite_mutation(self.path) as connection:
                connection.execute('UPDATE %s SET %s=?' % (table, column), (good,))

    def test_legacy_codepoint_only_values_fail_closed_without_repair(self):
        draft = replace(self.draft(sections=False), code='123', description='abc',
                        values=('old', Decimal('1.25'), Decimal(0)))
        self.create(draft)
        table = quote_identifier(self.backend._layout.table_name(self.schema.identity))
        text = quote_identifier(self.backend._layout.field_name(self.schema.identity, self.schema.fields[0].identity))
        # These were within the former three-Python-codepoint bound.
        for legacy_text in ('😀😀', '😀ab'):
            with _sqlite_mutation(self.path) as connection:
                connection.execute('UPDATE %s SET code=?,%s=?' % (table, text), (legacy_text, legacy_text))
            before = self.path.read_bytes()
            with self.assertRaisesRegex(BackendError, 'integrity'): self.read(draft.key)
            self.assertEqual(self.path.read_bytes(), before)


if __name__ == '__main__': unittest.main()
