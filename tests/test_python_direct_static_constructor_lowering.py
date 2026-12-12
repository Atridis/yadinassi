import unittest

from yadinassi import Interpreter


class StaticConstructorLoweringTests(unittest.TestCase):
    def test_standalone_static_classes_call_python_directly(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            W = New JSONWriter;
            W2 = Новый ЗаписьJSON;
            R = New JSONReader;
            X = New XMLWriter;
            T = Новый ТаблицаЗначений;
            L = New ValueList;
            N = New NumberQualifiers(6, 2);
            D = New TypeDescription("String");
            U = New UUID("00000000-0000-0000-0000-000000000000");
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        self.assertIn('w = _New_BSLJSONWriter()', generated)
        self.assertIn('w2 = _New_BSLJSONWriter()', generated)
        vm.execute_prepared(plan)
        self.assertIs(type(vm.variables['w']), type(vm.variables['w2']))
        for name in ('t', 'l'):
            self.assertEqual(vm.variables[name].get_method('Count')(), 0)

    def test_static_json_writer_settings_pass_default_slots_to_the_class(self):
        from yadinassi.formats.json.json_processing import BSLJSONLineBreak

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            A = New JSONWriterSettings(, "  ");
            B = Новый ПараметрыЗаписиJSON(JSONLineBreak.None,);
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_optional_service', generated)
        self.assertNotIn('_Omissions', generated)
        self.assertIn("a = _New_BSLJSONWriterSettings(None, '  ')", generated)
        self.assertIn("b = _New_BSLJSONWriterSettings(_K[0]['None'], None)", generated)
        vm.execute_prepared(plan)
        self.assertIs(vm.variables['a'].new_lines, BSLJSONLineBreak.AUTO)
        self.assertEqual(vm.variables['a'].padding_symbols, '  ')
        self.assertEqual(vm.variables['b'].padding_symbols, '')

    def test_invalid_constructor_slots_reject_before_evaluating_later_arguments(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('''
            Var Touched;
            Function Touch()
                Touched = True;
                Return "";
            EndFunction
            Touched = False;
            Caught = False;
            Try
                A = New JSONWriterSettings(, Touch(), "");
            Except
                Caught = True;
            EndTry;
        ''')
        self.assertIs(vm.variables['caught'], True)
        self.assertIs(vm.variables['touched'], False)
        self.assertNotIn('a', vm.variables)

    def test_fixed_collections_call_their_snapshot_operations_directly(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            Nested = New Array;
            Nested.Add(3);
            A = New Array;
            A.Add(Nested);
            F = Новый ФиксированныйМассив(A);
            Nested.Set(0, 30);
            M = New Map;
            M.Insert(1, 2);
            FM = New FixedMap(M);
            M.Insert(1, 20);
            S = New Structure("KeY", 7);
            FS = Новый ФиксированнаяСтруктура(S);
            Direct = New FixedStructure("Other", 9);
            S.Key = 70;
            R = F[0][0] + FM.Get(1) + FS.Key + Direct.Other;
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        self.assertIn('f = _New_BSLFixedArray(a, _direct=True)', generated)
        self.assertIn('fm = _New_PlainFixedMap(m)', generated)
        self.assertIn('fs = _New_BSLFixedStructure(s)', generated)
        self.assertIn("direct = _New_BSLFixedStructure('Other', 9)", generated)
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['r'], 21)

    def test_pure_descriptors_construct_directly_without_io(self):
        from unittest.mock import patch

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            F = Новый Файл("not-read.txt");
            D = New TextDocument;
            H = New HTTPRequest("/somewhere");
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        self.assertIn("f = _New_BSLFile('not-read.txt')", generated)
        self.assertIn('d = _New_BSLTextDocument()', generated)
        self.assertIn("h = _New_BSLHTTPRequest('/somewhere')", generated)
        with patch('os.open', side_effect=AssertionError('constructor opened a file')), \
             patch('socket.create_connection', side_effect=AssertionError('constructor used the network')):
            vm.execute_prepared(plan)
        self.assertEqual(vm.execute('F.Name'), 'not-read.txt')
        self.assertEqual(vm.execute('D.GetText()'), '')
        self.assertEqual(vm.execute('H.ResourceAddress'), '/somewhere')

    def test_standalone_value_tree_constructs_the_same_live_model(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            T = New ValueTree;
            R = T.Rows.Add();
            T.Columns.Add("Name");
            R.Name = "root";
            A = Новый ДеревоЗначений;
            Result = T.Rows.Get(0).Name;
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        self.assertIn('t = (_CheckValueTreeClass(), _New_BSLValueTree())[1]', generated)
        self.assertIn('a = (_CheckValueTreeClass(), _New_BSLValueTree())[1]', generated)
        vm.execute_prepared(plan)
        self.assertEqual(vm.variables['result'], 'root')
        self.assertEqual(vm.execute('A.Rows.Count()'), 0)

    def test_unopened_text_streams_call_their_classes_directly(self):
        from unittest.mock import patch

        from yadinassi.streams.file_io import BSLTextReader, BSLTextWriter

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            W = New TextWriter;
            R = New TextReader;
            W2 = Новый ЗаписьТекста;
            R2 = Новый ЧтениеТекста;
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        with (patch.object(BSLTextReader, 'open', side_effect=AssertionError('constructor opened input')),
              patch.object(BSLTextWriter, 'open', side_effect=AssertionError('constructor opened output')),
              patch('yadinassi.streams.file_io.nullcontext',
                    side_effect=AssertionError('passive constructor entered I/O context'))):
            vm.execute_prepared(plan)
        for name, expected in (('r', BSLTextReader), ('r2', BSLTextReader),
                               ('w', BSLTextWriter), ('w2', BSLTextWriter)):
            self.assertIs(type(vm.variables[name]), expected)
        self.assertIn("r = _New_BSLTextReader(_direct_stream=_StreamContext(", vm.prepare(
            'R = New TextReader(Path);')._plan.generated_source)
        self.assertIn("w = _New_BSLTextWriter(_direct_stream=_StreamContext(", vm.prepare(
            'W = Новый ЗаписьТекста(Path);')._plan.generated_source)

    def test_compression_settings_are_direct_but_storage_owns_capture(self):
        from unittest.mock import patch

        from yadinassi.streams import data_compression

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('Default = New Deflation; Settings = Новый СжатиеДанных(9);')
        generated = plan._plan.generated_source
        self.assertIn('default = _New_BSLDeflation()', generated)
        self.assertIn('settings = _New_BSLDeflation(9)', generated)
        self.assertNotIn('resolve_service', generated)
        with patch.object(data_compression.zlib, 'compress', side_effect=AssertionError('settings compressed data')):
            vm.execute_prepared(plan)
        self.assertEqual(data_compression.compression_degree(vm.variables['default']), -1)
        self.assertEqual(data_compression.compression_degree(vm.variables['settings']), 9)
        vm.execute('Storage = New ValueStorage("data", Settings); Result = Storage.Get();')
        self.assertEqual(vm.variables['result'], 'data')

    def test_real_boundaries_keep_their_own_paths(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            D = New ("JSONWriter");
            S = New MemoryStream;
            F = New FileStream("example");
            X = New TextDocument(1);
            H = New HTTPConnection("example.test");
            T = New TypeDescription("String",,);
        ''')
        generated = plan._plan.generated_source
        self.assertIn('_Construct(', generated)
        self.assertIn('s = _New_BSLMemoryStream(_zip_owner=_MemoryStreamOwner(_C))', generated)
        for name in ('filestream', 'textdocument'):
            self.assertIn("bind_registered_constructor('" + name + "'", generated)
        self.assertIn("h = _New_BSLHTTPConnection('example.test')", generated)
        self.assertIn("t = _New_BSLTypeDescription('String', None, None)", generated)
        self.assertNotIn('resolve_service', generated)
        self.assertNotIn('resolve_optional_service', generated)

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        plan = vm.prepare('W = New JSONWriter;')
        self.assertIn("w = _New_BSLJSONWriter()", plan._plan.generated_source)


    def test_static_contextual_and_plain_types_share_the_rule_in_a_sqlite_program(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from sqlite_catalog_fixture import configuration_files
        from yadinassi.configuration.configuration_xml import import_configuration
        from yadinassi.db.database_context import SQLiteDBContext

        with TemporaryDirectory() as directory, SQLiteDBContext.create(
                Path(directory) / 'direct.sqlite', import_configuration(configuration_files())) as database:
            vm = Interpreter(database_context=database)
            try:
                plan = vm.prepare('''
                    T = "SELECT COUNT(*) AS N FROM Catalog.Products";
                    Q = New Query("SELECT COUNT(*) AS N FROM Catalog.Products");
                    R = Новый Запрос(T);
                    M = New TempTablesManager;
                    W = New JSONWriter;
                    S = Q.Execute().Select();
                    S.Next();
                    Count = S.N;
                ''')
                generated = plan._plan.generated_source
                self.assertNotIn('resolve_service', generated)
                self.assertIn("q = _New_BSLQuery(_C.vm._catalogs,", generated)
                self.assertIn("r = _New_BSLQuery(_C.vm._catalogs, t,", generated)
                self.assertIn("m = _New_BSLTempTablesManager(_C.vm._catalogs._metadata)", generated)
                self.assertNotIn("bind_query", generated)
                self.assertIn('_New_BSLJSONWriter()', generated)
                vm.execute_prepared(plan)
                self.assertEqual(vm.variables['count'], 0)
                self.assertIs(vm.variables['q']._catalogs, vm._catalogs)
                self.assertIs(vm.variables['r']._documents, vm._documents)
            finally:
                vm.close()

    def test_static_plain_query_never_invokes_mutated_host_registration(self):
        from unittest.mock import patch
        from yadinassi.types.values import HostFunction

        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            Var Touched;
            Function Text()
                Touched = True;
                Return "";
            EndFunction
            Touched = False;
            R = New Query(Text());
        ''')
        from yadinassi.db.query.queries import BSLQuery
        self.assertIn("_New_BSLQuery(_C.vm._catalogs, _T1(),", plan._plan.generated_source)
        with patch.dict(vm.types, query=HostFunction('Query', lambda text: self.fail('host override'))):
            vm.execute_prepared(plan)
        self.assertIs(vm.variables['touched'], True)
        self.assertIs(type(vm.variables['r']), BSLQuery)


    def test_query_admits_its_context_before_argument_effects(self):
        from unittest.mock import patch
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.types.values import HostFunction

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            Var Touched;
            Function Text()
                Touched = True;
                Return "";
            EndFunction
            Touched = False;
            R = New Query(Text());
        ''')
        self.assertIn("_New_BSLQuery(None, _direct_admission=_AdmitContextConstructor(", plan._plan.generated_source)
        with patch.dict(vm.types, query=HostFunction('Query', lambda text: text)):
            with self.assertRaisesRegex(BoundaryViolation, 'registration'):
                vm.execute_prepared(plan)
        self.assertIs(vm.variables['touched'], False)

    def test_query_rejects_registration_changed_by_text_expression(self):
        from unittest.mock import patch
        from yadinassi.db.query.queries import BSLQuery
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.types.values import HostFunction

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        touched = []
        def change():
            touched.append(True)
            vm.types['query'] = HostFunction('Query', lambda text: text)
            return 'SELECT 1'
        vm.functions['changetext'] = HostFunction('ChangeText', change)
        plan = vm.prepare('Q = New Query(ChangeText());')
        with patch.object(BSLQuery, 'set_member', side_effect=AssertionError('class initialized')):
            with self.assertRaisesRegex(BoundaryViolation, 'changed during argument'):
                vm.execute_prepared(plan)
        self.assertEqual(touched, [True])
        self.assertNotIn('q', vm.variables)
