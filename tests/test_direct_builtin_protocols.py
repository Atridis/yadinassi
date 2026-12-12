"""Check the emitted Python protocol as well as the BSL result."""
from contextlib import closing
import unittest

from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_emitter import compile_module, compile_owned
from yadinassi.syntax.parser import parse


class NativeBuiltinProtocolsTests(unittest.TestCase):
    def test_empty_zip_classes_get_the_context_without_opening_a_file(self):
        from unittest.mock import patch
        from yadinassi.streams import zip_archives

        with closing(Interpreter()) as vm:
            plan = vm.prepare('W=New ZipFileWriter; R=Новый ЧтениеZipФайла; D=W.GetBinaryData(); '
                              'Closed=False; Try R.Close(); Except Closed=True; EndTry;')
            source = plan._plan.generated_source
            self.assertIn("w = _New_BSLZipFileWriter(_direct_zip_context=_ZIPContext(_C, 'zipfilewriter', _New_BSLZipFileWriter))", source)
            self.assertIn("r = _New_BSLZipFileReader(_direct_zip_context=_ZIPContext(_C, 'чтениеzipфайла', _New_BSLZipFileReader))", source)
            self.assertNotIn('bind_registered_constructor', source)
            with patch.object(zip_archives, '_read_file') as read, patch.object(zip_archives, '_write_file') as write:
                vm.execute_prepared(plan)
                read.assert_not_called()
                write.assert_not_called()
            self.assertIs(type(vm.variables['w']), zip_archives.BSLZipFileWriter)
            self.assertIs(type(vm.variables['r']), zip_archives.BSLZipFileReader)
            self.assertIs(vm.variables['closed'], True)

    def test_fixed_map_class_keeps_snapshot_and_boolean_numeric_keys(self):
        from yadinassi.collections.maps import BSLFixedMap, BSLMap
        from yadinassi.execution.direct.python_direct_plain_map import PlainFixedMap

        with closing(Interpreter()) as vm:
            incoming = BSLMap()
            incoming.insert(True, -1)
            incoming.insert(1, -2)
            vm.variables['incoming'] = incoming
            plan = vm.prepare('''
                M=New Map; M.Insert(True,11); M.Insert(1,12);
                M.Insert(False,13); M.Insert(0,14); F=New FixedMap(M);
                M.Insert(True,91); M.Insert(0,94);
                K1=F[True]; K2=F[1]; K3=F[False]; K4=F[0];
                C=New FixedMap(Incoming);
            ''')
            source = plan._plan.generated_source
            self.assertIn('f = _New_PlainFixedMap(m)', source)
            self.assertIn('c = _freeze_map(incoming)', source)
            vm.execute_prepared(plan)
            self.assertIs(type(vm.variables['f']), PlainFixedMap)
            self.assertIs(type(vm.variables['c']), BSLFixedMap)
            self.assertEqual(tuple(vm.variables[k] for k in ('k1','k2','k3','k4')), (11,12,13,14))
            incoming.insert(True, 9)
            self.assertEqual((vm.variables['c'].get(True), vm.variables['c'].get(1)), (-1,-2))

    def test_fixed_array_calls_the_class_in_plain_embedding_and_source(self):
        import sys
        from test_configuration_source_runtime import source
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        from yadinassi.types.values import BSLFixedArray

        managed = SourceApplication(source(), output=lambda _:None)
        self.addCleanup(managed.close)
        managed.start()
        for mode, vm in (('plain', Interpreter()),
                         ('embedding', Interpreter(allow_extensions=True)),
                         ('source', managed.interpreter)):
            with self.subTest(mode=mode):
                if mode != 'source':
                    self.addCleanup(vm.close)
                if mode == 'embedding':
                    vm.register_function('Observe', lambda:None)
                code = ('A=New Array; A.Add(7); B=New Array; B.Add(A); '
                        'F=New FixedArray(B); First=F[0]; A[0]=9; R=F.Get(0)[0]; '
                        'S=New FixedStructure("Value",4); N=S.Value;')
                if mode == 'source':
                    plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                                         source_dispatch=True, source_scopes=True, meter_loops=True)
                    run = lambda:vm.execute(code)
                else:
                    prepared = vm.prepare(code)
                    plan = prepared._plan
                    run = lambda:vm.execute_prepared(prepared)
                direct = plan.generated_source
                self.assertIn('f = _New_BSLFixedArray(', direct)
                self.assertIn('s = _New_BSLFixedStructure(', direct)
                self.assertIn('first = f[0]', direct)
                self.assertIn('f._bsl_value_get(0)', direct)
                self.assertIn("n = s['Value']", direct)
                self.assertNotIn('resolve_service', direct)
                self.assertNotIn('_freeze_array', direct)
                calls = []
                target = BSLFixedArray.__init__.__code__

                def profile(frame, event, arg):
                    if event == 'call' and frame.f_code is target:
                        calls.append(type(frame.f_locals['self']))

                old = sys.getprofile()
                try:
                    sys.setprofile(profile)
                    run()
                finally:
                    sys.setprofile(old)
                self.assertEqual(calls, [BSLFixedArray])
                self.assertIs(type(vm.variables['f']), BSLFixedArray)
                self.assertEqual((vm.variables['r'], vm.variables['n']), (7, 4))

    def test_embedding_file_calls_class_without_touching_filesystem(self):
        from unittest.mock import patch
        from yadinassi.streams.file_io import BSLFile

        with closing(Interpreter(allow_extensions=True)) as vm:
            effects = []
            vm.register_function('PathName', lambda:effects.append('name') or 'test.txt')
            plan = vm.prepare('F=New File(PathName()); R=F.Name;')
            text = plan._plan.generated_source
            self.assertIn('f = _New_BSLFile(', text)
            self.assertIn("r = f['Name']", text)
            self.assertNotIn("resolve_service('new:file'", text)
            with patch('yadinassi.streams.file_io.require_external_access') as external:
                vm.execute_prepared(plan)
                external.assert_not_called()
            self.assertIs(type(vm.variables['f']), BSLFile)
            self.assertEqual(vm.variables['r'], 'test.txt')
            self.assertEqual(effects, ['name'])

    def test_detached_classes_do_not_require_a_fetch_on_every_new(self):
        code = 'W = New JSONWriter; N = New NumberQualifiers(8,2);'
        with closing(Interpreter()) as vm, closing(Interpreter(allow_extensions=True)) as extended:
            for plan in (vm.prepare(code)._plan, extended.prepare(code)._plan,
                         compile_module(vm, parse(code), (), code, 'fragment.bsl', fragment=True)):
                generated = plan.generated_source
                self.assertIn('= _New_BSLJSONWriter()', generated)
                self.assertIn('= _New_BSLNumberQualifiers(8, 2)', generated)
                self.assertNotIn('resolve_service', generated)
        code = 'Function Demo() Export T = New ValueTable; Return T; EndFunction'
        plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                             source_dispatch=True, source_scopes=True, exports=True)
        self.assertIn('t = _New_BSLValueTable()', plan.generated_source)

    def test_source_codecs_call_classes_but_still_admit_the_resource(self):
        code = ('Function Demo() Export W=New JSONWriter; R=New XMLReader; '
                'Q=New Query("SELECT 1"); Return W; EndFunction')
        plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                             source_dispatch=True, source_scopes=True, exports=True)
        source = plan.generated_source
        self.assertIn('_New_BSLJSONWriter(_source_context=_BeforeSourceJSON(_C))', source)
        self.assertIn('_New_BSLXMLReader(_source_context=_BeforeSourceXML(_C))', source)
        self.assertIn("_New_SourceConstantQuery(_C.vm, _C.app, 'SELECT 1')", source)
        self.assertNotIn('resolve_service', source)

    def test_managed_entries_choose_their_own_class_and_lifetime(self):
        query = 'Function Demo() Export Q=New Query("SELECT 1"); Return Q; EndFunction'
        cases = (
            ('before_write', '_New_ReferenceQuery(', 'boundary=_C'),
            ('posting', '_New_BSLQuery(', '_posting=_C'),
        )
        for owner, constructor, context in cases:
            with self.subTest(owner=owner):
                plan = compile_owned(parse(query), source_text=query, source_name='source.bsl',
                                     constructor_owner=owner, exports=True)
                self.assertIn(constructor, plan.generated_source)
                self.assertIn(context, plan.generated_source)
                self.assertNotIn('resolve_service', plan.generated_source)
        source = ('Function Demo() Export L=New ValueList; D=New TypeDescription("String"); '
                  'A=New FormAttribute("Name", D); Return A; EndFunction')
        plan = compile_owned(parse(source), source_text=source, source_name='form.bsl',
                             constructor_owner='form', exports=True)
        for constructor in ('_New_BSLValueList', '_New_BSLTypeDescription', '_New_BSLFormAttribute'):
            self.assertIn(constructor + '(', plan.generated_source)
        self.assertNotIn('resolve_service', plan.generated_source)

    def test_array_map_and_structure_use_their_bracket_protocol(self):
        code = '''
            A=New Array; A.Add(7); A.Add(9); A[0]=5; First=A[0];
            Fraction=A[0.5]; Failed=False;
            Try R=A[-1]; Except Failed=True; EndTry;
            M=New Map; M.Insert(1,8); Found=M[1]; Missing=M["absent"];
            S=New Structure("Value",6); S.Insert("Other",0); Out=S.Value;
        '''
        with closing(Interpreter()) as vm:
            plan = vm.prepare(code)
            generated = plan._plan.generated_source
            for direct in ('a[0] = 5', 'first = a[0]', 'fraction = a[', "found = m[1]", "out = s['Value']"):
                self.assertIn(direct, generated)
            vm.execute_prepared(plan)
            self.assertEqual(tuple(vm.variables[k] for k in
                            ('first', 'fraction', 'failed', 'found', 'missing', 'out')),
                            (5, 5, True, 8, None, 6))

    def test_managed_detached_objects_use_the_same_python_protocol(self):
        from test_configuration_source_runtime import source
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        code = """Function Probe(Val External) Export
            A=New Array(2); A[0]=4; N=A[0];
            M=New Map; M["Key"]=8; K=M["Key"];
            S=New Structure("Value",1); S.Value=3; V=S.Value;
            If External <> Undefined Then Return External["K"]; EndIf;
            Return N+K+V;
        EndFunction"""
        for profile in (
                dict(source_dispatch=True, source_scopes=True, meter_loops=True),
                dict(configuration_dispatch=True)):
            plan = compile_owned(parse(code), source_text=code, source_name='source.bsl',
                                 exports=True, **profile)
            python = plan.generated_source
            for expression in ("a[0] = 4", "n = a[0]", "m['Key'] = 8", "k = m['Key']", "v = s['Value']"):
                self.assertIn(expression, python)
            self.assertIn("_OwnedIndex(_C, external)('K')", python)
        app = SourceApplication(source())
        self.addCleanup(app.close)
        app.start()
        result = app.interpreter.execute(code + '\nProbe(Undefined);')
        self.assertEqual(result, 15)

    def test_table_rows_and_list_items_use_the_returned_object(self):
        with closing(Interpreter()) as vm:
            plan = vm.prepare('T=New ValueTable; T.Columns.Add("Name"); Row=T.Add(); '
                              'Row.Name="new"; Result=Row.Name; '
                              'L=New ValueList; I=L.Add(7); N=I.Value;')
            generated = plan._plan.generated_source
            self.assertIn("result = row['Name']", generated)
            self.assertIn("n = i['Value']", generated)
            vm.execute_prepared(plan)
            self.assertEqual((vm.variables['result'], vm.variables['n']), ('new', 7))

    def test_fixed_array_uses_the_class_and_snapshots_nested_arrays(self):
        with closing(Interpreter()) as vm:
            plan = vm.prepare('Inner=New Array; Inner.Add(1); A=New Array; A.Add(Inner); '
                              'F=New FixedArray(A); Inner[0]=9; R=F[0][0];')
            self.assertIn('f = _New_BSLFixedArray(a, _direct=True)', plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual(vm.variables['r'], 1)

    def test_user_message_calls_class_with_host_sink_argument(self):
        published = []
        with closing(Interpreter(user_message_sink=published.append)) as vm:
            plan = vm.prepare('M=New UserMessage; M.Text="host"; M.Message();')
            self.assertIn('m = _New_BSLUserMessage(_CheckedMessageContext(_C))',
                          plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual([notice.text for notice in published], ['host'])

    def test_memory_stream_calls_class_with_zip_owner_as_argument(self):
        from yadinassi.streams.binary_streams import BSLMemoryStream
        from yadinassi.execution.direct import python_direct_zip_reader as zip_reader

        with closing(Interpreter()) as vm:
            plan = vm.prepare('S=New MemoryStream; Buffer=New BinaryDataBuffer(2); T=New MemoryStream(Buffer);')
            generated = plan._plan.generated_source
            self.assertIn('s = _New_BSLMemoryStream(_zip_owner=_MemoryStreamOwner(_C))', generated)
            self.assertIn('t = _New_BSLMemoryStream(buffer)', generated)
            self.assertNotIn('bind_registered_constructor', generated)
            vm.execute_prepared(plan)
            self.assertIs(type(vm.variables['s']), BSLMemoryStream)
            self.assertIs(type(vm.variables['t']), BSLMemoryStream)
            self.assertIs(zip_reader._entry(zip_reader._STREAMS, vm.variables['s'])[1](), vm)
            self.assertIsNone(zip_reader._entry(zip_reader._STREAMS, vm.variables['t']))

    def test_static_fixed_collection_reads_use_each_object_protocol(self):
        with closing(Interpreter()) as vm:
            plan = vm.prepare('A=New Array; A.Add(4); F=New FixedArray(A); X=F[0]; '
                              'M=New Map; M.Insert("key", 5); G=New FixedMap(M); Y=G["key"]; '
                              'S=New FixedStructure("Value",6); Z=S.Value; W=S["Value"];')
            for expression in ("x = f[0]", "y = g['key']", "z = s['Value']", "w = s['Value']"):
                self.assertIn(expression, plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual(tuple(vm.variables[k] for k in ('x', 'y', 'z', 'w')), (4, 5, 6, 6))


class OptionalBuiltinConstructorProtocolTests(unittest.TestCase):
    def test_optional_slots_go_directly_to_passive_python_classes(self):
        from yadinassi.formats.xml.xml_io import BSLXMLReaderSettings
        from yadinassi.formats.xml.xml_writer import BSLXMLWriterSettings
        from yadinassi.types.type_descriptions import BSLTypeDescription

        pairs = (
            ('R=New XMLReaderSettings(,"sr");', 'r', BSLXMLReaderSettings, (None, 'sr')),
            ('W=New ПараметрыЗаписиXML(,"1.0",True);', 'w', BSLXMLWriterSettings, (None, '1.0', True)),
            ('T=New TypeDescription("String",,New StringQualifiers(4));',
             't', BSLTypeDescription, None),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                for code, name, cls, args in pairs:
                    with self.subTest(code=code, extensions=extensions):
                        plan = vm.prepare(code)
                        source = plan._plan.generated_source
                        self.assertIn(f'{name} = _New_{cls.__name__}(', source)
                        self.assertNotIn('_Omissions(', source)
                        vm.execute_prepared(plan)
                        value = vm.variables[name]
                        self.assertIs(type(value), cls)
                        if args is None:
                            self.assertEqual(value.string_qualifiers.length, 4)
                        else:
                            expected = cls(*args)
                            self.assertEqual(vars(value), vars(expected))

    def test_source_detached_constructors_share_direct_python_rule(self):
        from test_configuration_source_runtime import source
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        from yadinassi.streams.binary_streams import BSLBinaryDataBuffer, BSLMemoryStream
        from yadinassi.streams.file_io import BSLTextReader, BSLTextWriter
        from yadinassi.collections.value_lists import BSLValueList
        from yadinassi.formats.json.json_processing import BSLJSONWriterSettings

        rows = (
            ('L=New ValueList;', 'l', BSLValueList),
            ('B=New BinaryDataBuffer(2);', 'b', BSLBinaryDataBuffer),
            ('M=New MemoryStream;', 'm', BSLMemoryStream),
            ('R=New TextReader;', 'r', BSLTextReader),
            ('W=New TextWriter;', 'w', BSLTextWriter),
            ('S=New JSONWriterSettings;', 's', BSLJSONWriterSettings),
        )
        text=''.join(row[0] for row in rows)
        plan = compile_owned(parse(text), source_text=text, source_name='source.bsl',
                             source_dispatch=True, source_scopes=True, meter_loops=True)
        app = SourceApplication(source(), output=lambda _:None)
        self.addCleanup(app.close)
        app.start()
        app.interpreter.execute(text)
        for _, name, cls in rows:
            with self.subTest(cls=cls):
                self.assertIs(type(app.interpreter.variables[name]), cls)
                self.assertIn(f'{name} = _New_{cls.__name__}(', plan.generated_source)
        self.assertNotIn('resolve_service', plan.generated_source)

    def test_source_unopened_text_writer_does_not_grant_file_io_in_safe_mode(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_configuration_source_runtime import source
        from yadinassi.configuration.configuration_source_runtime import SourceApplication

        outputs=[]
        app=SourceApplication(source(), output=outputs.append)
        self.addCleanup(app.close)
        app.start()
        with TemporaryDirectory() as directory:
            original=Path(directory)/'existing.txt'
            original.write_bytes(b'unchanged')
            filename=str(original).replace('"','""')
            app.interpreter.execute(f'''Procedure Main()
SetSafeMode(True);
W=New TextWriter;
Try W.Open("{filename}"); Except Message("denied"); EndTry;
EndProcedure
Main();''')
            self.assertEqual(outputs,['denied'])
            self.assertEqual(original.read_bytes(),b'unchanged')
            app.interpreter.execute(f'W=New TextWriter; W.Open("{filename}"); '
                                    'W.Write("allowed"); W.Close();')
            self.assertEqual(original.read_bytes().decode('utf-8-sig'),'allowed')


class BoundBuiltinClassProtocolTests(unittest.TestCase):
    def test_context_bound_constructors_use_class_in_both_embedding_profiles(self):
        from contextlib import nullcontext
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from sqlite_catalog_fixture import configuration_files
        from yadinassi.application.user_messages import BSLUserMessage
        from yadinassi.configuration.configuration_xml import import_configuration
        from yadinassi.db.database_context import SQLiteDBContext
        from yadinassi.db.query.queries import BSLQuery
        from yadinassi.db.query.query_packages import BSLTempTablesManager

        bsl = 'Q=New Query("SELECT 1"); T=New TempTablesManager; M=Новый СообщениеПользователю;'
        for sqlite in (False,True):
            with TemporaryDirectory() as directory:
                resource = (SQLiteDBContext.create(Path(directory)/'scratch.sqlite',
                            import_configuration(configuration_files())) if sqlite else nullcontext())
                with resource as db:
                    for extensions in (False, True):
                        with self.subTest(sqlite=sqlite, extensions=extensions), closing(
                                Interpreter(database_context=db, allow_extensions=extensions)) as vm:
                            plan=vm.prepare(bsl)
                            for name, cls in [('q',BSLQuery),('t',BSLTempTablesManager),('m',BSLUserMessage)]:
                                self.assertIn(f'{name} = _New_{cls.__name__}(', plan._plan.generated_source)
                            self.assertNotIn('resolve_service',plan._plan.generated_source)
                            self.assertNotIn('bind_registered_constructor',plan._plan.generated_source)
                            vm.execute_prepared(plan)
                            self.assertIs(type(vm.variables['q']),BSLQuery)
                            self.assertIs(vm.variables['q']._catalogs,vm._catalogs)
                            self.assertIs(type(vm.variables['t']),BSLTempTablesManager)
                            self.assertIs(vm.variables['t']._owner,vm._catalogs._metadata)
                            self.assertIs(type(vm.variables['m']),BSLUserMessage)


class EmbeddedNativeCollectionsProtocolTests(unittest.TestCase):
    def test_known_collection_fields_and_indexes_use_object_protocol_in_embedding(self):
        bsl = '''
            S=New Structure("Value",1); S.Value=2; SResult=S.Value;
            A=New Array; A.Add(4); A[0]=5; AResult=A[0];
            M=New Map; M["Key"]=6; MResult=M["Key"];
            F=New FixedStructure("Value",7); FResult=F.Value;
        '''
        with closing(Interpreter(allow_extensions=True)) as vm:
            plan = vm.prepare(bsl)
            vm.execute_prepared(plan)
            self.assertEqual([vm.variables[n] for n in ('sresult','aresult','mresult','fresult')], [2,5,6,7])
            generated = plan._plan.generated_source
            for direct in ("sresult = s['Value']", 'aresult = a[0]', "mresult = m['Key']", "fresult = f['Value']"):
                with self.subTest(direct=direct):
                    self.assertIn(direct, generated)
            self.assertNotIn('_PropertyReceiver', generated)
            self.assertNotIn('_ReadBracket', generated)
            self.assertNotIn('_WriteBracket', generated)

    def test_python_callback_rebinds_the_slot_before_the_next_bracket(self):
        with closing(Interpreter(allow_extensions=True)) as vm:
            def change():
                vm.variables['m'] = {}
            vm.register_function('Change', change)
            bsl = 'M=New Map; M["Key"]=6; Before=M["Key"]; Change(); After=M["Key"];'
            plan = vm.prepare(bsl)
            self.assertIn("before = m['Key']", plan._plan.generated_source)
            self.assertIn("_ReadBracket(_C, m, 'Key')", plan._plan.generated_source)
            vm.execute_prepared(plan)
            self.assertEqual(vm.variables['before'], 6)
            self.assertIsNone(vm.variables['after'])


class QueryPassiveTextProtocolTests(unittest.TestCase):
    def test_statically_constructed_query_text_uses_object_in_all_standalone_profiles(self):
        from contextlib import nullcontext
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from sqlite_catalog_fixture import configuration_files
        from yadinassi.configuration.configuration_xml import import_configuration
        from yadinassi.db.database_context import SQLiteDBContext

        bsl = 'Q=New Query("SELECT 1"); Initial=Q.Text; Q.Текст="SELECT 2"; Updated=Q.Text;'
        for sqlite in (False, True):
            with TemporaryDirectory() as directory:
                resource = (SQLiteDBContext.create(Path(directory)/'fixture.sqlite',
                            import_configuration(configuration_files())) if sqlite else nullcontext())
                with resource as db:
                    for extensions in (False, True):
                        with self.subTest(sqlite=sqlite, extensions=extensions), closing(
                                Interpreter(database_context=db, allow_extensions=extensions)) as vm:
                            plan = vm.prepare(bsl)
                            vm.execute_prepared(plan)
                            self.assertEqual(vm.variables['initial'], "SELECT 1")
                            self.assertEqual(vm.variables['updated'], "SELECT 2")
                            src = plan._plan.generated_source
                            self.assertIn("initial = q['Text']", src)
                            self.assertIn("updated = q['Text']", src)
                            self.assertNotIn('_PropertyReceiver', src)

    def test_query_text_callback_closing_embedding_does_not_mutate_owned_query(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from sqlite_catalog_fixture import configuration_files
        from yadinassi.configuration.configuration_xml import import_configuration
        from yadinassi.db.database_context import SQLiteDBContext
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        with TemporaryDirectory() as directory, SQLiteDBContext.create(
                Path(directory)/'fixture.sqlite', import_configuration(configuration_files())) as db:
            with closing(Interpreter(database_context=db,allow_extensions=True)) as vm:
                saved=[]
                def close_and_replace():
                    saved.append(vm.variables['q'])
                    vm.close()
                    return "SELECT 2"
                vm.register_function("Change", close_and_replace)
                with self.assertRaises(BoundaryViolation):
                    vm.execute('Q=New Query("SELECT 1"); Q.Text=Change();')
                self.assertEqual(len(saved),1)
                self.assertEqual(saved[0]._text,"SELECT 1")

    def test_query_text_python_operator_cannot_publish_after_close(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from sqlite_catalog_fixture import configuration_files
        from yadinassi.configuration.configuration_xml import import_configuration
        from yadinassi.db.database_context import SQLiteDBContext
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        with TemporaryDirectory() as directory, SQLiteDBContext.create(
                Path(directory)/'fixture.sqlite', import_configuration(configuration_files())) as db:
            with closing(Interpreter(database_context=db,allow_extensions=True)) as vm:
                saved=[]
                class Opaque:
                    def __add__(self, other):
                        saved.append(vm.variables['q'])
                        vm.close()
                        return "SELECT 2"
                vm.variables['hook']=Opaque()
                with self.assertRaises(BoundaryViolation):
                    vm.execute('Q=New Query("SELECT 1"); Q.Text=Hook+1;')
                self.assertEqual(len(saved),1)
                self.assertEqual(saved[0]._text,"SELECT 1")


class EmbeddedCollectionMethodsProtocolTests(unittest.TestCase):
    def test_detached_collection_methods_never_enter_the_row_boundary(self):
        bsl = ('M=New Map; M.Insert(1,2); A=New Array; A.Add(M.Get(1)); '
               'S=New Structure; S.Insert("number",A.Get(0)); R=S.number;')
        with closing(Interpreter(allow_extensions=True)) as vm:
            plan=vm.prepare(bsl)
            vm.execute_prepared(plan)
            self.assertEqual(vm.variables['r'], 2)
            source=plan._plan.generated_source
            self.assertNotIn('_BindEmbeddedRowsOperation', source)
            self.assertIn('m._bsl_proc_insert(1, 2)', source)
            self.assertIn('a._bsl_value_get(0)', source)
            self.assertIn("s._bsl_proc_insert('number',", source)

    def test_callback_rebinds_array_slot_to_tree_rows_before_method(self):
        from test_python_direct_value_tree import DirectValueTreeTests
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        with closing(Interpreter(allow_extensions=True)) as vm:
            tree,row=DirectValueTreeTests().setup_tree(vm)
            lookups = []
            class ForeignRows(list):
                def __getitem__(self, index):
                    lookups.append(index)
                    return super().__getitem__(index)

            vm.register_function('Swap', lambda: vm.variables.__setitem__('a',tree.rows))
            def replace_storage():
                tree.rows.items = ForeignRows([row])
                return 0
            vm.register_function('Position',replace_storage)
            bsl = 'A=New Array; A.Add(8); Before=A.Get(0); Swap(); After=A.Get(Position());'
            plan=vm.prepare(bsl)
            src=plan._plan.generated_source
            self.assertIn('before = a._bsl_value_get(0)', src)
            self.assertIn('after = a._bsl_value_get(', src)
            self.assertNotIn('_BindEmbeddedRowsOperation', src)
            with self.assertRaises(BoundaryViolation):
                vm.execute_prepared(plan)
            self.assertEqual(vm.variables['before'],8)
            self.assertNotIn('after',vm.variables)
            self.assertEqual(lookups, [])
