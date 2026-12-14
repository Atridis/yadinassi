"""Owned CommonForm selection on the actual host/replica path."""
import unittest

from configuration_form_results_fixture import CHILD_FORM, CHILD_MODULE, OWNER_MODULE, sources
from test_configuration_form_results import HostFixture


def choice_sources(action='NotifyChoice(Date(2026, 12, 13));'):
    files = sources(opening='OpenForm("CommonForm.Details", New Structure("Message", "choose"), ThisObject);',
                    accept=action)
    form = 'CommonForms/Welcome/Ext/Form.xml'
    files[form] = files[form].replace(b'</Events>', b'<Event name="ChoiceProcessing">Selected</Event></Events>')
    files[OWNER_MODULE] += b'''
&AtClient
Procedure Selected(Result, Source)
 If Source.FormName = "CommonForm.Details" And Result = Date(2026, 12, 13) Then
  Greeting = "selected";
 ElsIf Source.FormName = "CommonForm.Details" And Result = Undefined Then
  Greeting = "cancelled";
 EndIf;
 Extra.Calls = Extra.Calls + 1;
EndProcedure
'''
    return files


class OwnedFormChoiceTests(HostFixture, unittest.TestCase):
    def test_date_goes_to_the_declared_event_of_the_actual_owner(self):
        _, app, packets = self.host(choice_sources())
        unrelated = self.open(app, token='unrelated')
        owner = self.open(app)
        opened = self.event(app, owner)
        self.assertIsNone(opened['form']['result']['error'], opened)
        child = app.active
        self.assertNotIn(child, (unrelated, owner))
        before = len(packets)
        result = self.event(app, child, 'AcceptButton')
        self.assertIsNone(result['form']['result']['error'], result)
        self.assertIsNone(result['error'], result)
        self.assertEqual(self.greeting(app, owner), 'selected')
        self.assertEqual(self.extra(app, owner).get('Calls'), 1)
        self.assertEqual(self.greeting(app, unrelated), 'owner')
        self.assertNotIn(child, app.sessions)
        self.assertEqual([update['session'] for update in result['updates']], [owner])
        self.assertFalse(any(p['session'] == unrelated for p in packets[before:]))

    def test_plain_close_does_not_invent_a_choice(self):
        _, app, _, owner, child = self.pair(choice_sources())
        closed = self.event(app, child, event='close')
        self.assertIsNone(closed['error'], closed)
        self.assertEqual(closed['updates'], [])
        self.assertEqual(self.greeting(app, owner), 'owner')
        self.assertEqual(self.extra(app, owner).get('Calls'), 0)
        self.assertNotIn(child, app.sessions)

    @staticmethod
    def notify_on_close(files, action='NotifyChoice(Undefined);'):
        files[CHILD_FORM] = files[CHILD_FORM].replace(
            b'</Events>', b'<Event name="OnClose">Closing</Event></Events>')
        files[CHILD_MODULE] += ("""
&AtClient
Procedure Closing(Exit)
 If Not Exit Then
  """ + action + """
 EndIf;
EndProcedure
""").encode()
        return files

    def test_interactive_close_publishes_explicit_choice_once(self):
        _, app, _, owner, child = self.pair(self.notify_on_close(choice_sources()))
        result = self.event(app, child, event='close')
        self.assertIsNone(result['form']['result']['error'], result)
        self.assertIsNone(result['error'], result)
        self.assertEqual(self.greeting(app, owner), 'cancelled')
        self.assertEqual(self.extra(app, owner).get('Calls'), 1)
        self.assertNotIn(child, app.sessions)
        self.assertNotIn(child, app._close_requests)
        self.assertEqual([update['session'] for update in result['updates']], [owner])

    def test_on_close_cannot_overwrite_preselected_date(self):
        _, app, _, owner, child = self.pair(self.notify_on_close(choice_sources()))
        result = self.event(app, child, 'AcceptButton')
        self.assertIsNone(result['form']['result']['error'], result)
        self.assertEqual(self.greeting(app, owner), 'selected')
        self.assertEqual(self.extra(app, owner).get('Calls'), 1)
        self.assertNotIn(child, app.sessions)

    def test_failed_on_close_discards_notification(self):
        files = self.notify_on_close(choice_sources(), 'NotifyChoice(Undefined); Raise "closing failed";')
        _, app, _, owner, child = self.pair(files)
        result = self.event(app, child, event='close')
        self.assertEqual(result['form']['result']['error'], 'event_failed')
        self.assertEqual(result['updates'], [])
        self.assertEqual(self.extra(app, owner).get('Calls'), 0)
        self.assertIn(child, app.sessions)
        self.assertNotIn(child, app._close_requests)

    def test_explicit_undefined_is_still_a_choice_notification(self):
        _, app, _, owner, child = self.pair(choice_sources('NotifyChoice(Undefined);'))
        result = self.event(app, child, 'AcceptButton')
        self.assertIsNone(result['error'], result)
        self.assertEqual(self.greeting(app, owner), 'cancelled')
        self.assertEqual(self.extra(app, owner).get('Calls'), 1)

    def test_failed_child_action_does_not_deliver_a_queued_choice(self):
        _, app, _, owner, child = self.pair(
            choice_sources('NotifyChoice(Date(2026, 12, 13)); Raise "after selection";'))
        result = self.event(app, child, 'AcceptButton')
        self.assertEqual(result['form']['result']['error'], 'event_failed')
        self.assertEqual(result['updates'], [])
        self.assertIn(child, app.sessions)
        self.assertIsNone(self.event(app, child, event='close')['error'])
        self.assertEqual(self.extra(app, owner).get('Calls'), 0)

    def test_refused_close_does_not_publish_or_replay_selection(self):
        files = choice_sources()
        files[CHILD_FORM] = files[CHILD_FORM].replace(
            b'</Events>', b'<Event name="BeforeClose">Refuse</Event></Events>')
        files[CHILD_MODULE] += b"""
&AtClient
Procedure Refuse(Cancel, Exit, Warning, StandardProcessing)
 Cancel = True;
EndProcedure
"""
        _, app, _, owner, child = self.pair(self.notify_on_close(files))
        result = self.event(app, child, 'AcceptButton')
        self.assertEqual(result['updates'], [])
        self.assertIn(child, app.sessions)
        self.assertEqual(self.extra(app, owner).get('Calls'), 0)

    def test_russian_forms_and_source_name_alias(self):
        files = choice_sources('ОповеститьОВыборе(Дата(2026, 12, 13));')
        form = 'CommonForms/Welcome/Ext/Form.xml'
        files[form] = files[form].decode().replace('ChoiceProcessing', 'ОбработкаВыбора').encode()
        files[OWNER_MODULE] = (files[OWNER_MODULE].decode()
            .replace('OpenForm(', 'ОткрытьФорму(').replace('Source.FormName', 'Source.ИмяФормы').encode())
        _, app, _, owner, child = self.pair(files)
        result = self.event(app, child, 'AcceptButton')
        self.assertIsNone(result['error'], result)
        self.assertEqual(self.greeting(app, owner), 'selected')
