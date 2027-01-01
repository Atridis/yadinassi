import unittest
from threading import Event, Thread
from unittest.mock import patch
from test_source_forms import files, FORM, request as form_request
from test_source_metadata import xml
from yadinassi.configuration.configuration_source import import_source
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.ui.source_workspace import SourceWorkspace


def request(method='snapshot', **params):
    return {'jsonrpc':'2.0','id':1,'method':'workspace.'+method,'params':params}



def owned_choice_files(on_close=None, before_close=None):
    mapping = files()
    mapping['Ext/ManagedApplicationModule.bsl'] = b'Procedure OnStart() OpenForm("CommonForm.Main"); OpenForm("CommonForm.Main"); EndProcedure'
    mapping['Configuration.xml'] = mapping['Configuration.xml'].replace(b'</ChildObjects>', b'<CommonForm>Details</CommonForm></ChildObjects>')
    mapping['CommonForms/Details.xml'] = xml('CommonForm','Details',properties='<FormType>Managed</FormType>')
    mapping['CommonForms/Details/Ext/Form.xml'] = FORM
    mapping['CommonForms/Main/Ext/Form.xml'] = FORM.replace(b'</Events>', b'<Event name="ChoiceProcessing">Selected</Event></Events>')
    mapping['CommonForms/Main/Ext/Form/Module.bsl'] = b'''
&AtServer
Procedure Created(Cancel, StandardProcessing)
 Greeting = "original";
EndProcedure
&AtClient
Procedure Go(Command)
 OpenForm("CommonForm.Details", New Structure("Picked", Date(2026,12,13)), ThisObject);
EndProcedure
&AtClient
Procedure Selected(Result, Source)
 If Source.FormName = "CommonForm.Details" And Result = Date(2026,12,13) Then
  Greeting = Greeting + " choice";
 ElsIf Result = Undefined Then
  Greeting = Greeting + " cancel";
 EndIf;
EndProcedure
'''
    mapping['CommonForms/Details/Ext/Form/Module.bsl'] = b'''
&AtServer
Procedure Created(Cancel, StandardProcessing)
EndProcedure
&AtClient
Procedure Go(Command)
 NotifyChoice(Parameters.Picked);
EndProcedure
'''
    for name, event, parameters, body in (
            ('Closed', 'OnClose', 'Exit', on_close),
            ('Closing', 'BeforeClose', 'Cancel, Exit, Warning, StandardProcessing', before_close)):
        if body is not None:
            mapping['CommonForms/Details/Ext/Form.xml'] = mapping['CommonForms/Details/Ext/Form.xml'].replace(
                b'</Events>', f'<Event name="{event}">{name}</Event></Events>'.encode())
            mapping['CommonForms/Details/Ext/Form/Module.bsl'] += (
                f'\n&AtClient\nProcedure {name}({parameters})\n{body}\nEndProcedure\n'.encode())
    return mapping

class SourceWorkspaceTests(unittest.TestCase):
    def workspace(self, mapping=None):
        app=SourceApplication(import_source(files() if mapping is None else mapping))
        self.addCleanup(app.close);app.start();return SourceWorkspace(app)

    def test_ui_cli_passes_profile_to_workspace_startup(self):
        from yadinassi.ui.source_shell import main
        for profile in ('standalone', 'managed-thick-file'):
            with self.subTest(profile=profile), \
                 patch('yadinassi.ui.source_shell.load_source_archive', return_value=import_source(files())), \
                 patch('yadinassi.ui.source_shell.SourceApplication') as app, \
                 patch('yadinassi.ui.source_workspace.SourceWorkspace'), \
                 patch('yadinassi.ui.source_shell.LocalUIServer'):
                self.assertEqual(main(['--configuration-source', 'unused.zip', '--run-startup',
                                       '--source-workspace', '--preprocessor-profile', profile]), 0)
                self.assertEqual(app.call_args.kwargs['compilation_profile'], profile)

    def test_public_ui_passes_regional_locale_to_source_forms_and_startup(self):
        from yadinassi.launcher import main
        from test_source_forms import CODE
        code=CODE.replace(b'Greeting = Metadata.Name;',b'Greeting = CurrentLocaleCode();').replace(
            b'Greeting = Helpers.Text();', b'Greeting = Greeting + " / " + CurrentLocaleCode();')
        mapping=files(code)
        mapping['Ext/ManagedApplicationModule.bsl']=b'Procedure OnStart()\nMessage(CurrentLocaleCode());\nEndProcedure'
        common=['--ui','--configuration-source','unused.zip','--run-startup']

        def serve(mode, locale, server):
            shell=server.call_args.args[0]
            if not mode:
                self.assertEqual((shell.outcome,shell.messages),('completed',[locale]))
                return
            if isinstance(shell,SourceWorkspace):
                shell.exchange(request('open',name='CommonForm.Main'))
                shell=shell.form
            self.assertIsNone(shell.exchange(form_request())['result']['error'])
            self.assertEqual(dict(shell.client.session.snapshot().attributes)['Greeting'],locale)
            event=form_request('event',event='command',control='GoButton',revision=shell.client.session.revision)
            self.assertIsNone(shell.exchange(event)['result']['error'])
            self.assertEqual(dict(shell.client.session.snapshot().attributes)['Greeting'],f'{locale} / {locale}')

        with patch('yadinassi.ui.source_shell.load_source_archive',return_value=import_source(mapping)), \
             patch('yadinassi.ui.source_shell.LocalUIServer') as server:
            for mode, locale in [(['--source-workspace'],'en_US'),
                                 (['--source-form','CommonForm.Main'],'ru_RU'),
                                 ([], 'en_US')]:
                with self.subTest(mode=mode):
                    server.return_value.serve_forever.side_effect=lambda **_: serve(mode,locale,server)
                    self.assertEqual(main(common+mode+['--source-locale',locale]),0)

    def test_public_ui_source_locale_requires_explicit_startup(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from yadinassi.launcher import main
        output=StringIO()
        with redirect_stderr(output), self.assertRaises(SystemExit) as error:
            main(['--ui','--configuration-source','unused.zip','--source-locale','en_US'])
        self.assertEqual(error.exception.code,2)
        self.assertIn('--source-locale requires --run-startup',output.getvalue())

    def test_inventory_and_open_roundtrip(self):
        w=self.workspace(); self.assertEqual(w.snapshot()['state']['forms'],['CommonForm.Main'])
        state=w.exchange(request('open',name='CommonForm.Main'))['result']['state']
        self.assertTrue(state['active']);self.assertIsNone(state['error'])
        result=w.exchange(request('form',generation=1,request=form_request()))['result']
        self.assertEqual(result['result']['state']['kind'],'form')

    def test_repeated_open_keeps_current_form(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'));first=w.form
        state=w.exchange(request('open',name='CommonForm.Main'))['result']['state']
        self.assertIs(w.form,first);self.assertEqual(state['generation'],1);self.assertIsNone(state['error'])

    def test_stale_generation_refused(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'))
        with self.assertRaisesRegex(ValueError,'stale'):w.exchange(request('form',generation=0,request=form_request()))

    def test_unlisted_form_refused(self):
        w=self.workspace()
        with self.assertRaisesRegex(ValueError,'declared'):w.exchange(request('open',name='CommonForm.Nope'))

    def test_unsupported_form_reports_error_without_killing_workspace(self):
        mapping=files();mapping['CommonForms/Main/Ext/Form.xml']=b'<Unsupported/>'
        w=self.workspace(mapping);state=w.exchange(request('open',name='CommonForm.Main'))['result']['state']
        self.assertIsNotNone(state['error']);self.assertFalse(state['active']);w.application.require_open()
        self.assertEqual(w.exchange(request())['result']['state']['kind'],'workspace')

    def test_close_with_active_form_refused(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'))
        state=w.exchange(request('close'))['result']['state'];self.assertEqual(state['kind'],'workspace');self.assertIsNotNone(state['error'])

    def test_close_empty_workspace(self):
        w=self.workspace();self.assertEqual(w.exchange(request('close'))['result']['state']['kind'],'closed')
        with self.assertRaisesRegex(ValueError,'closed'):w.exchange(request('open',name='CommonForm.Main'))

    def test_close_form_then_reopen_does_not_close_application(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'));w.form.exchange(form_request())
        reply=w.form.exchange(form_request('event',event='close',revision=w.form.client.session.revision))
        self.assertEqual(reply['result']['state']['kind'],'closed');w.application.require_open()
        state=w.exchange(request('open',name='CommonForm.Main'))['result']['state'];self.assertEqual(state['generation'],2)

    def test_concurrent_open_and_close_are_rejected_during_form_creation(self):
        w=self.workspace();entered=Event();release=Event();errors=[]
        from yadinassi.forms.source_forms import SourceFormController
        def create(*args, **kwargs):
            entered.set()
            if not release.wait(5):raise RuntimeError('test timeout')
            return SourceFormController(*args, **kwargs)
        def opening():
            try:w.exchange(request('open',name='CommonForm.Main'))
            except Exception as error:errors.append(error)
        with patch('yadinassi.ui.source_workspace.SourceFormController',side_effect=create):
            worker=Thread(target=opening);worker.start()
            try:
                self.assertTrue(entered.wait(5))
                for command in (request('open',name='CommonForm.Main'),request('close'),request('form',generation=0,request=form_request())):
                    with self.assertRaisesRegex(ValueError,'busy'):w.exchange(command)
            finally:release.set();worker.join(5)
        self.assertFalse(worker.is_alive());self.assertEqual(errors,[]);self.assertEqual(w.generation,1)

    def test_large_unicode_inventory_is_byte_bounded_and_searchable(self):
        import json
        from itertools import accumulate
        from yadinassi.ui.protocol import encode_line, MAX_LINE_BYTES
        w=self.workspace();w.forms=tuple('Catalog.'+'Я'*128+'.Form.'+'𐐀'*40+'Ю'*80+str(i) for i in range(512))
        state=w.exchange(request())['result']['state']
        size = accumulate(len(json.dumps(name, ensure_ascii=False).encode('utf-8'))+1 for name in w.forms)
        count = sum(total <= 32768 for total in size)
        self.assertEqual(state['forms'], list(w.forms[:count]))
        self.assertEqual(state['omitted_forms'], len(w.forms)-count)
        self.assertGreater(state['omitted_forms'],0)
        self.assertLess(len(encode_line(w.exchange(request()))),MAX_LINE_BYTES)
        state=w.exchange(request('search',query='511'))['result']['state']
        self.assertEqual(state['forms'],[w.forms[-1]]);self.assertEqual(state['omitted_forms'],0)

    def test_search_filters_without_compiling_forms(self):
        w=self.workspace()
        self.assertEqual(w.exchange(request('search',query='none'))['result']['state']['forms'],[])
        self.assertEqual(w.exchange(request('search',query='MAIN'))['result']['state']['forms'],['CommonForm.Main'])
        self.assertIsNone(w.form)

    def many_forms(self, count=2):
        mapping=files()
        for i in range(1,count):
            name='Other'+str(i)
            mapping['Configuration.xml']=mapping['Configuration.xml'].replace(b'</ChildObjects>',('<CommonForm>'+name+'</CommonForm></ChildObjects>').encode())
            mapping['CommonForms/'+name+'.xml']=xml('CommonForm',name,properties='<FormType>Managed</FormType>')
            mapping['CommonForms/'+name+'/Ext/Form.xml']=FORM
            mapping['CommonForms/'+name+'/Ext/Form/Module.bsl']=mapping['CommonForms/Main/Ext/Form/Module.bsl']
        return mapping

    def test_search_normalizes_query_once_and_empty_does_not_fold_inventory(self):
        import sys
        w = self.workspace(self.many_forms(300))

        def exchange(method='snapshot', **params):
            calls = []
            previous = sys.getprofile()
            def trace(frame, event, arg):
                if (event == 'c_call' and getattr(arg, '__name__', None) == 'casefold'
                        and frame.f_globals.get('__name__') == 'yadinassi.ui.source_workspace'):
                    calls.append(arg.__self__)
            try:
                sys.setprofile(trace)
                state = w.exchange(request(method, **params))['result']['state']
            finally:
                sys.setprofile(previous)
            return state, calls

        state, calls = exchange()
        self.assertEqual(len(calls), 0)
        self.assertEqual(state['forms'], list(w.forms))
        self.assertEqual(state['objects'], sorted(w.objects)[:256])
        self.assertEqual(state['omitted_objects'], len(w.objects)-256)
        state, calls = exchange('search', query='oTHER29')
        self.assertEqual(calls.count('oTHER29'), 1)
        self.assertEqual(state['forms'], [name for name in w.forms if 'other29' in name.casefold()])
        state, calls = exchange('objects', query='oTHER29', family='CommonForm')
        self.assertEqual(calls.count('oTHER29'), 2)  # Independent filters, once each.
        self.assertEqual(state['objects'], state['forms'])
        state, calls = exchange('search', query='')
        self.assertEqual(calls.count('oTHER29'), 1)
        self.assertEqual(state['forms'], list(w.forms))
        state, calls = exchange('objects', query='', family='')
        self.assertEqual(len(calls), 0)
        self.assertEqual(state['objects'], sorted(w.objects)[:256])
        self.assertIsNone(w.form)

    def test_inspect_reuses_admitted_object_inventory(self):
        from yadinassi.ui.protocol import encode_line
        w = self.workspace(self.many_forms(300))
        for query, family, target in (
            ('', '', 'CommonForm.Main'),
            ('oTHER2', 'CommonForm', 'CommonForm.Other2'),
        ):
            with self.subTest(query=query, family=family):
                before = w.exchange(request('objects', query=query, family=family))
                expected = before['result']['state']
                self.assertIn(target, expected['objects'])
                with patch.object(w, 'object_inventory', wraps=w.object_inventory) as inventory:
                    reply = w.exchange(request('inspect', name=target))
                self.assertEqual(inventory.call_count, 1)
                state = reply['result']['state']
                self.assertEqual(state['objects'], expected['objects'])
                self.assertEqual(state['omitted_objects'], expected['omitted_objects'])
                self.assertEqual(state['object_detail']['name'], target)
                self.assertEqual(state['object_detail']['forms'], [target])
                self.assertEqual(encode_line(reply['result']), encode_line(w.snapshot()))
        # Membership admission still uses the visible byte-bounded projection,
        # not the complete metadata map; an omitted existing object is not open.
        w.exchange(request('objects', query='', family=''))
        visible = w.object_inventory()[0]
        hidden = next(name for name in sorted(w.objects) if name not in visible)
        with self.assertRaisesRegex(ValueError, 'visible'):
            w.exchange(request('inspect', name=hidden))
        self.assertEqual(w.object_selected, 'CommonForm.Other2')
        self.assertIsNone(w.form)

    def test_name_byte_accounting_does_not_build_a_json_encoder_per_name(self):
        import json
        from yadinassi.ui.protocol import encode_line
        w = self.workspace(self.many_forms(300))

        with patch('json.dumps', wraps=json.dumps) as dumps:
            replies = [w.exchange(request()), w.exchange(request('search', query='other2')),
                       w.exchange(request('objects', query='other2', family='CommonForm')),
                       w.exchange(request('inspect', name='CommonForm.Other2'))]
        states = [reply['result']['state'] for reply in replies]
        self.assertEqual(states[0]['forms'], list(w.forms))
        self.assertEqual(states[0]['objects'], sorted(w.objects)[:256])
        self.assertEqual(states[0]['omitted_objects'], len(w.objects)-256)
        expected = [name for name in w.forms if 'other2' in name.casefold()]
        self.assertEqual(states[1]['forms'], expected)
        self.assertEqual(states[2]['objects'], expected)
        self.assertEqual(states[3]['object_detail']['forms'], ['CommonForm.Other2'])
        for reply in replies:
            encode_line(reply)
        self.assertEqual(sum(type(call.args[0]) is str for call in dumps.call_args_list), 0)

    def test_two_forms_preserve_independent_state_when_switching(self):
        w=self.workspace(self.many_forms());w.exchange(request('open',name='CommonForm.Main'));first=w.form
        first.exchange(form_request());first.exchange(form_request('event',event='command',revision=first.client.session.revision,control='GoButton'))
        w.exchange(request('open',name='CommonForm.Other1'));second=w.form;second.exchange(form_request())
        self.assertEqual(dict(second.client.session.snapshot().attributes)['Greeting'],'Demo')
        w.exchange(request('select',generation=1));self.assertIs(w.form,first)
        self.assertEqual(dict(first.client.session.snapshot().attributes)['Greeting'],'updated')
        self.assertEqual(len(w.snapshot()['state']['open_forms']),2)

    def test_hidden_form_events_are_not_retargeted(self):
        w=self.workspace(self.many_forms());w.exchange(request('open',name='CommonForm.Main'));w.exchange(request('open',name='CommonForm.Other1'))
        with self.assertRaisesRegex(ValueError,'stale'):w.exchange(request('form',generation=1,request=form_request()))
        w.exchange(request('select',generation=1));self.assertIsNotNone(w.exchange(request('form',generation=1,request=form_request())))

    def test_search_while_form_open_preserves_form(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'));first=w.form
        state=w.exchange(request('search',query='missing'))['result']['state']
        self.assertEqual(state['forms'],[]);self.assertIs(w.form,first);self.assertTrue(state['active'])

    def test_close_selected_does_not_allow_closing_other_live_form(self):
        w=self.workspace(self.many_forms());w.exchange(request('open',name='CommonForm.Main'));w.exchange(request('open',name='CommonForm.Other1'))
        w.form.exchange(form_request());w.form.exchange(form_request('event',event='close',revision=w.form.client.session.revision))
        state=w.exchange(request('close'))['result']['state'];self.assertEqual(state['kind'],'workspace');self.assertTrue(state['any_active'])

    def test_opening_ninth_distinct_form_keeps_all_previous_forms_live(self):
        w = self.workspace(self.many_forms(9))
        for name in w.forms[:8]:
            w.exchange(request('open', name=name))
        before = dict(w.open_forms)
        state = w.exchange(request('open', name=w.forms[8]))['result']['state']
        self.assertIsNone(state['error'])
        self.assertEqual(len(w.open_forms), 9)
        self.assertEqual({key: w.open_forms[key] for key in before}, before)
        self.assertTrue(all(w._live(form) for _, form in w.open_forms.values()))

    def test_closed_slot_pruned_and_never_reuses_identity(self):
        w=self.workspace(self.many_forms());w.exchange(request('open',name='CommonForm.Main'))
        w.form.exchange(form_request());w.form.exchange(form_request('event',event='close',revision=w.form.client.session.revision))
        w.exchange(request('open',name='CommonForm.Other1'))
        self.assertEqual(list(w.open_forms),[2])
        with self.assertRaisesRegex(ValueError,'unknown'):w.exchange(request('select',generation=1))

    def test_unknown_selection_and_boolean_identity_refused(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'))
        for key in (True,0,2,'1'):
            with self.assertRaisesRegex(ValueError,'unknown'):w.exchange(request('select',generation=key))

    def test_failed_second_open_preserves_first_form(self):
        mapping=self.many_forms();mapping['CommonForms/Other1/Ext/Form.xml']=b'<Broken/>'
        w=self.workspace(mapping);w.exchange(request('open',name='CommonForm.Main'));first=w.form
        state=w.exchange(request('open',name='CommonForm.Other1'))['result']['state']
        self.assertIsNotNone(state['error']);self.assertIs(w.form,first);self.assertEqual(len(w.open_forms),1)

    def test_object_inventory_filters_declared_metadata_without_compiling(self):
        w=self.workspace()
        state=w.exchange(request('objects',query='helpers',family='CommonModule'))['result']['state']
        self.assertEqual(state['objects'],['CommonModule.Helpers']);self.assertIsNone(w.form)
        detail=w.exchange(request('inspect',name='CommonModule.Helpers'))['result']['state']['object_detail']
        self.assertEqual(detail['execution'],'metadata_only');self.assertFalse(detail['storage_granted'])
        self.assertEqual(detail['forms'],[]);self.assertEqual(detail['source_path'],'CommonModules/Helpers.xml')

    def test_object_common_form_can_open_despite_unrelated_form_search(self):
        w=self.workspace();w.exchange(request('search',query='missing'))
        detail=w.exchange(request('inspect',name='CommonForm.Main'))['result']['state']['object_detail']
        self.assertEqual(detail['forms'],['CommonForm.Main'])
        self.assertTrue(w.exchange(request('open',name='CommonForm.Main'))['result']['state']['active'])

    def test_object_inspection_requires_visible_identity_and_known_family(self):
        w=self.workspace();w.exchange(request('objects',query='Helpers',family=''))
        for name in ('CommonForm.Main','missing'):
            with self.assertRaisesRegex(ValueError,'visible'):w.exchange(request('inspect',name=name))
        for query,family in [('x'*129,''),('', 'Arbitrary'),(None,'')]:
            with self.assertRaisesRegex(ValueError,'search'):w.exchange(request('objects',query=query,family=family))

    def test_object_navigation_keeps_open_form_state(self):
        w=self.workspace();w.exchange(request('open',name='CommonForm.Main'));first=w.form
        w.exchange(request('objects',query='Helpers',family='CommonModule'));w.exchange(request('inspect',name='CommonModule.Helpers'))
        self.assertIs(w.form,first);self.assertEqual(w.generation,1)

    def test_catalog_owned_form_association_uses_exact_owner(self):
        mapping=files();mapping['Configuration.xml']=mapping['Configuration.xml'].replace(b'</ChildObjects>',b'<Catalog>Items</Catalog><Catalog>ItemsOther</Catalog></ChildObjects>')
        for name in ('Items','ItemsOther'):
            mapping['Catalogs/'+name+'.xml']=xml('Catalog',name,children='<Form>Main</Form>')
            from uuid import uuid5, NAMESPACE_URL
            raw=xml('Form','Main',properties='<FormType>Managed</FormType>')
            mapping['Catalogs/'+name+'/Forms/Main.xml']=raw.replace(str(uuid5(NAMESPACE_URL,'Form/Main')).encode(),str(uuid5(NAMESPACE_URL,name+'/Form/Main')).encode())
            mapping['Catalogs/'+name+'/Forms/Main/Ext/Form.xml']=FORM
            mapping['Catalogs/'+name+'/Forms/Main/Ext/Form/Module.bsl']=mapping['CommonForms/Main/Ext/Form/Module.bsl']
        w=self.workspace(mapping)
        detail=w.exchange(request('inspect',name='Catalog.Items'))['result']['state']['object_detail']
        self.assertEqual(detail['forms'],['Catalog.Items.Form.Main'])
        w.exchange(request('search',query='none'));self.assertTrue(w.exchange(request('open',name=detail['forms'][0]))['result']['state']['active'])

    def test_object_inventory_utf8_budget_and_search_all_names(self):
        import json
        from itertools import accumulate
        from types import SimpleNamespace
        from yadinassi.ui.protocol import encode_line,MAX_LINE_BYTES
        w=self.workspace();w.objects={'Catalog.'+'Я'*120+str(i):SimpleNamespace(family='Catalog',path='Catalogs/Item.xml') for i in range(500)};w.object_families=['Catalog']
        state=w.snapshot()['state'];self.assertGreater(state['omitted_objects'],0)
        names = sorted(w.objects)
        size = accumulate(len(json.dumps(name, ensure_ascii=False).encode('utf-8'))+1 for name in names)
        count = min(256, sum(total <= 16384 for total in size))
        self.assertEqual(state['objects'], names[:count])
        self.assertEqual(state['omitted_objects'], len(names)-count)
        self.assertLess(len(encode_line(w.exchange(request()))),MAX_LINE_BYTES)
        state=w.exchange(request('objects',query='499',family='Catalog'))['result']['state']
        self.assertEqual(len(state['objects']),1);self.assertEqual(state['omitted_objects'],0)

    def test_family_inventory_is_byte_bounded(self):
        from types import SimpleNamespace
        from yadinassi.ui.protocol import encode_line,MAX_LINE_BYTES
        app=SimpleNamespace(require_open=lambda:None,constant_store=None,source=SimpleNamespace(name='Demo'))
        app.metadata=SimpleNamespace(_inventory={str(i)+'.xml':SimpleNamespace(path=str(i)+'.xml',family='Future'+'Я'*100+str(i),name='Entry') for i in range(2000)})
        w=SourceWorkspace(app);self.assertGreater(w.snapshot()['state']['omitted_families'],0)
        self.assertLess(len(encode_line(w.exchange(request()))),MAX_LINE_BYTES)

    def test_ambiguous_logical_metadata_identity_fails_explicitly(self):
        from types import SimpleNamespace
        app=SimpleNamespace(require_open=lambda:None,constant_store=None)
        app.metadata=SimpleNamespace(_inventory={p:SimpleNamespace(path=p,family='CommonForm',name='Same') for p in ('CommonForms/Same.xml','Other/Same.xml')})
        with self.assertRaisesRegex(ValueError,'ambiguous metadata full name'):
            SourceWorkspace(app)
        app.metadata._inventory['Other/Same.xml'].name='same'
        with self.assertRaisesRegex(ValueError,'ambiguous metadata full name'):
            SourceWorkspace(app)

    def navigation_workspace(self, command='OpenForm("CommonForm.Other1", New Structure("Greeting", "from-parent"));', side='AtClient'):
        mapping=self.many_forms()
        mapping['CommonForms/Main/Ext/Form/Module.bsl']=('&AtServer\nProcedure Created(Cancel, StandardProcessing)\n Greeting="parent";\nEndProcedure\n&'+side+'\nProcedure Go(Command)\n'+command+'\nEndProcedure').encode()
        if side == 'AtServer':
            mapping['CommonForms/Main/Ext/Form/Module.bsl']=('&AtServer\nProcedure Created(Cancel, StandardProcessing)\nEndProcedure\n&AtServer\nProcedure ServerGo()\n'+command+'\nEndProcedure\n&AtClient\nProcedure Go(Command)\nServerGo();\nEndProcedure').encode()
        mapping['CommonForms/Other1/Ext/Form/Module.bsl']=b'&AtServer\nProcedure Created(Cancel, StandardProcessing)\n Greeting=Parameters.Greeting;\nEndProcedure\n&AtClient\nProcedure Go(Command)\n Greeting="child";\nEndProcedure'
        return self.workspace(mapping)

    def invoke_navigation(self,w):
        w.exchange(request('open',name='CommonForm.Main'))
        w.exchange(request('form',generation=w.generation,request=form_request()))
        return w.exchange(request('form',generation=w.generation,request=form_request('event',event='command',revision=w.form.client.session.revision,control='GoButton')))

    def test_bsl_openform_creates_child_with_typed_parameters(self):
        w=self.navigation_workspace();reply=self.invoke_navigation(w)
        self.assertIsNone(reply['result']['result']['error']);self.assertEqual(w.selected,'CommonForm.Other1');self.assertEqual(len(w.open_forms),2)
        w.exchange(request('form',generation=w.generation,request=form_request()))
        self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'],'from-parent')
        w.exchange(request('select',generation=1));self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'],'parent')

    def test_russian_openform_alias(self):
        w=self.navigation_workspace('ОткрытьФорму("CommonForm.Other1", Новый Структура("Greeting", "ru"));');self.invoke_navigation(w)
        w.exchange(request('form',generation=w.generation,request=form_request()))
        self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'],'ru')

    def test_navigation_parameters_are_snapshotted_before_later_mutation(self):
        w=self.navigation_workspace('p=New Structure("Greeting","before"); OpenForm("CommonForm.Other1",p); p.Greeting="after";');self.invoke_navigation(w)
        w.exchange(request('form',generation=w.generation,request=form_request()))
        self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'],'before')

    def test_openform_snapshots_each_scalar_parameter_with_one_owned_encoding(self):
        import sys
        from decimal import Decimal
        from yadinassi.temporal.dates import date
        from yadinassi.types.values import NULL
        from yadinassi.ui.configuration_app import _parameters, _encode_scalar

        command = ('P=New Structure("Greeting,Whole,Fraction,Flag,When,Missing,Empty", '
                   '"before",42,1.25,True,Date(2026,12,13),Undefined,Null); '
                   'For I=1 To 57 Do P.Insert("Extra"+String(I),I); EndDo; '
                   'OpenForm("CommonForm.Other1",P); P.Greeting="after";')
        w = self.navigation_workspace(command)
        active = False
        encoded = 0
        def profile(frame, event, arg):
            nonlocal active, encoded
            if frame.f_code is _parameters.__code__:
                if event == 'call': active = True
                elif event == 'return': active = False
            elif active and event == 'call' and frame.f_code is _encode_scalar.__code__:
                encoded += 1
        previous = sys.getprofile()
        try:
            sys.setprofile(profile)
            reply = self.invoke_navigation(w)
        finally:
            sys.setprofile(previous)
        self.assertIsNone(reply['result']['result']['error'])
        self.assertEqual(w.selected, 'CommonForm.Other1')
        opened = w.exchange(request('form', generation=w.generation, request=form_request()))
        self.assertIsNone(opened['result']['result']['error'])
        self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'], 'before')
        expected = {'Greeting':'before','Whole':Decimal(42),'Fraction':Decimal('1.25'),
                    'Flag':True,'When':date(2026,12,13),'Missing':None,'Empty':NULL}
        expected.update((f'Extra{i}', Decimal(i)) for i in range(1,58))
        for session in (w.form.client.session, w.form.server.session):
            values = {item.key: item.value for item in session._parameters}
            self.assertEqual(values, expected)
            self.assertIs(type(values['Whole']), Decimal)
        self.assertEqual(encoded, len(expected))

    def test_failed_handler_discards_deferred_navigation(self):
        w=self.navigation_workspace('OpenForm("CommonForm.Other1"); Raise "stop";');reply=self.invoke_navigation(w)
        self.assertIsNotNone(reply['result']['result']['error']);self.assertEqual(len(w.open_forms),1);self.assertEqual(w.pending_navigation,[])
        w.exchange(request());self.assertEqual(len(w.open_forms),1)

    def test_undeclared_target_and_unsupported_owner_arguments_fail(self):
        for command in ('OpenForm("CommonForm.Missing");','OpenForm("CommonForm.Other1",Undefined,Undefined);','OpenForm("CommonForm.Other1",New Array);'):
            with self.subTest(command=command):
                w=self.navigation_workspace(command);reply=self.invoke_navigation(w)
                self.assertIsNotNone(reply['result']['result']['error']);self.assertEqual(len(w.open_forms),1)

    def test_server_handler_cannot_enqueue_client_navigation(self):
        w=self.navigation_workspace('OpenForm("CommonForm.Other1");',side='AtServer');reply=self.invoke_navigation(w)
        self.assertIsNotNone(reply['result']['result']['error']);self.assertEqual(len(w.open_forms),1)

    def test_navigation_does_not_expire_after_256_child_forms(self):
        w = self.navigation_workspace()
        w.exchange(request('open', name='CommonForm.Main'))
        w.exchange(request('form', generation=1, request=form_request()))
        parent = w.form
        for index in range(257):
            reply = w.exchange(request('form', generation=1, request=form_request(
                'event', event='command', revision=parent.client.session.revision, control='GoButton')))
            self.assertIsNone(reply['result']['result']['error'], f'opening child {index + 1}')
            child = w.generation
            w.exchange(request('form', generation=child, request=form_request()))
            w.exchange(request('form', generation=child, request=form_request(
                'event', event='close', revision=w.form.client.session.revision)))
            w.exchange(request('select', generation=1))
        self.assertIs(w.form, parent)
        self.assertFalse(parent.client.session.closed)
        with self.assertRaisesRegex(ValueError, 'stale'):
            w.exchange(request('form', generation=child, request=form_request()))

    def test_idle_or_hidden_navigation_callback_refused(self):
        w=self.navigation_workspace();w.exchange(request('open',name='CommonForm.Main'));interpreter=w.form.client.session.interpreter
        with self.assertRaisesRegex(ValueError,'active client'):interpreter._open_source_form('CommonForm.Other1')
        w.exchange(request('open',name='CommonForm.Other1'))
        with self.assertRaisesRegex(ValueError,'inactive'):w._request_navigation(1,'CommonForm.Main')

    def test_broken_target_keeps_original_form_and_visible_diagnostic(self):
        mapping=self.many_forms();mapping['CommonForms/Other1/Ext/Form.xml']=b'<Broken/>'
        mapping['CommonForms/Main/Ext/Form/Module.bsl']=b'&AtServer\nProcedure Created(Cancel,StandardProcessing)\nEndProcedure\n&AtClient\nProcedure Go(Command)\nOpenForm("CommonForm.Other1");\nEndProcedure'
        w=self.workspace(mapping);self.invoke_navigation(w)
        self.assertEqual(w.selected,'CommonForm.Main');self.assertIn('OpenForm CommonForm.Other1',w.exchange(request())['result']['state']['error']);self.assertEqual(len(w.open_forms),1)

    def test_onchange_navigation_is_explicit_error_not_stale_generation(self):
        mapping=self.many_forms()
        mapping['CommonForms/Main/Ext/Form.xml']=FORM.replace(b'LabelField',b'InputField').replace(b'<DataPath>Greeting</DataPath>',b'<DataPath>Greeting</DataPath><Events><Event name="OnChange">Changed</Event></Events>')
        mapping['CommonForms/Main/Ext/Form/Module.bsl']+=b'\n&AtClient\nProcedure Changed(Item)\nOpenForm("CommonForm.Other1");\nEndProcedure'
        w=self.workspace(mapping);w.exchange(request('open',name='CommonForm.Main'));w.exchange(request('form',generation=1,request=form_request()))
        reply=w.exchange(request('form',generation=1,request=form_request('event',event='change',revision=w.form.client.session.revision,control='GreetingLabel',value={'type':'String','value':'edit'})))
        self.assertIsNotNone(reply['result']['result']['error']);self.assertEqual(w.generation,1);self.assertEqual(len(w.open_forms),1)

class SourceStartupNavigationTests(unittest.TestCase):
    def app(self, code, form_code=None):
        mapping=files() if form_code is None else files(form_code)
        mapping['Ext/ManagedApplicationModule.bsl']=code.encode()
        app=SourceApplication(import_source(mapping));self.addCleanup(app.close)
        return app

    def test_onstart_opens_actual_form_with_copied_parameters(self):
        app=self.app('''Procedure OnStart()
 P = New Structure("Text", "startup");
 OpenForm("CommonForm.Main", P);
 P.Text = "changed";
EndProcedure''', b'''&AtServer
Procedure Created(Cancel, StandardProcessing)
 Greeting = Parameters.Text;
EndProcedure
&AtClient
Procedure Go(Command)
EndProcedure''')
        w=SourceWorkspace.start(app)
        self.assertEqual(w.selected,'CommonForm.Main')
        self.assertIsNone(w.form.exchange(form_request())['result']['error'])
        self.assertEqual(dict(w.form.client.session.snapshot().attributes)['Greeting'],'startup')
        for _ in range(2):w.exchange(request())
        self.assertEqual(len(w.open_forms),1)
        with self.assertRaisesRegex(ValueError,'fresh'):SourceWorkspace.start(app)

    def test_cancel_discards_pending_and_never_constructs_form(self):
        app=self.app('''Procedure BeforeStart(Cancel)
 OpenForm("CommonForm.Main"); Cancel = True;
EndProcedure''')
        with patch('yadinassi.ui.source_workspace.SourceFormController') as create:
            self.assertIsNone(SourceWorkspace.start(app));create.assert_not_called()
        self.assertEqual(app.state,'cancelled')

    def test_exception_discards_pending_and_never_constructs_form(self):
        app=self.app('''Procedure OnStart()
 OpenForm("CommonForm.Main"); Raise "startup failed";
EndProcedure''')
        with patch('yadinassi.ui.source_workspace.SourceFormController') as create:
            with self.assertRaises(Exception):SourceWorkspace.start(app)
            create.assert_not_called()
        self.assertEqual(app.state,'failed')

    def test_unknown_form_is_visible_error_without_destroying_session(self):
        w=SourceWorkspace.start(self.app('OpenForm("CommonForm.Absent");'))
        self.assertIn('declared source form',w.error)
        self.assertEqual(w.open_forms,{})
        w.application.require_open()
        w.exchange(request('open',name='CommonForm.Main'))
        self.assertEqual(w.selected,'CommonForm.Main')

    def test_startup_can_open_nine_live_forms(self):
        app = self.app('For I = 1 To 9 Do OpenForm("CommonForm.Main"); EndDo;')
        w = SourceWorkspace.start(app)
        self.assertEqual(list(w.open_forms), list(range(1, 10)))
        self.assertEqual(w.generation, 9)
        self.assertTrue(all(w._live(form) for _, form in w.open_forms.values()))


    def _owned_choice_workspace(self, on_close=None, before_close=None, *, completion_options=None, open_error=None):
        mapping = owned_choice_files(on_close, before_close)
        if completion_options is not None:
            owner = 'CommonForms/Main/Ext/Form/Module.bsl'
            mapping[owner] = mapping[owner].replace(b', ThisObject);',
                b', ThisObject' + completion_options
                + b' New CallbackDescription("Completed", ThisObject, New Structure("Tag", "close")));')
            mapping[owner] = mapping[owner].replace(
                b'If Source.FormName = "CommonForm.Details" And Result = Date(2026,12,13) Then',
                b'If Source.FormName = "CommonForm.Details" Then')
            mapping[owner] += b"""
&AtClient
Procedure Completed(Result, Extra) Export
 If Result = Undefined Then
  Greeting = Greeting + " plain";
 ElsIf Result.BeginOfPeriod = Date(2026,12,13) And Result.EndOfPeriod = Date(2026,12,14) Then
  Greeting = Greeting + " " + Extra.Tag;
 EndIf;
EndProcedure
"""
            child_module = 'CommonForms/Details/Ext/Form/Module.bsl'
            mapping[child_module] = mapping[child_module].replace(b'NotifyChoice(Parameters.Picked);',
                b'Close(New Structure("BeginOfPeriod,EndOfPeriod", Parameters.Picked, Date(2026,12,14)));')
        app = SourceApplication(import_source(mapping))
        self.addCleanup(app.close)
        w = SourceWorkspace.start(app)
        self.assertEqual(list(w.open_forms), [1, 2])
        def hello(generation):
            w.exchange(request('select',generation=generation))
            return w.exchange(request('form',generation=generation,request=form_request()))
        def command():
            return w.exchange(request('form',generation=w.generation,request=form_request('event',event='command',
                revision=w.form.client.session.revision,control='GoButton')))
        def greeting(generation):
            return dict(w.open_forms[generation][1].client.session.snapshot().attributes)['Greeting']
        hello(2)
        hello(1)
        reply=command()
        error = reply['result']['result']['error']
        if open_error is not None:
            self.assertEqual(error, open_error, reply)
            self.assertEqual(list(w.open_forms), [1, 2])
            self.assertEqual(w.generation, 1)
            return
        self.assertIsNone(error, reply)
        child=w.generation
        self.assertEqual(child, 3)
        hello(child)
        return w, child, command, greeting

    def test_close_result_completes_only_the_opening_instance(self):
        for options in (b', Undefined, Undefined, Undefined,', b',,,,'):
            with self.subTest(options=options):
                w, child, command, greeting = self._owned_choice_workspace(completion_options=options)
                reply = command()
                self.assertIsNone(reply['result']['result']['error'], reply)
                self.assertEqual(w.generation, 1)
                self.assertNotIn(child, w.open_forms)
                self.assertEqual(greeting(1), 'original close')
                self.assertEqual(greeting(2), 'original')

    def test_owned_child_close_retires_after_its_owner_has_closed(self):
        for open_another_child in (False, True):
            with self.subTest(open_another_child=open_another_child):
                w, child, command, greeting = self._owned_choice_workspace(completion_options=b',,,,')
                w.exchange(request('select', generation=1))
                self.assertIsNone(self._close_owned_choice(w, 1)['error'])
                if open_another_child:
                    w.exchange(request('select', generation=2))
                    self.assertIsNone(command()['result']['result']['error'])
                    self.assertEqual(w.generation, 4)
                w.exchange(request('select', generation=child))
                reply = command()['result']['result']
                self.assertIsNone(reply['error'], reply)
                self.assertEqual(reply['state']['kind'], 'closed')
                self.assertEqual(w.generation, 4 if open_another_child else 2)
                self.assertNotIn(child, w.open_forms)
                self.assertNotIn(child, w.owners)
                self.assertNotIn(child, w.completions)
                self.assertEqual(greeting(2), 'original')
                with self.assertRaisesRegex(ValueError, 'stale'):
                    w.exchange(request('form', generation=child, request=form_request()))

    def test_workspace_open_does_not_reuse_owned_child_as_standalone_form(self):
        w, child, _, _ = self._owned_choice_workspace()
        state = w.exchange(request('open', name='CommonForm.Details'))['result']['state']
        self.assertIsNone(state['error'])
        standalone = state['generation']
        self.assertNotEqual(standalone, child)
        self.assertTrue(state['active'])
        w.exchange(request('select', generation=child))
        state = w.exchange(request('open', name='CommonForm.Details'))['result']['state']
        self.assertEqual(state['generation'], standalone)

    def test_closing_last_owned_form_does_not_select_a_closed_generation(self):
        w, child, command, _ = self._owned_choice_workspace(completion_options=b',,,,')
        for owner in (1, 2):
            w.exchange(request('select', generation=owner))
            self.assertIsNone(self._close_owned_choice(w, owner)['error'])
        w.exchange(request('select', generation=child))
        self.assertEqual(command()['result']['result']['state']['kind'], 'closed')
        state = w.exchange(request('snapshot'))['result']['state']
        self.assertFalse(state['any_active'])
        self.assertIsNone(state['selected'])
        self.assertEqual(state['generation'], 0)

    def test_other_open_form_completion_options_are_not_admitted(self):
        for options in (b',, Undefined,,', b',,,', b', Undefined, True, Undefined,'):
            with self.subTest(options=options):
                self._owned_choice_workspace(completion_options=options, open_error='event_failed')

    def test_refused_close_does_not_leak_result_into_later_close(self):
        w, child, command, greeting = self._owned_choice_workspace(
            before_close='If Greeting <> "refused" Then Greeting = "refused"; Cancel = True; EndIf;',
            completion_options=b', Undefined, Undefined, Undefined,')
        reply = command()
        self.assertIsNone(reply['result']['result']['error'], reply)
        self.assertEqual(w.generation, child)
        self.assertEqual(greeting(1), 'original')
        revision = w.form.client.session.revision
        reply = w.exchange(request('form', generation=child,
            request=form_request('event', event='close', revision=revision)))
        self.assertIsNone(reply['result']['result']['error'], reply)
        self.assertEqual(w.generation, 1)
        self.assertEqual(greeting(1), 'original plain')
        self.assertEqual(greeting(2), 'original')

    def test_failed_on_close_does_not_run_completion(self):
        w, child, command, greeting = self._owned_choice_workspace(
            on_close='Raise "failed close";', completion_options=b', Undefined, Undefined, Undefined,')
        reply = command()
        self.assertEqual(reply['result']['result']['error'], 'event_failed')
        self.assertEqual(w.generation, child)
        self.assertEqual(greeting(1), 'original')
        self.assertEqual(greeting(2), 'original')

    def test_owned_date_choice_targets_only_the_originating_live_instance(self):
        w, child, command, greeting = self._owned_choice_workspace('NotifyChoice(Undefined);')
        self.assertIsNone(command()['result']['result']['error'])
        self.assertEqual((greeting(1),greeting(2)), ('original choice','original'))
        self.assertNotIn(child,w.open_forms)
        with self.assertRaisesRegex(ValueError, 'stale'):
            w.exchange(request('form',generation=child,request=form_request()))
        self.assertEqual(greeting(1), 'original choice')

    def _close_owned_choice(self, w, child):
        return w.exchange(request('form', generation=child, request=form_request(
            'event', event='close', revision=w.form.client.session.revision)))['result']['result']

    def test_owned_onclose_choice_delivers_explicit_undefined_to_owner_once(self):
        w, child, _, greeting = self._owned_choice_workspace('NotifyChoice(Undefined);')
        reply = self._close_owned_choice(w, child)
        self.assertIsNone(reply['error'], reply)
        self.assertNotIn(child, w.open_forms)
        self.assertEqual(w.generation, 1)
        self.assertEqual((greeting(1), greeting(2)), ('original cancel', 'original'))
        with self.assertRaisesRegex(ValueError, 'stale'):
            self._close_owned_choice(w, child)
        self.assertEqual(greeting(1), 'original cancel')

    def test_owned_plain_close_is_silent(self):
        w, child, _, greeting = self._owned_choice_workspace()
        self.assertIsNone(self._close_owned_choice(w, child)['error'])
        self.assertNotIn(child, w.open_forms)
        self.assertEqual((greeting(1), greeting(2)), ('original', 'original'))

    def test_owned_close_failure_and_refusal_do_not_deliver(self):
        for on_close, before_close, error in (
                ('NotifyChoice(Undefined); Raise "failed close";', None, 'event_failed'),
                ('NotifyChoice(Undefined);', 'Cancel = True;', None)):
            with self.subTest(on_close=on_close, before_close=before_close):
                w, child, command, greeting = self._owned_choice_workspace(on_close, before_close)
                for run in (lambda: self._close_owned_choice(w, child),
                            lambda: command()['result']['result']):
                    reply = run()
                    self.assertEqual(reply['error'], error)
                    self.assertIn(child, w.open_forms)
                    self.assertIsNone(w.pending_choice)
                    self.assertEqual((greeting(1), greeting(2)), ('original', 'original'))

    def test_startup_capability_does_not_survive_start(self):
        app=self.app('');SourceWorkspace.start(app)
        with self.assertRaises(Exception):app.interpreter.execute('OpenForm("CommonForm.Main");')

    def test_invalid_parameters_do_not_open_any_forms(self):
        app=self.app('OpenForm("CommonForm.Main", New Array);')
        with patch('yadinassi.ui.source_workspace.SourceFormController') as create:
            with self.assertRaises(Exception):SourceWorkspace.start(app)
            create.assert_not_called()
        self.assertEqual(app.state,'failed')

    def test_headless_startup_does_not_gain_openform(self):
        app=self.app('OpenForm("CommonForm.Main");')
        with self.assertRaises(Exception):app.start()
        self.assertEqual(app.state,'failed')
