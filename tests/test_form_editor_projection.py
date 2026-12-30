"""Trusted scalar editor metadata does not widen value/storage admission."""
from decimal import Decimal
import unittest
import sys
from collections import Counter

from yadinassi.temporal.dates import BSLDate, date, MAX_TICKS
from yadinassi.forms.form_model import BSLFormAttribute
from yadinassi.forms.form_replication import ReplicatedFormServer, _decode_form_scalar
from yadinassi.forms.form_tables import FormTableColumn, FormTableSchema
from yadinassi.execution.invocation import InvocationBinding, _encode_scalar
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.types.type_qualifiers import (BSLNumberQualifiers, BSLStringQualifiers,
    BSLDateQualifiers, BSLAllowedSign, BSLAllowedLength, BSLDateFractions)
from yadinassi.ui.form_app import FormController, PROTOCOL
from yadinassi.ui.form_package import ClientPackage
from yadinassi.ui.protocol import encode_line, encode_value


def description(kind, *, number=None, string=None, parts=None):
    return BSLTypeDescription(kind, number, string,
        None if parts is None else BSLDateQualifiers(parts))


HANDLERS = (InvocationBinding('Changed', 1, ('Element',), False),)
CLIENT = '''&AtClient
Procedure Changed(Element)
    Changes = Changes + 1;
EndProcedure
'''
SERVER = '''&AtServer
Procedure Create(Cancel, StandardProcessing)
    F = Items.Add("WhenField", Type("FormField")); F.DataPath = "When";
    F.SetAction("OnChange", "Changed");
    F = Items.Add("DayField", Type("FormField")); F.DataPath = "Day";
    F.SetAction("OnChange", "Changed");
    F = Items.Add("TimeField", Type("FormField")); F.DataPath = "Clock";
    F.SetAction("OnChange", "Changed");
    F = Items.Add("CodeField", Type("FormField")); F.DataPath = "Code";
    F.SetAction("OnChange", "Changed");
    F = Items.Add("AmountField", Type("FormField")); F.DataPath = "Amount";
    F.SetAction("OnChange", "Changed");
    T = Items.Add("Grid", Type("FormTable")); T.DataPath = "Lines";
    T.SetAction("OnChange", "Changed");
    R = Lines.Add(); R.When = Date(2024, 2, 29, 12, 30, 45);
EndProcedure
'''


def pair(*, client_source=CLIENT, server_source=SERVER, endpoints=None, bindings=()):
    kinds = {
        'When': description('Date'),
        'Day': description('Date', parts=BSLDateFractions.DATE),
        'Clock': description('Date', parts=BSLDateFractions.TIME),
        'Code': description('String', string=BSLStringQualifiers(Decimal(5), BSLAllowedLength.FIXED)),
        'Amount': description('Number', number=BSLNumberQualifiers(Decimal(5), Decimal(2), BSLAllowedSign.NONNEGATIVE)),
        'Changes': description('Number'),
    }
    schema = FormTableSchema('Lines', tuple(FormTableColumn(name, kinds[name])
        for name in ('When', 'Day', 'Clock', 'Code', 'Amount')))
    server = ReplicatedFormServer(server_source, {} if endpoints is None else endpoints, handlers=HANDLERS,
        attributes=tuple(BSLFormAttribute(name, kind) for name, kind in kinds.items()),
        tables=(schema,), bindings={'OnCreateAtServer': 'Create'})
    controller = FormController(ClientPackage(client_source, HANDLERS, bindings), server.exchange)
    controller.exchange({'jsonrpc':'2.0','id':1,'method':'form.hello','params':{'protocol':PROTOCOL}})
    return controller, server


def change(controller, control, value, **extra):
    return controller.exchange({'jsonrpc':'2.0','id':2,'method':'form.event','params':{
        'event':'cell' if extra else 'change','revision':controller.session.revision,
        'control':control,'value':encode_value(value),**extra}})['result']


class EditorDescriptionTests(unittest.TestCase):
    def test_unqualified_number_has_closed_descriptor(self):
        self.assertEqual(FormController._editor_description(description('Number')),
            {'kind':'number','digits':0,'scale':0,'nonnegative':False})

    def test_qualified_number_preserves_exact_counts_and_sign(self):
        kind = description('Number', number=BSLNumberQualifiers(Decimal(12), Decimal(4), BSLAllowedSign.NONNEGATIVE))
        self.assertEqual(FormController._editor_description(kind),
            {'kind':'number','digits':12,'scale':4,'nonnegative':True})

    def test_fixed_string_uses_utf16_length_metadata(self):
        kind = description('String', string=BSLStringQualifiers(Decimal(5), BSLAllowedLength.FIXED))
        self.assertEqual(FormController._editor_description(kind),{'kind':'string','length':5,'fixed':True})

    def test_unqualified_string_is_not_claimed_fixed(self):
        self.assertEqual(FormController._editor_description(description('String')),
            {'kind':'string','length':0,'fixed':False})

    def test_date_parts_are_closed_literals(self):
        for parts, expected in ((BSLDateFractions.DATE_TIME,'dateTime'), (BSLDateFractions.DATE,'date'), (BSLDateFractions.TIME,'time')):
            with self.subTest(parts=parts):
                self.assertEqual(FormController._editor_description(description('Date',parts=parts)),
                    {'kind':'date','parts':expected})

    def test_boolean_and_unknown_descriptors_have_no_editor(self):
        self.assertIsNone(FormController._editor_description(description('Boolean')))
        self.assertIsNone(FormController._editor_description(object()))

    def test_result_is_detached_from_immutable_descriptor(self):
        kind = description('Date'); projected = FormController._editor_description(kind)
        projected['parts']='time'
        self.assertEqual(FormController._editor_description(kind)['parts'],'dateTime')

    def test_generic_invocation_still_rejects_empty_date(self):
        with self.assertRaises(Exception): _encode_scalar(BSLDate(0))
        self.assertEqual(_decode_form_scalar({'type':'Date','ticks':'0'}),BSLDate(0))

    def test_scalar_max_and_fractional_envelope_is_unchanged(self):
        for ticks in (MAX_TICKS,1):
            with self.subTest(ticks=ticks):
                with self.assertRaises(Exception): _decode_form_scalar({'type':'Date','ticks':str(ticks)})


class EditorProjectionFlowTests(unittest.TestCase):
    def setUp(self): self.controller, self.server = pair()

    def item(self, name): return next(i for i in self.controller._snapshot()['items'] if i['name']==name)

    def test_fields_project_their_exact_runtime_qualifiers(self):
        self.assertEqual(self.item('DayField')['editor'],{'kind':'date','parts':'date'})
        self.assertEqual(self.item('TimeField')['editor'],{'kind':'date','parts':'time'})
        self.assertEqual(self.item('AmountField')['editor']['scale'],2)
        self.assertEqual(self.item('CodeField')['editor']['length'],5)

    def test_table_columns_project_metadata_without_changing_value_packets(self):
        grid=self.item('Grid');columns={c['name']:c for c in grid['columns']}
        self.assertEqual(columns['Clock']['editor'],{'kind':'date','parts':'time'})
        self.assertEqual(columns['Code']['editor'],{'kind':'string','length':5,'fixed':True})
        self.assertEqual(set(grid['rows'][0]['values'][0]),{'type','ticks'})

    def test_date_change_uses_the_ordinary_onchange_once(self):
        value=date(Decimal(2024),Decimal(2),Decimal(29),Decimal(12),Decimal(30),Decimal(45))
        self.assertIsNone(change(self.controller,'WhenField',value)['error'])
        self.assertEqual(self.item('WhenField')['value'],encode_value(value))
        self.assertEqual(dict(self.controller.session.snapshot().attributes)['Changes'],Decimal(1))

    def test_empty_date_is_an_exact_typed_value(self):
        self.assertIsNone(change(self.controller,'WhenField',BSLDate(0))['error'])
        self.assertEqual(self.item('WhenField')['value'],{'type':'Date','ticks':'0'})

    def test_server_remains_authoritative_for_date_parts(self):
        value=date(Decimal(2024),Decimal(2),Decimal(29),Decimal(12),Decimal(30),Decimal(45))
        self.assertIsNone(change(self.controller,'DayField',value)['error'])
        self.assertIsNone(change(self.controller,'TimeField',value)['error'])
        day=86400*10000
        self.assertEqual(self.item('DayField')['value']['ticks'],str(value.ticks//day*day))
        self.assertEqual(self.item('TimeField')['value']['ticks'],str(value.ticks%day))

    def test_server_normalization_of_number_and_fixed_string_is_not_replaced(self):
        self.assertIsNone(change(self.controller,'AmountField',Decimal('1.235'))['error'])
        self.assertIsNone(change(self.controller,'CodeField','AB')['error'])
        self.assertEqual(self.item('AmountField')['value'],{'type':'Number','value':'1.24'})
        self.assertEqual(self.item('CodeField')['value'],{'type':'String','value':'AB   '})

    def test_date_table_cell_changes_exact_row_without_retargeting(self):
        value=date(Decimal(2025),Decimal(1),Decimal(2),Decimal(3),Decimal(4),Decimal(5))
        self.assertIsNone(change(self.controller,'Grid',value,row=1,column='When')['error'])
        self.assertEqual(self.item('Grid')['rows'][0]['values'][0],encode_value(value))
        self.assertEqual(dict(self.controller.session.snapshot().attributes)['Changes'],Decimal(1))

    def test_editor_metadata_cannot_be_supplied_by_browser_event(self):
        before=self.controller.session.snapshot()
        with self.assertRaises(ValueError):
            self.controller.exchange({'jsonrpc':'2.0','id':2,'method':'form.event','params':{
                'event':'change','revision':self.controller.session.revision,'control':'WhenField',
                'value':{'type':'Date','ticks':'0'},'editor':{'kind':'date','parts':'time'}}})
        self.assertEqual(before,self.controller.session.snapshot())

    def test_scalar_and_table_controls_have_distinct_stable_identities(self):
        items=self.controller._snapshot()['items']
        identities=[item['controlId'] for item in items]
        self.assertEqual(len(identities),len(set(identities)))
        self.assertTrue(all(type(value) is int and 1<=value<=1024 for value in identities))
        before=self.item('WhenField')['controlId']
        self.assertIsNone(change(self.controller,'WhenField',BSLDate(0))['error'])
        self.assertEqual(self.item('WhenField')['controlId'],before)

    def test_same_named_replacement_field_gets_a_new_identity(self):
        source=SERVER+'''&AtServer
Procedure Replace()
    Items.Delete(Items.WhenField);
    F = Items.Add("WhenField", Type("FormField")); F.DataPath = "When";
    F.SetAction("OnChange", "Changed");
EndProcedure
'''
        client=CLIENT.replace('Changes = Changes + 1;', 'ReplaceAtServer(); Changes = Changes + 1;')
        controller,_=pair(client_source=client,server_source=source,endpoints={1:'Replace'},
            bindings=(InvocationBinding('ReplaceAtServer',1,(),False),))
        before=next(i for i in controller._snapshot()['items'] if i['name']=='WhenField')
        self.assertIsNone(change(controller,'WhenField',BSLDate(0))['error'])
        after=next(i for i in controller._snapshot()['items'] if i['name']=='WhenField')
        self.assertNotEqual(before['controlId'],after['controlId'])
        self.assertEqual(before['editor'],after['editor'])
        self.assertEqual(before['value'],after['value'])


class TableProjectionWorkTests(unittest.TestCase):
    def test_snapshot_binds_column_keys_and_scalar_encoders_once_per_table(self):
        row_count = 128
        server_source = SERVER.replace(
            'R = Lines.Add(); R.When = Date(2024, 2, 29, 12, 30, 45);',
            'For I=1 To 128 Do R = Lines.Add(); '
            'R.When = Date(2024, 2, 29, 12, 30, 45); R.Amount=I; EndDo;')
        controller, _ = pair(server_source=server_source)
        request = {'jsonrpc': '2.0', 'id': 2, 'method': 'form.snapshot', 'params': {}}
        count = Counter()

        def profile(frame, event, arg):
            module = frame.f_globals.get('__name__')
            if module == 'yadinassi.forms.form_tables':
                if event == 'c_call' and getattr(arg, '__name__', '') == 'casefold':
                    count['column_keys'] += 1
                elif event == 'call' and frame.f_code.co_name == '_data':
                    count['row_data'] += 1
            elif (module == 'yadinassi.forms.form_references' and event == 'call'
                    and frame.f_code.co_name == 'is_reference'):
                count['descriptor_checks'] += 1

        previous = sys.getprofile()
        try:
            sys.setprofile(profile)
            reply = controller.exchange(request)
        finally:
            sys.setprofile(previous)
        result = reply['result']
        self.assertIsNone(result['error'])
        table = next(item for item in result['state']['items'] if item['name'] == 'Grid')
        self.assertEqual(len(table['rows']), row_count)
        when = encode_value(date(Decimal(2024), Decimal(2), Decimal(29),
                                 Decimal(12), Decimal(30), Decimal(45)))
        self.assertEqual([(r['id'], r['values'][0], Decimal(r['values'][4]['value']))
                          for r in table['rows']],
                         [(i, when, Decimal(i)) for i in range(1, row_count + 1)])
        self.assertEqual(encode_line(reply), encode_line(controller.exchange(request)))
        # No per-cell column-name normalization, row-property lookup, or
        # classification of the already registered scalar descriptor.
        for name, maximum in (('column_keys', len(table['columns'])),
                              ('row_data', row_count),
                              ('descriptor_checks', 3 * len(table['columns']))):
            with self.subTest(name=name):
                self.assertLessEqual(count[name], maximum)

    def test_mixed_reference_columns_keep_the_exact_scoped_packets(self):
        from test_form_references import scopes as catalog_scopes
        from test_form_enumerations import scopes as enum_scopes
        from yadinassi.forms.form_references import FormReferenceScope, FormEnumTarget

        catalog, _, empty_catalog, product = catalog_scopes()
        enums, _, manager, _ = enum_scopes()
        server_scope = FormReferenceScope(bindings={
            1: catalog.targets[1], 2: enums.targets[1]})
        client_scope = FormReferenceScope(targets={1: 'Products', 2: FormEnumTarget('Unit')})
        schema = FormTableSchema('Lines', (
            FormTableColumn('Product', server_scope.descriptor(1)),
            FormTableColumn('Unit', server_scope.descriptor(2)),
            FormTableColumn('Amount', description('Number'))))
        server = ReplicatedFormServer("""&AtServer
Procedure Create(Cancel, StandardProcessing)
    T = Items.Add("Grid", Type("FormTable")); T.DataPath = "Lines";
EndProcedure
""", {}, handlers=(), tables=(schema,),
            bindings={'OnCreateAtServer': 'Create'}, reference_scope=server_scope)
        data = ((1, (product, manager._values[0], Decimal('1.25'))),
                (2, (empty_catalog, manager._empty, Decimal('0'))))
        server.session.form._tables['lines']._replace_rows(data, 2)
        expected = [{'id': identity, 'values': [
            server_scope.encode(1, value[0]), server_scope.encode(2, value[1]),
            encode_value(value[2])]} for identity, value in data]
        client = FormController(ClientPackage('', (), ()), server.exchange, reference_scope=client_scope)
        hello = {'jsonrpc': '2.0', 'id': 1, 'method': 'form.hello',
                 'params': {'protocol': PROTOCOL}}
        opened = client.exchange(hello)['result']
        self.assertIsNone(opened['error'])
        grid = next(item for item in opened['state']['items'] if item['name'] == 'Grid')
        self.assertEqual(grid['rows'], expected)
        self.assertEqual([col['type'] for col in grid['columns']],
                         ['FormCatalogRef', 'FormEnumRef', 'Number'])
        snapshot = client.exchange({'jsonrpc': '2.0', 'id': 2, 'method': 'form.snapshot',
                                    'params': {}})['result']
        self.assertEqual(snapshot, opened)
