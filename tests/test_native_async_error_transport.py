"""Exact generated error/marker routines with a bounded JSON serializer double.

The documented automatic WriteJSON mapping accepts Undefined as JSON null and
rejects unlisted types, including BSL Null. This double models only the subset
used by these routines, not a native JSON implementation or API-alias inventory.
The VM executes unchanged source slices; strings are escaped only by Python's
strict JSON serializer. Neither these tests nor a Python model establish that
this correction repairs the native case-6 syntax failure. A native rerun remains
necessary. See docs/native-client-async-measurement.md for primary references.
"""
from decimal import Decimal
import json
import unittest

from yadinassi import Interpreter
from yadinassi.types.error_info import BSLErrorInfo
from yadinassi.execution.codegen.direct_structure import _DirectStructure
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.collections.structures import BSLStructure
from yadinassi.types.values import BSLArray, BSLObject, HostFunction, NULL
import test_native_async_protocol as protocol
from test_native_async_fixture import without_error_payload_sentinels

suite = protocol.suite
NONCE = 'a' * 32
PATH = '/offline-controlled/completed.json'  # Never opened on disk.
FIELDS = ('description', 'code', 'additional', 'category', 'cause', 'module', 'line', 'source')
ADVERSARIAL = ('"quoted"', r'back\slash', 'CR\rLF\nTAB\t',
               ''.join(chr(code) for code in range(32)), 'Кириллица 😀',
               '\\n is not a newline', '"\\\r\n\t\x00\x01\x1f')


def json_subset(value):
    """No generic str(), fallback encoder, Null normalization, or hand escaping."""
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is Decimal:
        if not value.is_finite() or value != value.to_integral_value():
            raise TypeError('Outside this fixture integer-only serializer subset')
        return int(value)
    if type(value) in (BSLArray, PlainArray):
        return [json_subset(item) for item in value]
    if type(value) is BSLStructure:
        return {item.key: json_subset(item.value) for item in value}
    if type(value) is _DirectStructure:
        return {key: json_subset(item) for key, item in value.items()}
    # BSL Null is not in the documented automatic-serialization type list.
    # This model deliberately rejects it; no native exception text is inferred.
    raise TypeError('Unsupported controlled JSON input type')


def encode(value):
    return json.dumps(json_subset(value), ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def bsl_array(values):
    result = BSLArray()
    result.items[:] = [bsl_array(item) if type(item) is list
                       else Decimal(item) if type(item) is int else item for item in values]
    return result


class ControlledWriter(BSLObject):
    def __init__(self):
        self.opened = self.closed = False
        self.raw = None
        self.value = None

    def open_file(self, path, encoding, bom):
        assert path == PATH and encoding == 'UTF-8' and bom is False
        assert not self.opened
        self.opened = True

    def write(self, value):
        assert self.opened and not self.closed and self.raw is None
        self.value = value
        self.raw = encode(value)

    def close(self):
        assert self.opened and self.raw is not None
        self.closed = True

    def get_member(self, name):
        method = {'ОткрытьФайл': self.open_file, 'Закрыть': self.close}.get(name)
        if method is None:
            raise ValueError('Unexpected source spelling')
        return HostFunction(name, method, returns_value=False)


UNAVAILABLE_GETTERS = ('Description', 'Code', 'AdditionalInformation',
                       'IsErrorOfCategory', 'Cause', 'ModuleName', 'LineNumber', 'InitialString')


def harness(case_id=6, *, previous=False, unavailable=(), undefined=()):
    module = suite.async_client_module(case_id).decode('utf-8-sig')
    if previous:
        # Negative control only: exact inverse to the reviewed previous template.
        module = without_error_payload_sentinels(module)
    vm = Interpreter(lambda _: None, native_target=LINUX_8_3_27_1508, allow_extensions=True)
    writer = ControlledWriter()
    vm.register_type('HarnessMarkerWriter', lambda: writer)
    vm.register_function('HarnessWriteMarker', lambda actual, value: actual.write(value), returns_value=False)
    # Only the isolated writer double is bound here; the BSL branches and
    # UTF-8 size checks still execute in the ordinary interpreter.
    ranges = (
        ('&НаКлиенте\nФункция АсинхНомерСлучая()', '&НаКлиенте\nФункция АсинхКонтекстПробы()'),
        ('&НаКлиенте\nФункция АсинхПара(', '&AtClient\nProcedure AsyncExpectToken('),
        ('&НаКлиенте\nПроцедура АсинхЗаписатьЗавершение(', '&НаКлиенте\nАсинх Процедура АсинхКореньПробы()'),
    )
    source = '\n'.join(module[module.index(start):module.index(end)] for start, end in ranges)
    for native, controlled in (('Новый ЗаписьJSON;', 'Новый HarnessMarkerWriter;'),
                               ('ЗаписатьJSON(', 'HarnessWriteMarker(')):
        if source.count(native) != 1:
            raise AssertionError('The generated writer operation changed')
        source = source.replace(native, controlled, 1)
    if unavailable or undefined:
        def field_result(error, name):
            if name in unavailable:
                raise ValueError('Controlled unavailable property')
            if name in undefined:
                return None
            raise AssertionError('Unexpected controlled property')

        def category_result(error, category):
            if 'IsErrorOfCategory' not in unavailable:
                raise AssertionError('Unexpected controlled category')
            raise ValueError('Controlled unavailable property')

        vm.register_function('HarnessErrorField', field_result)
        vm.register_function('HarnessErrorCategory', category_result)
        for name in (*unavailable, *undefined):
            if name == 'IsErrorOfCategory':
                read = 'СохраненнаяОшибка.IsErrorOfCategory('
                controlled = 'HarnessErrorCategory(СохраненнаяОшибка, '
            else:
                read = f'СохраненнаяОшибка.{name}'
                controlled = f'HarnessErrorField(СохраненнаяОшибка, "{name}")'
            if source.count(read) != 1:
                raise AssertionError('The generated error observation changed')
            source = source.replace(read, controlled, 1)
    vm.execute('Var АсинхЗапрос, АсинхКонтекст, АсинхТрасса, АсинхЗначения, АсинхОшибки; '
               'Var АсинхЗавершено, АсинхНесовместимо, АсинхСбой;\n'
               + source
               + '\nАсинхКонтекст = "client"; АсинхЗавершено = False; '
               'АсинхНесовместимо = False; АсинхСбой = False; '
               'АсинхОшибки = New Array;', source='offline-exact-generated-routines')
    vm.variables['асинхзапрос'] = BSLStructure('nonce,completed', NONCE, PATH)
    trace, values, errors = protocol.observation(case_id)
    vm.variables['асинхтрасса'] = bsl_array(trace)
    vm.variables['асинхзначения'] = bsl_array(values)
    return vm, writer, values, errors


def capture(vm, error, slot=1, phase=1):
    vm.variables['savederror'] = error
    vm.execute(f'АсинхСохранитьОшибку({slot}, {phase}, SavedError);')


def complete(vm):
    vm.execute('Caught = False; Try АсинхЗаписатьЗавершение(1, 0); '
               'Except Caught = True; EndTry;')


class GeneratedErrorTransportTests(unittest.TestCase):
    def test_strict_serializer_subset_never_coerces_null_or_unknown_types(self):
        self.assertEqual(encode(None), b'null')
        self.assertEqual(encode(bsl_array([None, True, 7, '"\\\n'])), b'[null,true,7,"\\"\\\\\\n"]')
        for value in (NULL, object(), b'null', 1.5, Decimal('NaN'), Decimal('1.5')):
            with self.subTest(value=type(value).__name__), self.assertRaises(TypeError):
                encode(value)
        for value in (bsl_array([NULL]), BSLStructure('sentinel', NULL)):
            with self.assertRaises(TypeError):
                encode(value)

    def test_actual_field_routine_serializes_undefined_and_rejections_as_json_null(self):
        samples = ((None, 0, [1, None], False), (None, 1, [1, None], False),
                   (None, 2, [1, None], False), (None, 3, [0, None], True),
                   ('x' * 513, 0, [0, None], True), ('я' * 257, 3, [0, None], True),
                   (Decimal(-1), 1, [0, None], True), (Decimal('1.5'), 0, [0, None], True),
                   (NULL, 0, [0, None], True))
        for value, mode, expected, incompatible in samples:
            with self.subTest(value=type(value).__name__, mode=mode):
                vm, _, _, _ = harness()
                vm.variables['inputvalue'] = value
                vm.execute(f'Pair = АсинхПоле(InputValue, {mode});')
                self.assertEqual(json.loads(encode(vm.execute('Pair'))), expected)
                self.assertEqual(vm.execute('АсинхНесовместимо'), incompatible)

    def test_all_eight_unavailable_defaults_remain_tag_zero(self):
        for case_id in range(8):
            vm, _, _, _ = harness(case_id, unavailable=UNAVAILABLE_GETTERS)
            capture(vm, BSLErrorInfo('private controlled error'), slot=0, phase=0)
            descriptor = json.loads(encode(vm.execute('АсинхОшибки[0]')))
            self.assertEqual({field: descriptor[field] for field in FIELDS},
                             {field: [0, None] for field in FIELDS})
            self.assertFalse(vm.execute('АсинхНесовместимо'))
            suite._async_private_error(descriptor)

    def test_tag_zero_and_tag_one_preserve_distinct_public_fingerprints(self):
        projected = []
        for unavailable, expected_tag in (((), 1), (('Cause',), 0)):
            vm, _, _, _ = harness(unavailable=unavailable)
            capture(vm, BSLErrorInfo('error'))
            descriptor = json.loads(encode(vm.execute('АсинхОшибки[0]')))
            self.assertEqual(descriptor['cause'], [expected_tag, None])
            projected.append(suite._async_private_error(descriptor))
        self.assertNotEqual(projected[0][5:], projected[1][5:])

    def test_actual_descriptor_and_completed_marker_roundtrip_adversarial_strings(self):
        for case_id in range(8):
            for text in ADVERSARIAL:
                with self.subTest(case=case_id, text=repr(text)):
                    vm, writer, values, errors = harness(case_id)
                    error = BSLErrorInfo(text, code=text, additional_information=text,
                                         module_name=text, line_number=17, initial_string=text)
                    for slot, pair in enumerate(values):
                        if pair[0] == 7:
                            capture(vm, error, slot, errors[pair[1]][0])
                    complete(vm)
                    self.assertFalse(vm.execute('Caught'))
                    self.assertTrue(writer.opened and writer.closed)
                    marker = suite.strict_json(writer.raw, max_depth=5)
                    self.assertEqual(marker, json.loads(writer.raw))
                    for descriptor in marker['errors']:
                        for field in ('description', 'code', 'additional', 'module', 'source'):
                            self.assertEqual(descriptor[field], [2, text])
                        self.assertEqual(descriptor['cause'], [1, None])
                    # Unchanged production acceptance: no patched validator or schema.
                    suite.validate_async_marker(marker, NONCE, case_id, 'completed')
                    self.assertFalse(vm.execute('АсинхНесовместимо'))
                    self.assertLessEqual(len(writer.raw), suite.ASYNC_MAX_MARKER)

    def test_actual_completion_accepts_unavailable_and_undefined_fields_without_merging_tags(self):
        for unavailable in ((), UNAVAILABLE_GETTERS):
            undefined = () if unavailable else ('Description', 'Code', 'AdditionalInformation')
            vm, writer, values, errors = harness(unavailable=unavailable, undefined=undefined)
            error = BSLErrorInfo('', module_name='module', line_number=17, initial_string='source')
            for slot, pair in enumerate(values):
                if pair[0] == 7:
                    capture(vm, error, slot, errors[pair[1]][0])
            complete(vm)
            self.assertFalse(vm.execute('Caught'))
            self.assertTrue(writer.opened and writer.closed)
            marker = suite.strict_json(writer.raw, max_depth=5)
            for descriptor in marker['errors']:
                for field in ('description', 'code', 'additional', 'cause'):
                    self.assertEqual(descriptor[field], [0 if unavailable else 1, None])
                if unavailable:
                    self.assertEqual([descriptor[field] for field in FIELDS], [[0, None]] * 8)
            suite.validate_async_marker(marker, NONCE, 6, 'completed')

    def test_previous_null_sentinel_is_rejected_by_the_same_strict_double(self):
        for unavailable in ((), UNAVAILABLE_GETTERS):
            vm, writer, _, _ = harness(previous=True, unavailable=unavailable)
            capture(vm, BSLErrorInfo('error'))
            with self.assertRaises(TypeError):
                encode(vm.execute('АсинхОшибки[0]'))
            complete(vm)
            self.assertTrue(vm.execute('Caught'))
            self.assertTrue(writer.opened)
            self.assertFalse(writer.closed)
            self.assertIsNone(writer.raw)

    def test_semantic_null_and_undefined_value_tags_are_not_transport_sentinels(self):
        vm, _, _, _ = harness(3)
        vm.execute('АсинхСохранить(0, Null); АсинхСохранить(1, Undefined);')
        self.assertEqual(json.loads(encode(vm.execute('АсинхЗначения')))[:2], [[2, 0], [1, 0]])


if __name__ == '__main__':
    unittest.main()
