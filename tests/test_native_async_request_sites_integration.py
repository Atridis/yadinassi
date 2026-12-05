"""Execute generated guard and stage logic with controlled first/later faults.

The test-only variant binds explicit fixture factories and fault callbacks.
Its controlled tokens and exceptions are not native or Async evidence.
"""
from decimal import Decimal
import unittest

from yadinassi import Interpreter
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from yadinassi.collections.structures import BSLStructure
import test_native_async_request_reader as reader_fixture

SOURCE_LABEL = 'offline-managed-form-module'
FAULT_DESCRIPTION = 'PRIVATE CONTROLLED REQUEST FAILURE'


class SiteReader(reader_fixture.ControlledReader):
    def __init__(self, tokens, expected_path, fault, iteration):
        super().__init__(tokens, expected_path)
        self.site_fault, self.iteration = fault, iteration
        self.end_events = []

    def read(self):
        if self.position in (10, 11):
            operation = 'read' if self.position == 10 else 'trailing'
            self.end_events.append(operation)
            if self.site_fault == 'end_' + operation + '_error':
                self.read_calls += 1
                raise ValueError(FAULT_DESCRIPTION)
            if self.site_fault == 'end_read_false' and self.position == 10:
                self.read_calls += 1
                self.position += 1
                return False
            if self.site_fault == 'end_trailing_true' and self.position == 11:
                self.read_calls += 1
                self.position += 1
                return True
        if self.position == 2 * self.iteration - 2:
            if self.site_fault == 'read_error':
                raise ValueError(FAULT_DESCRIPTION)
            if self.site_fault == 'read_false':
                self.position += 1
                return False
        return super().read()

    def close(self):
        self.end_events.append('close')
        if self.site_fault == 'end_close_error':
            raise ValueError(FAULT_DESCRIPTION)
        return super().close()

    def get_member(self, name):
        if self.position == 11 and name == 'CurrentValueType':
            self.end_events.append('token')
            if self.site_fault == 'end_token_error':
                raise ValueError(FAULT_DESCRIPTION)
            if self.site_fault == 'end_token_mismatch':
                return 'String'
        if self.position == 2 * self.iteration - 1:
            if name == 'CurrentValueType':
                if self.site_fault == 'token_error':
                    raise ValueError(FAULT_DESCRIPTION)
                if self.site_fault == 'token_mismatch':
                    return 'String'
            if name == 'CurrentValue' and self.site_fault == 'current_error':
                raise ValueError(FAULT_DESCRIPTION)
        return super().get_member(name)


class SiteTokenNames(reader_fixture.TokenNames):
    def __init__(self, fault, iteration, end_events):
        self.fault, self.iteration = fault, iteration
        self.key_calls = 0
        self.end_events = end_events

    def get_member(self, name):
        if name == 'PropertyName':
            self.key_calls += 1
            if self.fault == 'call_error' and self.key_calls == self.iteration:
                raise ValueError(FAULT_DESCRIPTION)
        return super().get_member(name)


class SiteRussianTokenNames(reader_fixture.RussianTokenNames):
    def __init__(self, fault, end_events):
        self.fault, self.end_events = fault, end_events

    def get_member(self, name):
        if name == 'КонецОбъекта':
            self.end_events.append('call')
            if self.fault == 'end_call_error':
                raise ValueError(FAULT_DESCRIPTION)
        return super().get_member(name)


class SiteStructure(BSLStructure):
    def __init__(self, fault, iteration):
        super().__init__()
        self.fault, self.iteration = fault, iteration
        self.property_calls = 0

    def property(self, name, output=None):
        self.property_calls += 1
        if self.property_calls == self.iteration:
            if self.fault == 'property_error':
                raise ValueError(FAULT_DESCRIPTION)
            if self.fault == 'property_true':
                return True
        return super().property(name, output)

    _bsl_value_property = property

    def get_member(self, name):
        if name in ('Property', 'Insert'):
            return self.get_method(name)
        return super().get_member(name)


def exercise_site(site_fault, case_id=0, iteration=1, *, outer=False, expose_context_keys=False):
    module = reader_fixture.suite.async_client_module(case_id).decode('utf-8-sig')
    source = reader_fixture.request_source(case_id)

    def bind_one(original, replacement):
        nonlocal source
        if source.count(original) != 1:
            raise AssertionError('The controlled request operation changed')
        source = source.replace(original, replacement, 1)

    reader = SiteReader(reader_fixture.stream_tokens(reader_fixture.canonical()),
                        '/tmp/offline/request.json', site_fault, iteration)
    output = []
    vm = Interpreter(output.append, native_target=LINUX_8_3_27_1508, allow_extensions=True)
    vm.register_type('HarnessJsonReader', lambda: reader)
    vm.register_type('HarnessStructure', lambda: SiteStructure(site_fault, iteration))
    vm.register_type('HarnessTokenNames', lambda: SiteTokenNames(site_fault, iteration, reader.end_events))
    vm.register_type('HarnessRussianTokenNames', lambda: SiteRussianTokenNames(site_fault, reader.end_events))
    bind_one('New JSONReader;', 'New HarnessJsonReader;')
    bind_one('New Structure;', 'New HarnessStructure;')
    vm.execute('Var JSONValueType, ТипЗначенияJSON, LaunchParameter; '
               'JSONValueType = New HarnessTokenNames; '
               'ТипЗначенияJSON = New HarnessRussianTokenNames;')
    vm.variables['launchparameter'] = '/tmp/offline/request.json'
    if expose_context_keys:
        # Controlled context only, not a claim about real managed-form members.
        vm.execute('Var Key, AsyncRequestKey, AsyncRequestEndToken;')
        vm.variables['key'] = 'unchanged context Key'
        vm.variables['asyncrequestkey'] = 'unchanged outer AsyncRequestKey'
        vm.variables['asyncrequestendtoken'] = 'unchanged outer AsyncRequestEndToken'
    if site_fault in ('key_assignment_error', 'end_assignment_error'):
        # Fault after evaluating the RHS, before publishing the lexical slot.
        # Direct local stores no longer call the old visitor's Python setter.
        slot, expression = (('AsyncRequestKey', 'Reader.CurrentValue')
                            if site_fault == 'key_assignment_error' else
                            ('AsyncRequestEndToken', 'ТипЗначенияJSON.КонецОбъекта'))
        def before_store(value):
            if site_fault == 'end_assignment_error' or reader.position == 2 * iteration - 1:
                raise ValueError(FAULT_DESCRIPTION)
            return value
        vm.register_function('HarnessBeforeStore', before_store)
        bind_one(f'{slot} = {expression};', f'{slot} = HarnessBeforeStore({expression});')
    vm.execute(source, source=SOURCE_LABEL)
    if outer:
        start = module.index('&НаКлиенте\nПроцедура ПриОткрытии')
        end = module.index('КонецПроцедуры', start) + len('КонецПроцедуры')
        vm.execute(module[start:end], source=SOURCE_LABEL)
        vm.execute('Cancel = False; ПриОткрытии(Cancel);')
    else:
        vm.execute('Stage = "request"; Caught = False; '
                   'Try Result = AsyncReadRequest(Stage); Except '
                   'Saved = ErrorInfo(); Caught = True; EndTry;', source=SOURCE_LABEL)
    return vm, reader, output, module


# Frozen independent operation inventory; the labels are not runtime-derived.
FAULTS = (
    ('read_error', 'read'), ('read_false', 'read'),
    ('token_error', 'token'), ('token_mismatch', 'token'),
    ('current_error', 'current'), ('key_assignment_error', 'current'),
    ('property_error', 'property'), ('property_true', 'property'),
)
END_FAULTS = (
    ('end_call_error', 'call'),
    ('end_assignment_error', 'call'),
    ('end_read_error', 'read'), ('end_read_false', 'read'),
    ('end_token_error', 'token'), ('end_token_mismatch', 'token'),
    ('end_trailing_error', 'trailing'), ('end_trailing_true', 'trailing'),
    ('end_close_error', 'close'),
)
END_OPERATIONS = ('call', 'read', 'token', 'trailing', 'close')


class GeneratedRequestSiteIntegrationTests(unittest.TestCase):
    def test_explicit_request_key_is_local_with_exposed_context_names(self):
        for case_id in range(8):
            with self.subTest(case=case_id):
                vm, reader, output, _ = exercise_site(None, case_id, expose_context_keys=True)
                self.assertFalse(vm.execute('Caught'))
                self.assertEqual(vm.execute('Result.Count()'), Decimal(5))
                self.assertEqual(vm.execute('Result.nonce'), 'a' * 32)
                self.assertEqual(vm.variables['key'], 'unchanged context Key')
                self.assertEqual(vm.variables['asyncrequestkey'], 'unchanged outer AsyncRequestKey')
                self.assertEqual(vm.variables['asyncrequestendtoken'], 'unchanged outer AsyncRequestEndToken')
                self.assertEqual(reader.read_calls, 13)
                self.assertTrue(reader.closed)
                self.assertIsNone(vm.locals)
                self.assertEqual(output, [])

    def test_success_retains_strict_reader_and_has_no_diagnostic_output(self):
        for case_id in range(8):
            vm, reader, output, module = exercise_site(None, case_id)
            self.assertFalse(vm.execute('Caught'))
            self.assertEqual(vm.execute('Stage'), 'request_paths')
            self.assertEqual(vm.execute('Result.Count()'), Decimal(5))
            self.assertEqual(reader.read_calls, 13)
            self.assertTrue(reader.closed)
            self.assertEqual(reader.end_events, list(END_OPERATIONS))
            self.assertEqual(output, [])
            self.assertNotIn('AsyncRequestKeySite', module)
            self.assertNotIn('ASYNC-SITE-CALIBRATION', module)

    def test_all_four_operations_and_all_five_iterations_for_all_eight_cases(self):
        for case_id in range(8):
            for iteration in range(1, 6):
                bucket = 'first' if iteration == 1 else 'later'
                for fault, operation in FAULTS:
                    with self.subTest(case=case_id, iteration=iteration, fault=fault):
                        vm, reader, output, _ = exercise_site(fault, case_id, iteration)
                        self.assertTrue(vm.execute('Caught'))
                        self.assertEqual(vm.execute('Stage'), f'request_key_{operation}_{bucket}')
                        self.assertNotIn('result', vm.variables)
                        self.assertFalse(reader.closed)
                        self.assertEqual(output, [])

    def test_argument_evaluation_failure_stays_at_call_and_precedes_read(self):
        for case_id in range(8):
            for iteration in range(1, 6):
                with self.subTest(case=case_id, iteration=iteration):
                    vm, reader, output, _ = exercise_site('call_error', case_id, iteration)
                    self.assertTrue(vm.execute('Caught'))
                    self.assertEqual(vm.execute('Stage'), 'request_key_call')
                    self.assertEqual(reader.position, 2 * iteration - 2)
                    self.assertEqual(reader.read_calls, 2 * iteration - 1)
                    self.assertNotIn('result', vm.variables)
                    self.assertEqual(output, [])

    def test_all_five_end_operations_preserve_order_for_all_eight_cases(self):
        # Expected positions/call counts are independent of stage assignments:
        # ObjectStart, five key/value pairs, ObjectEnd, and the trailing EOF.
        expected = {'call': (10, 11), 'read': (10, 12), 'token': (11, 12),
                    'trailing': (11, 13), 'close': (12, 13)}
        for case_id in range(8):
            for fault, operation in END_FAULTS:
                with self.subTest(case=case_id, fault=fault):
                    vm, reader, output, _ = exercise_site(fault, case_id)
                    self.assertTrue(vm.execute('Caught'))
                    self.assertEqual(vm.execute('Stage'), 'request_end_' + operation)
                    self.assertEqual(reader.end_events,
                                     list(END_OPERATIONS[:END_OPERATIONS.index(operation) + 1]))
                    position, calls = expected[operation]
                    if fault in ('end_read_false', 'end_trailing_true'):
                        position += 1
                    self.assertEqual((reader.position, reader.read_calls), (position, calls))
                    self.assertFalse(reader.closed)
                    self.assertNotIn('result', vm.variables)
                    self.assertEqual(output, [])


if __name__ == '__main__':
    unittest.main()
