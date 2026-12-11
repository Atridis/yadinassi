"""Source-family typed session storage; no native default-value claims."""
from decimal import Decimal
import unittest
from uuid import uuid5, NAMESPACE_URL

from test_configuration_source_runtime import source
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.types.errors import BSLError
from yadinassi.runtime import Interpreter
from yadinassi.collections.maps import BSLMap, BSLFixedMap
from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap
from yadinassi.configuration.configuration_source_session import source_session_definitions


def declaration(name, body):
    return ('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" '
            'xmlns:v8="http://v8.1c.ru/8.1/data/core" '
            'xmlns:xs="http://www.w3.org/2001/XMLSchema"><SessionParameter uuid="'
            + str(uuid5(NAMESPACE_URL, name)) + '"><Properties><Name>' + name
            + '</Name><Synonym/><Comment/><Type>' + body
            + '</Type></Properties></SessionParameter></MetaDataObject>').encode()


def package(body, *, app='', kind='v8:FixedMap', extra=None):
    files = {
        'SessionParameters/State.xml': declaration('State', '<v8:Type>' + kind + '</v8:Type>'),
        'Ext/SessionModule.bsl': ('Procedure SessionParametersSetting(Names)\n' + body + '\nEndProcedure').encode(),
    }
    files.update(extra or {})
    return source(app.encode(), files)


class SourceSessionTests(unittest.TestCase):
    def run_source(self, configuration):
        output = []
        app = SourceApplication(configuration, output=output.append)
        self.addCleanup(app.close)
        app.start()
        return app, output

    def test_fixed_map_assignment_then_read(self):
        _, output = self.run_source(package('M=New Map; M.Insert("key",42);\n'
            'SessionParameters.State=New FixedMap(M); Message(SessionParameters.State.Get("key"));'))
        self.assertEqual(output, ['42'])

    def test_text_and_undefined_snapshot_stays_detached(self):
        app, output = self.run_source(package("""
            M = New Map; M.Insert("key", 42); M.Insert(Undefined, 7);
            SessionParameters.State = New ФиксированноеСоответствие(M);
            M.Insert("key", 99); M.Insert(Undefined, 100);
            Message(SessionParameters.State.Get("key"));
            Message(SessionParameters.State.Get(Undefined));
        """))
        self.assertEqual(output, ['42', '7'])
        self.assertIs(type(app.session_parameters._values['state']), BSLFixedMap)

    def test_non_text_source_and_standalone_keep_plain_lookup(self):
        _, output = self.run_source(package("""
            M = New Map; M.Insert(1, "number");
            Fixed = New FixedMap(M); Message(Fixed.Get(True) = Undefined);
            Message(Fixed.Get(1));
        """))
        self.assertEqual(output, ['Да', 'number'])
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('M=New Map; M.Insert("key",42); F=New FixedMap(M);')
        self.assertIs(type(vm.variables['f']), PlainFixedMap)

    def test_dot_and_index_share_value(self):
        _, output = self.run_source(package('M=New Map; M.Insert("key",42);\n'
            'SessionParameters["State"]=New FixedMap(M); Message(SessionParameters.State.Get("key"));'))
        self.assertEqual(output, ['42'])

    def test_mutable_map_rejected_preserves_fixed_value(self):
        _, output = self.run_source(package('M=New Map; M.Insert("key",42);\n'
            'SessionParameters.State=New FixedMap(M);\n'
            'Try SessionParameters.State=M; Except EndTry; Message(SessionParameters.State.Get("key"));'))
        self.assertEqual(output, ['42'])

    def test_unknown_type_only_fails_when_accessed(self):
        app, output = self.run_source(package('', kind='v8:FutureType'))
        self.assertEqual(output, [])
        with self.assertRaisesRegex(BSLError, 'unsupported session parameter type'):
            self.run_source(package('SessionParameters.State=Undefined;', kind='v8:FutureType'))

    def test_fixed_map_no_invented_empty_default(self):
        with self.assertRaisesRegex(BSLError, 'not set'):
            self.run_source(package('If Names=Undefined Then Message(SessionParameters.State.Count()); EndIf;'))

    def test_lazy_handler_can_assign_real_fixed_map(self):
        _, output = self.run_source(package('If Names=Undefined Then\n'
            'Message(SessionParameters.State.Count());\nElse\n'
            'M=New Map; M.Insert("key",42); SessionParameters.State=New FixedMap(M); EndIf;'))
        self.assertEqual(output, ['1'])

    def test_recursive_initialization_still_bounded(self):
        with self.assertRaisesRegex(BSLError, 'recursive session parameter'):
            self.run_source(package('Message(SessionParameters.State.Count());'))

    def test_client_has_no_session_access(self):
        with self.assertRaisesRegex(BSLError, 'server application context'):
            self.run_source(package('', app='Procedure OnStart()\nMessage(SessionParameters.State);\nEndProcedure'))

    def test_closed_source_cannot_lend_handle(self):
        app, _ = self.run_source(package('M=New Map; SessionParameters.State=New FixedMap(M);'))
        store = app.session_parameters
        app.close()
        vm = Interpreter(output=lambda _: None)
        self.addCleanup(vm.close)
        vm.variables['old'] = store
        with self.assertRaisesRegex(BSLError, 'closed application'):
            vm.execute('Old.State')

    def test_foreign_live_source_cannot_lend_handle(self):
        first, _ = self.run_source(package('M=New Map; SessionParameters.State=New FixedMap(M);'))
        second, _ = self.run_source(package(''))
        second._session_owner.variables['old'] = first.session_parameters
        with self.assertRaisesRegex(BSLError, 'another or closed'):
            second._session_owner.execute('Old.State')

    def test_foreign_session_handle_denies_both_field_operations(self):
        first, _ = self.run_source(package('SessionParameters.State=True;', kind='xs:boolean'))
        second, _ = self.run_source(package('SessionParameters.State=False;', kind='xs:boolean'))
        owner = second._session_owner
        owner.variables['old'] = first.session_parameters
        for expression in ('Old.State', 'Old.State=False;'):
            with self.subTest(expression=expression):
                with self.assertRaisesRegex(BSLError, 'another or closed'):
                    owner.execute(expression)
        self.assertEqual(first.session_parameters._values['state'], True)
        self.assertEqual(second.session_parameters._values['state'], False)

    def test_scalar_existing_contract_reused(self):
        _, output = self.run_source(package('SessionParameters.State=True; Message(SessionParameters.State);', kind='xs:boolean'))
        self.assertEqual(output, ['Да'])

    def test_unknown_namespace_is_not_fixed_map(self):
        config = package('', extra={'SessionParameters/State.xml': declaration('State','<v8:Type>xs:FixedMap</v8:Type>')})
        definitions, unsupported = source_session_definitions(config)
        self.assertEqual(definitions, ())
        self.assertIn('state', unsupported)

    def test_compound_type_preserves_all_declared_alternatives(self):
        config = package('', extra={'SessionParameters/State.xml': declaration('State','<v8:Type>v8:FixedMap</v8:Type><v8:Type>xs:boolean</v8:Type>')})
        definitions, unsupported = source_session_definitions(config)
        self.assertEqual(unsupported, {})
        self.assertEqual(definitions[0].kind, 'source_union')
        self.assertEqual(definitions[0].qualifiers, (('fixed_map', ()), ('boolean', ())))

    def test_metadata_type_no_fake_scalar_description(self):
        app, _ = self.run_source(package(''))
        metadata = app.session_parameters.metadata.get_member('State')
        with self.assertRaisesRegex(ValueError, 'unsupported metadata field type'):
            metadata.get_member('Type')

    def test_failed_start_closes_session_store(self):
        app = SourceApplication(package('SessionParameters.State=False;'))
        with self.assertRaisesRegex(BSLError, 'unsupported session parameter assignment'):
            app.start()
        self.assertTrue(app.session_parameters._closed)
        self.assertEqual(app.state, 'failed')

    def test_run_mode_is_undefined_for_headless_source_not_a_fake_client(self):
        _, output = self.run_source(package('Message(CurrentRunMode()=Undefined);',
            app='Procedure OnStart()\nMessage(ТекущийРежимЗапуска()=Undefined);\nEndProcedure'))
        self.assertEqual(output, ['Да', 'Да'])

    def test_closed_run_mode_binding_is_not_reusable(self):
        app, _ = self.run_source(package(''))
        app.close()
        with self.assertRaisesRegex(ValueError, 'not running'): app.current_run_mode()

    def cached_source(self, mode='DuringSession', body=None):
        xml = ('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"><CommonModule uuid="00000000-0000-0000-0000-000000000003"><Properties><Name>Helpers</Name><Server>true</Server><ReturnValuesReuse>'+mode+'</ReturnValuesReuse></Properties></CommonModule></MetaDataObject>').encode()
        return package(body or 'Message(Helpers.Value().Get("key")); Message(Helpers.Value().Get("key"));', extra={
            'CommonModules/Helpers.xml': xml,
            'CommonModules/Helpers/Ext/Module.bsl': b'Function Value() Export\nMessage("compute"); M=New Map; M.Insert("key",42); Return New FixedMap(M);\nEndFunction'})

    def test_same_side_cached_fixed_map_is_reused(self):
        _, output = self.run_source(self.cached_source(body="""
            First = Helpers.Value(); Second = Helpers.Value();
            Message(First.Get("key")); Message(Second.Get("key"));
            Message(First = Second);
        """))
        self.assertEqual(output, ['compute', '42', '42', 'Да'])

    def test_session_reuse_survives_next_request(self):
        app, output = self.run_source(self.cached_source())
        owner = app._session_owner
        owner._context_stack.append('server')
        try: owner.execute('Message(Helpers.Value().Get("key"));')
        finally: owner._context_stack.pop()
        self.assertEqual(output, ['compute', '42', '42', '42'])

    def test_request_reuse_expires_at_next_request(self):
        app, output = self.run_source(self.cached_source('DuringRequest'))
        owner = app._session_owner
        owner._context_stack.append('server')
        try: owner.execute('Message(Helpers.Value().Get("key"));')
        finally: owner._context_stack.pop()
        self.assertEqual(output, ['compute', '42', '42', 'compute', '42'])

    def test_refresh_invalidates_source_cache(self):
        _, output = self.run_source(self.cached_source(body='Message(Helpers.Value().Get("key")); RefreshReusableValues(); Message(Helpers.Value().Get("key"));'))
        self.assertEqual(output, ['compute', '42', 'compute', '42'])

    def test_caches_do_not_leak_between_source_applications(self):
        _, first = self.run_source(self.cached_source())
        _, second = self.run_source(self.cached_source())
        self.assertEqual(first, second)
        self.assertEqual(second.count('compute'), 1)


class SourceFixedStructureSessionTests(unittest.TestCase):
    def run_source(self, configuration):
        output=[]
        app=SourceApplication(configuration,output=output.append)
        self.addCleanup(app.close)
        app.start()
        return output

    def test_actual_assigned_structure(self):
        output=self.run_source(package('SessionParameters.State=New FixedStructure("Main_,Corrections", "a", "b"); Message(SessionParameters.State.Main_);',kind='v8:FixedStructure'))
        self.assertEqual(output,['a'])

    def test_mutable_structure_rejected(self):
        with self.assertRaises(BSLError):
            self.run_source(package('SessionParameters.State=New Structure("Key",1);',kind='v8:FixedStructure'))

    def test_no_invented_default(self):
        with self.assertRaisesRegex(BSLError,'not set'):
            self.run_source(package('If Names=Undefined Then Message(SessionParameters.State); EndIf;',kind='v8:FixedStructure'))

    def test_lazy_handler_assigns_structure(self):
        output=self.run_source(package('If Names=Undefined Then Message(SessionParameters.State.Key); Else SessionParameters.State=New FixedStructure("Key",42); EndIf;',kind='v8:FixedStructure'))
        self.assertEqual(output,['42'])

    def test_fixed_map_not_coerced(self):
        with self.assertRaises(BSLError):
            self.run_source(package('SessionParameters.State=New FixedMap(New Map);',kind='v8:FixedStructure'))

    def test_client_access_not_granted(self):
        with self.assertRaisesRegex(BSLError,'server application context'):
            self.run_source(package('',kind='v8:FixedStructure',app='Procedure OnStart() Message(SessionParameters.State); EndProcedure'))


class SourceUnboundedStringSessionTests(unittest.TestCase):
    def configuration(self, code):
        body='<v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>0</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers>'
        return source(extra={'SessionParameters/State.xml':declaration('State',body),
           'Ext/SessionModule.bsl':('Procedure SessionParametersSetting(Names)\n'+code+'\nEndProcedure').encode()})

    def app(self, code):
        app=SourceApplication(self.configuration(code),output=lambda _:None)
        self.addCleanup(app.close)
        return app

    def test_unbounded_source_string_assigned(self):
        self.assertTrue(self.app('SessionParameters.State="actual"; Message(SessionParameters.State);').start())

    def test_no_default(self):
        with self.assertRaisesRegex(BSLError,'not set'):
            self.app('If Names=Undefined Then Message(SessionParameters.State); EndIf;').start()

    def test_nonstring_rejected(self):
        with self.assertRaises(BSLError):self.app('SessionParameters.State=42;').start()

    def test_old_profile_stays_closed(self):
        from yadinassi.configuration.configuration_session_parameters import read_session_parameters
        files={f.path:f.content for f in self.configuration('').files}
        with self.assertRaises(ValueError):read_session_parameters(files,['State'],set(),[])

    def test_large_unlimited_string_is_not_truncated(self):
        program = 'SessionParameters.State="' + ('😀' * 524289) + '";'
        self.assertTrue(self.app(program + 'If StrLen(SessionParameters.State) <> 1048578 Then Raise "truncated"; EndIf;').start())

    def test_deep_and_wide_immutable_values_remain_valid(self):
        from yadinassi.application.source_session_values import validate_session_value
        from yadinassi.types.values import BSLFixedArray
        value = BSLFixedArray(['x'] * 10001, _direct=True)
        for _ in range(40):
            value = BSLFixedArray([value], _direct=True)
        validate_session_value(value)
        with self.assertRaises(TypeError):
            validate_session_value([])
