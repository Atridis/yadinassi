import unittest
from test_configuration_source_runtime import source
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError


def package(body='', extra=None):
    root = source().files[0].content.replace(b'</Configuration>', b'<ChildObjects><Enum>Status</Enum></ChildObjects></Configuration>')
    enum = b'''<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"><Enum uuid="00000000-0000-0000-0000-000000000002"><Properties><Name>Status</Name></Properties><ChildObjects><EnumValue uuid="00000000-0000-0000-0000-000000000003"><Properties><Name>Active</Name></Properties></EnumValue><EnumValue uuid="00000000-0000-0000-0000-000000000004"><Properties><Name>Inactive</Name></Properties></EnumValue></ChildObjects></Enum></MetaDataObject>'''
    files = {'Configuration.xml': root, 'Enums/Status.xml': enum}
    files.update(extra or {})
    return source(('Procedure OnStart() '+body+' EndProcedure').encode(), files)


class SourceEnumerationRuntimeTests(unittest.TestCase):
    def run_source(self, body):
        output = []
        app = SourceApplication(package(body), output=output.append)
        self.addCleanup(app.close)
        app.start()
        return app, output

    def test_values_order_identity_and_methods(self):
        _, output = self.run_source('Message(Enums.Status.Count()); Message(Enums.Status.Get(0)=Enums.Status.Active); Message(Enums.Status.IndexOf(Enums.Status.Inactive));')
        self.assertEqual(output, ['2', 'Да', '1'])

    def test_type_and_description_use_same_snapshot(self):
        _, output = self.run_source('Message(TypeOf(Enums.Status.Active)=Type("EnumRef.Status")); D=New TypeDescription("EnumRef.Status"); Message(D.ContainsType(TypeOf(Enums.Status.Active)));')
        self.assertEqual(output, ['Да', 'Да'])

    def test_type_description_calls_class_for_enum_and_scalar_with_omission(self):
        from collections import Counter
        from sys import getprofile, setprofile
        from yadinassi.configuration.configuration_source_runtime import _SourceInterpreter
        from yadinassi.execution.direct.source import python_direct_source_query as bridge
        from yadinassi.types.type_descriptions import BSLTypeDescription

        calls = Counter()
        tracked = {
            BSLTypeDescription.__init__.__code__: 'class',
            _SourceInterpreter._new_type_description.__code__: 'factory',
            bridge.resolve_constructor.__code__: 'resolver',
        }

        def record(frame, event, arg):
            if event == 'call' and frame.f_code in tracked:
                calls[tracked[frame.f_code]] += 1

        previous = getprofile()
        setprofile(record)
        try:
            _, out = self.run_source(
                'D=New TypeDescription("EnumRef.Status"); '
                'S=Новый ОписаниеТипов("String", , Новый КвалификаторыСтроки(7)); '
                'Message(D.ContainsType(TypeOf(Enums.Status.Active))); '
                'Message(S.StringQualifiers.Length);')
        finally:
            setprofile(previous)

        self.assertEqual(out, ['Да', '7'])
        self.assertEqual(calls, {'class': 2})

    def test_direct_type_description_denies_constructor_replacement_around_argument(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation, SOURCE_FRAME

        for trigger, expected in (('before', ['before']), ('arg', ['before', 'arg'])):
            with self.subTest(trigger=trigger):
                observed = []

                def sink(value):
                    observed.append(value)
                    if value == trigger:
                        SOURCE_FRAME.get().vm.types['typedescription'].function = lambda *args: None

                body = (
                    b'Function Arg() Message("arg"); Return "String"; EndFunction\n'
                    b'Procedure OnStart() Message("before"); D=New TypeDescription(Arg()); '
                    b'Message("after"); EndProcedure')
                app = SourceApplication(source(body), output=sink)
                self.addCleanup(app.close)
                with self.assertRaises(BoundaryViolation):
                    app.start()
                self.assertEqual(observed, expected)

    def test_bilingual_namespace_and_index(self):
        _, output = self.run_source('Message(Перечисления["Status"]["Active"]=Enums.Status.Active);')
        self.assertEqual(output, ['Да'])

    def test_no_values_created_for_unknown_name(self):
        app = SourceApplication(package('Message(Enums.Status.Unknown);'))
        self.addCleanup(app.close)
        with self.assertRaises(BSLError): app.start()

    def test_applications_do_not_share_reference_identity(self):
        first, _ = self.run_source('')
        second, _ = self.run_source('')
        a = first.enumerations.get_member('Status').get_member('Active')
        b = second.enumerations.get_member('Status').get_member('Active')
        self.assertNotEqual(a, b)

    def test_enum_data_does_not_need_a_database(self):
        app, _ = self.run_source('Message(Enums.Status.EmptyRef().IsEmpty());')
        self.assertIsNone(app.constant_store)
