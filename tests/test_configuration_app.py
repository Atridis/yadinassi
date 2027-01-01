"""Configuration XML -> independent BSL -> OpenForm -> retained UI sessions."""
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest import mock
from yadinassi import launcher as entrypoint

from yadinassi.configuration.configuration_forms import load_configuration_forms
from yadinassi.ui.configuration_app import (ConfigurationBroker, ConfigurationController,
    ConfigurationProcess, PROTOCOL, load_application, serve_runtime, _parameters)
from yadinassi.ui.local_app import LocalTransportError
from yadinassi.ui.protocol import decode_line, encode_line
from yadinassi.collections.structures import BSLStructure
from test_configuration_forms import sources

ROOT = Path(__file__).resolve().parents[1] / 'examples/configuration-forms'


class ConfigurationApplicationTests(unittest.TestCase):
    def setup_app(self, app='welcome', *, files=None, initial_form=None):
        configuration = load_configuration_forms(sources(app) if files is None else files)
        broker = ConfigurationBroker(configuration); self.addCleanup(broker.close)
        def pipe(raw):
            request = decode_line(raw)
            result = broker.exchange({key: request[key] for key in ('operation', 'session', 'payload')})
            return encode_line({'id': request['id'], 'session': request['session'], 'result': result, 'error': None})
        controller = ConfigurationController(configuration, pipe, initial_form=initial_form)
        return broker, controller

    def rpc(self, controller, method, **params):
        return controller.exchange({'jsonrpc': '2.0', 'id': 1, 'method': 'application.'+method, 'params': params})['result']

    def open(self, controller, name='CommonForm.Welcome', token='one'):
        self.rpc(controller, 'hello', protocol=PROTOCOL)
        return self.rpc(controller, 'open', entry=controller.names[name.casefold()], request=token)

    def event(self, controller, sid, event='command', control='DetailsButton', revision=None):
        session = controller.sessions[sid][0].session
        params = {'event': event, 'revision': session.revision if revision is None else revision}
        if event != 'close': params['control'] = control
        return self.rpc(controller, 'form', session=sid, request={
            'jsonrpc': '2.0', 'id': 1, 'method': 'form.event', 'params': params})

    def test_openform_command_opens_declared_child_with_parameter_copy(self):
        broker, app = self.setup_app()
        parent = self.open(app)['session']
        result = self.event(app, parent)
        self.assertIsNone(result['error'])
        self.assertEqual(len(app.sessions), 2)
        child = app.sessions[result['state']['active']][0].session
        self.assertEqual(child.form._data['messagetext'], 'Hello from a configuration form')
        self.assertEqual(len(broker.sessions), 2)
        self.assertIsNot(child.form, broker.sessions[result['state']['active']][0].session.form)

    def test_openform_broker_admits_each_wire_parameter_once(self):
        from yadinassi.execution.invocation import _encode_scalar
        from yadinassi.temporal.dates import date
        from yadinassi.types.values import NULL

        files = sources('welcome')
        module = 'CommonForms/Welcome/Ext/Form/Module.bsl'
        files[module] = files[module].replace(
            b'OpenForm("CommonForm.Details", New Structure("Message", Greeting));',
            b'P=New Structure("Message,Whole,Fraction,Flag,When,Missing,Empty",'
            b' Greeting,42,1.25,True,Date(2026,12,13),Undefined,Null); '
            b'For I=1 To 57 Do P.Insert("Extra"+String(I),I); EndDo; '
            b'OpenForm("CommonForm.Details",P); P.Message="after";')
        broker, app = self.setup_app(files=files)
        parent = self.open(app)['session']
        encoded = 0
        previous = sys.getprofile()

        def profile(frame, event, arg):
            nonlocal encoded
            if event != 'call' or frame.f_code is not _encode_scalar.__code__:
                return
            while frame is not None:
                if (frame.f_code is ConfigurationBroker.exchange.__code__
                        and frame.f_locals['request']['operation'] == 'create'):
                    encoded += 1
                    return
                frame = frame.f_back

        try:
            sys.setprofile(profile)
            result = self.event(app, parent)
        finally:
            sys.setprofile(previous)
        self.assertIsNone(result['error'])
        child = result['state']['active']
        values = {'Message':'Hello from a configuration form', 'Whole':Decimal(42),
                  'Fraction':Decimal('1.25'), 'Flag':True, 'When':date(2026,12,13),
                  'Missing':None, 'Empty':NULL}
        values.update((f'Extra{i}', Decimal(i)) for i in range(1,58))
        for session in (app.sessions[child][0].session, broker.sessions[child][0].session):
            self.assertEqual({item.key:item.value for item in session._parameters}, values)
            self.assertEqual(session.form._data['messagetext'], values['Message'])
        self.assertEqual(encoded, len(values))

    def test_reattach_does_not_reexecute_open_or_allocate(self):
        broker, app = self.setup_app(initial_form='CommonForm.Welcome')
        first = self.rpc(app, 'hello', protocol=PROTOCOL)
        second = self.rpc(app, 'hello', protocol=PROTOCOL)
        self.assertEqual(len(broker.sessions), 1)
        self.assertEqual(first['state'], second['state'])
        self.assertIsNone(second['form'])

    def test_duplicate_open_token_and_retired_identity_never_reopen(self):
        broker, app = self.setup_app()
        first = self.open(app)
        self.assertEqual(self.open(app)['session'], first['session'])
        self.event(app, first['session'], 'close')
        self.assertEqual(self.open(app)['error'], 'retired_session')
        self.assertEqual(broker.allocated, 1)
        self.assertNotEqual(self.open(app, token='two')['session'], first['session'])

    def test_second_configuration_runs_server_nocontext_and_sync(self):
        broker, app = self.setup_app('counter')
        sid = self.open(app, 'CommonForm.Counter')['session']
        for _ in range(3):
            result = self.event(app, sid, control='IncrementButton')
            self.assertIsNone(result['form']['result']['error'])
        self.assertEqual(str(app.sessions[sid][0].session.form._data['count']), '3')
        self.assertEqual(str(broker.sessions[sid][0].session.form._data['count']), '3')

    def test_client_and_context_nocontext_sequences_are_independent(self):
        files = sources('counter')
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        files[module] = files[module].replace(b'IncrementAtServer();', b'LocalCount = Count;\n Count = AddOne(LocalCount);\n IncrementAtServer();')
        _, app = self.setup_app(files=files)
        sid = self.open(app, 'CommonForm.Counter')['session']
        for _ in range(2):
            self.assertIsNone(self.event(app, sid, control='IncrementButton')['form']['result']['error'])
        self.assertEqual(str(app.sessions[sid][0].session.form._data['count']), '4')

    def test_same_server_nocontext_helper_stays_off_wire_in_long_handler(self):
        files = sources('counter')
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        files[module] = files[module].replace(b'Count = AddOne(Count);',
            b'Tmp = AddOne(Count); Count = AddOne(Tmp);').replace(b'Return Value + 1;',
            b'For I=1 To 50001 Do Value=Value+1; EndDo; Return Value;')
        broker, app = self.setup_app(files=files)
        sid = self.open(app, 'CommonForm.Counter')['session']
        server, detached_wire, _ = broker.sessions[sid]
        with mock.patch.object(detached_wire, 'exchange',
                               side_effect=AssertionError('same-side helper entered the wire')) as exchange:
            accepted = self.event(app, sid, control='IncrementButton')['form']['result']
            self.assertIsNone(accepted['error'])
            self.assertEqual(server.session.form._data['count'], 100002)
            self.assertEqual(server.session.interpreter._context_stack, ['client'])
            self.assertEqual(server.session.interpreter._module_context_stack, [True])
            exchange.assert_not_called()

    def test_same_server_nocontext_cannot_access_form_state_service_or_handle(self):
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        for before, after in ((b'Return Value + 1;', b'Return Count;'),
                              (b'Return Value + 1;', b'Message("forbidden"); Return Value;'),
                              (b'Return Value + 1;', b'BeginTransaction(); Return Value;'),
                              (b'Count = AddOne(Count);', b'Count = AddOne(ThisObject);')):
            with self.subTest(after=after):
                files = sources('counter')
                files[module] = files[module].replace(before, after)
                broker, app = self.setup_app(files=files)
                sid = self.open(app, 'CommonForm.Counter')['session']
                server, _, _ = broker.sessions[sid]
                failed = self.event(app, sid, control='IncrementButton')['form']['result']
                self.assertEqual(failed['error'], 'event_failed')
                self.assertEqual(server.session.form._data['count'], 0)
                self.assertEqual(failed['state']['messages'], [])

    def test_same_server_nocontext_wrong_arity_precedes_argument_effect(self):
        files = sources('counter')
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        files[module] = files[module].replace(b'Count = AddOne(Count);',
            b'Count = AddOne(Effect(), 2);') + b"""
&AtServer
Function Effect()
 Message("argument evaluated");
 Return 1;
EndFunction
"""
        _, app = self.setup_app(files=files)
        sid = self.open(app, 'CommonForm.Counter')['session']
        failed = self.event(app, sid, control='IncrementButton')['form']['result']
        self.assertEqual(failed['error'], 'event_failed')
        self.assertEqual(failed['state']['messages'], [])

    def test_same_server_nocontext_rejects_opaque_date_payload_before_use(self):
        from yadinassi.temporal.dates import BSLDate, TICKS_PER_SECOND

        files = sources('counter')
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        files[module] = files[module].replace(b'Count = AddOne(Count);',
            b'Count = AddOne(HostDate());').replace(b'Return Value + 1;',
            b"Return Value - '00010101';")
        broker, app = self.setup_app(files=files)
        sid = self.open(app, 'CommonForm.Counter')['session']
        server, _, _ = broker.sessions[sid]
        vm = server.session.interpreter
        effects = []

        class Ticks:
            def __sub__(self, other):
                effects.append('host tick hook')
                return TICKS_PER_SECOND

        date = BSLDate(TICKS_PER_SECOND)
        vm._register_platform_function('HostDate', lambda: date)
        healthy = self.event(app, sid, control='IncrementButton')['form']['result']
        self.assertIsNone(healthy['error'])
        self.assertEqual(server.session.form._data['count'], 1)

        object.__setattr__(date, 'ticks', Ticks())
        failed = self.event(app, sid, control='IncrementButton')['form']['result']
        self.assertEqual(effects, [])
        self.assertEqual(failed['error'], 'event_failed')
        self.assertEqual(server.session.form._data['count'], 1)

    def test_same_server_nocontext_rechecks_binding_after_argument_effect(self):
        files = sources('counter')
        module = 'CommonForms/Counter/Ext/Form/Module.bsl'
        files[module] = files[module].replace(b'Count = AddOne(Count);', b'Count = AddOne(Invalidate());')
        broker, app = self.setup_app(files=files)
        sid = self.open(app, 'CommonForm.Counter')['session']
        server, _, _ = broker.sessions[sid]
        vm = server.session.interpreter
        routine = vm.server_routines['addone']
        effects = []
        def invalidate():
            effects.append('argument')
            vm.server_routines['addone'] = replace(routine)
            return Decimal(10)
        vm._register_platform_function('Invalidate', invalidate)
        failed = self.event(app, sid, control='IncrementButton')['form']['result']
        self.assertEqual(effects, ['argument'])
        self.assertEqual(failed['error'], 'outcome_unknown')
        self.assertTrue(failed['state']['uncertain'])
        self.assertEqual(server.session.form._data['count'], 0)
        self.assertEqual(vm._context_stack, ['client'])
        self.assertEqual(vm._module_context_stack, [True])

    def test_renderer_cannot_choose_source_name_or_parameters(self):
        _, app = self.setup_app()
        self.rpc(app, 'hello', protocol=PROTOCOL)
        for params in ({'entry': 'CommonForm.Welcome', 'request': 'x'},
                       {'entry': 1, 'request': 'x', 'parameters': {}},
                       {'entry': 1, 'request': 'x', 'source': 'code'}):
            with self.assertRaises(ValueError): self.rpc(app, 'open', **params)

    def test_closed_form_removes_only_owned_session(self):
        broker, app = self.setup_app()
        one = self.open(app)['session']; two = self.open(app, token='two')['session']
        self.event(app, one, 'close')
        self.assertEqual(list(app.sessions), [two])
        self.assertEqual(list(broker.sessions), [two])
        self.assertEqual(self.rpc(app, 'close')['error'], 'forms_open')
        self.event(app, two, 'close')
        self.assertEqual(self.rpc(app, 'close')['state']['kind'], 'closed')

    def test_nine_live_forms_have_independent_client_and_server_sessions(self):
        broker, app = self.setup_app()
        sessions = []
        for index in range(9):
            opened = self.open(app, token=str(index))
            self.assertIsNone(opened['error'])
            sessions.append(opened['session'])
        self.assertEqual(len(set(sessions)), 9)
        self.assertEqual(set(app.sessions), set(sessions))
        self.assertEqual(set(broker.sessions), set(sessions))
        self.event(app, sessions[0], 'close')
        self.assertEqual(set(app.sessions), set(sessions[1:]))
        self.assertEqual(set(broker.sessions), set(sessions[1:]))

    def test_failed_open_drops_child_intents_and_closes_allocated_session(self):
        files = sources()
        key = 'CommonForms/Welcome/Ext/Form.xml'
        files[key] = files[key].replace(b'</Events>', b'<Event name="OnOpen">Opened</Event></Events>')
        files['CommonForms/Welcome/Ext/Form/Module.bsl'] += b'\n&AtClient\nProcedure Opened(Cancel)\nOpenForm("CommonForm.Details");\nCancel = True;\nEndProcedure'
        broker, app = self.setup_app(files=files)
        result = self.open(app)
        self.assertEqual(result['error'], 'open_failed')
        self.assertEqual(app.sessions, {})
        self.assertEqual(broker.sessions, {})
        self.assertFalse(app.pending)
        self.assertEqual(broker.allocated, 1)

    def test_stale_command_does_not_open_child_twice(self):
        _, app = self.setup_app()
        sid = self.open(app)['session']; revision = app.sessions[sid][0].session.revision
        self.event(app, sid, revision=revision)
        result = self.event(app, sid, revision=revision)
        self.assertEqual(result['form']['result']['error'], 'stale_revision')
        self.assertEqual(len(app.sessions), 2)

    def test_bad_transport_locks_all_and_never_replays(self):
        _, app = self.setup_app(); sid = self.open(app)['session']
        calls = []
        def lost(raw): calls.append(raw); raise OSError('lost')
        app.transport = lost
        with self.assertRaises(LocalTransportError): self.event(app, sid)
        self.assertTrue(app.uncertain)
        self.assertTrue(self.rpc(app, 'snapshot')['state']['uncertain'])
        self.assertEqual(len(calls), 1)

    def test_source_change_between_processes_refuses_before_creation(self):
        broker, app = self.setup_app()
        other = load_configuration_forms(sources('counter'))
        app.configuration = other
        with self.assertRaises(LocalTransportError): self.rpc(app, 'hello', protocol=PROTOCOL)
        self.assertEqual(broker.allocated, 0)
        self.assertTrue(app.uncertain)

    def test_bounded_scalar_parameters_reject_handles(self):
        self.assertEqual(_parameters(BSLStructure('Message', 'hello')), {'Message': 'hello'})
        many={'K'+str(i): None for i in range(33)}
        self.assertEqual(_parameters(many),many)
        for params in ({'Value': BSLStructure()}, {'A': 1, 'a': 2}, {'Bad-Key': None}):
            with self.assertRaises((TypeError, ValueError)): _parameters(params)

    def test_owned_parameter_packets_preserve_scalar_roundtrip_and_wire_budget(self):
        from yadinassi.execution.invocation import _encode_scalar, _decode_scalar
        from yadinassi.temporal.dates import BSLDate, MAX_TICKS, TICKS_PER_SECOND, date
        from yadinassi.types.values import NULL
        from yadinassi.ui.protocol import MAX_LINE_BYTES, UIError

        values = {'Text':'Ю🙂"\\\n', 'Whole':42, 'Fraction':Decimal('1.2500'),
                  'Zero':Decimal('-0.00'), 'Exponent':Decimal('1E+4096'), 'Flag':False,
                  'When':date(2026,12,13), 'Missing':None, 'Empty':NULL}
        expected = {key:_decode_scalar(_encode_scalar(value)) for key,value in values.items()}
        expected_wire = encode_line({key:_encode_scalar(value) for key,value in expected.items()})
        with mock.patch('yadinassi.ui.configuration_app.encode_line', wraps=encode_line) as encode:
            result = _parameters(values)
        self.assertEqual(result, expected)
        self.assertEqual(result['Zero'].as_tuple(), expected['Zero'].as_tuple())
        self.assertIs(type(result['Whole']), Decimal)
        self.assertEqual(encode.call_count, 1)
        self.assertEqual(encode_line(encode.call_args.args[0]), expected_wire)

        # The existing aggregate NDJSON limit includes the keys, tags and
        # actual escaped string bytes, not just the number of characters.
        overhead = len(encode_line({'A':_encode_scalar(''), 'B':_encode_scalar('')}))
        remaining = MAX_LINE_BYTES - overhead
        valid = {'A':'"'*(remaining//4), 'B':'x'*(remaining-2*(remaining//4))}
        self.assertEqual(len(encode_line({key:_encode_scalar(value) for key,value in valid.items()})), MAX_LINE_BYTES)
        self.assertEqual(_parameters(valid), valid)
        with self.assertRaisesRegex(UIError, 'message_limit'):
            _parameters({**valid, 'B':valid['B']+'x'})
        for value in (BSLDate(0), BSLDate(TICKS_PER_SECOND+1), BSLDate(MAX_TICKS),
                      BSLDate(0,True), Decimal('NaN'), Decimal('1E+4097'), '\ud800'):
            with self.subTest(value=repr(value)), self.assertRaises((TypeError, ValueError)):
                _parameters({'Value':value})

    def test_create_rejects_disallowed_wire_parameters_before_allocating(self):
        from yadinassi.temporal.dates import TICKS_PER_SECOND, MAX_TICKS
        from yadinassi.execution.invocation import _encode_scalar
        from yadinassi.ui.protocol import CatalogRef, encode_value
        from uuid import UUID

        good = _encode_scalar('message')
        disallowed = (
            {'A':encode_value(CatalogRef(str(UUID(int=1)), str(UUID(int=2))))},
            {'A':{'type':'Date','ticks':'0'}},
            {'A':{'type':'Date','ticks':str(TICKS_PER_SECOND+1)}},
            {'A':{'type':'Date','ticks':str(MAX_TICKS)}},
            {'A':{'type':'Number','value':'001'}},
            {'A':{'type':'Object','value':'unknown'}},
            {'A':good, 'a':good},
            {'bad-key':good},
            {'bad-key':good, 'Another':{'type':'Date','ticks':'0'}},
        )
        configuration = load_application(ROOT/'welcome')
        hello = {'id':1, 'operation':'hello', 'session':'',
                 'payload':{'source':configuration.source_sha256}}
        def create(i, parameters):
            return {'id':i, 'operation':'create', 'session':'',
                    'payload':{'entry':1, 'record':None, 'parameters':parameters}}
        requests = [hello, *(create(i, value) for i, value in enumerate(disallowed, 2)),
                    create(len(disallowed)+2, {'Message':good})]
        out = BytesIO()
        self.assertEqual(serve_runtime(ROOT/'welcome',
            input_stream=BytesIO(b''.join(encode_line(req) for req in requests)),
            output_stream=out), 0)
        replies = [decode_line(line+b'\n') for line in out.getvalue().splitlines()]
        self.assertEqual(replies[0]['error'], None)
        for request, reply in zip(requests[1:-1], replies[1:-1]):
            self.assertEqual(reply, {'id':request['id'], 'session':'',
                                    'result':None, 'error':'operation_failed'})
        self.assertEqual(replies[-1]['result'], {'session':'form-1','entry':1})
        self.assertIsNone(replies[-1]['error'])

    def test_directory_loader_matches_exact_digest(self):
        self.assertEqual(load_application(ROOT/'welcome').source_sha256, load_configuration_forms(sources()).source_sha256)

    def test_stdio_duplicate_management_id_not_reexecuted(self):
        configuration = load_application(ROOT/'counter')
        hello = {'id': 1, 'operation': 'hello', 'session': '', 'payload': {'source': configuration.source_sha256}}
        create = {'id': 2, 'operation': 'create', 'session': '', 'payload': {'entry': 1, 'parameters': {}, 'record': None}}
        output = BytesIO()
        self.assertEqual(serve_runtime(ROOT/'counter', input_stream=BytesIO(encode_line(hello)+encode_line(create)+encode_line(create)), output_stream=output), 1)
        self.assertEqual(len(output.getvalue().splitlines()), 2)

    def test_real_owned_child_process(self):
        process = ConfigurationProcess(ROOT/'counter'); self.addCleanup(process.close)
        app = ConfigurationController(load_application(ROOT/'counter'), process.exchange)
        sid = self.open(app, 'CommonForm.Counter')['session']
        self.assertIsNone(self.event(app, sid, control='IncrementButton')['form']['result']['error'])
        self.assertEqual(str(app.sessions[sid][0].session.form._data['count']), '1')
        self.event(app, sid, 'close')
        self.assertEqual(self.rpc(app, 'close')['state']['kind'], 'closed')

    def test_frozen_configuration_route_is_explicit_and_first_argument_only(self):
        with (mock.patch('yadinassi.ui.configuration_app.main', return_value=6) as app,
              mock.patch.object(entrypoint, 'cli_main', return_value=9) as cli):
            self.assertEqual(entrypoint.main(['--configuration-ui', 'owned']), 6)
            app.assert_called_with(['owned'])
            self.assertEqual(entrypoint.main(['--configuration-ui-runtime', 'owned']), 6)
            app.assert_called_with(['--runtime', 'owned'])
            app.reset_mock()
            self.assertEqual(entrypoint.main(['-c', '--configuration-ui']), 9)
            cli.assert_called_once_with(['-c', '--configuration-ui'])
            app.assert_not_called()

    def test_frozen_child_reuses_executable_without_python_mode(self):
        with (mock.patch.object(ConfigurationProcess, '_start') as start,
              mock.patch.object(sys, 'frozen', True, create=True)):
            ConfigurationProcess(ROOT/'counter', ROOT/'existing.sqlite')
            command, env = start.call_args.args
            self.assertEqual(command, [
                sys.executable, '--configuration-ui-runtime', str((ROOT/'counter').resolve()),
                '--f', str((ROOT/'existing.sqlite').resolve()),
            ])
            self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')
