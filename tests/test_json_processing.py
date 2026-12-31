"""Whole-family JSON workflows; native calibration is a separate evidence gate."""
from decimal import Decimal as D
from pathlib import Path
import tempfile
import os
import json
import random
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest.mock import patch

from yadinassi import BSLError, Interpreter
from yadinassi.execution.codegen.direct_structure import new_structure
from yadinassi.execution.direct.python_direct_plain_map import PlainMap, PlainFixedMap
from yadinassi.formats.json.json_processing import (
    BSLJSONReader, BSLJSONWriter, BSLJSONWriterSettings, BSLJSONLineBreak,
    BSLJSONValueType as T, read_json, write_json,
)
from yadinassi.types.values import BSLArray, BSLFixedArray, NULL
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure
from yadinassi.collections.maps import BSLMap, BSLFixedMap


class JSONFamilyTests(unittest.TestCase):
    def setUp(self):
        self.vm = Interpreter(lambda _: None, allow_extensions=True)

    def read(self, text, mapping=False):
        r = BSLJSONReader(); r.set_string(text)
        return read_json(r, mapping)

    def write(self, value):
        w = BSLJSONWriter(); w.set_string(BSLJSONWriterSettings(BSLJSONLineBreak.NONE))
        write_json(w, value)
        return w.close()

    def test_valid_json_does_not_run_the_trailing_comma_scan(self):
        with patch('yadinassi.formats.json.json_processing._without_array_trailing_commas',
                   side_effect=AssertionError('ordinary JSON must parse directly')):
            value = self.read('{"A":[", ]",-1.25,true,null]}')
            self.assertEqual(list(value.get_member('A')), [', ]', D('-1.25'), True, None])
        value = self.read('{"A":[", ]",-1.25,true,null, \n]}')
        self.assertEqual(list(value.get_member('A')), [', ]', D('-1.25'), True, None])
        for invalid in ('[1,,]', '[,]', '{"A":1,}', '[NaN,]'):
            with self.subTest(text=invalid), self.assertRaises(ValueError):
                self.read(invalid)

    def test_prepared_streaming_scalar_types_and_cursor(self):
        from contextlib import closing

        source = '{"a":["я", -12.50, true, false, null, "\\uD83D\\uDE00",], "a": -0.00}'
        expected_types = [T.START_OBJECT, T.PROPERTY_NAME, T.START_ARRAY, T.STRING,
                          T.NUMBER, T.BOOLEAN, T.BOOLEAN, T.NULL, T.STRING,
                          T.END_ARRAY, T.PROPERTY_NAME, T.NUMBER, T.END_OBJECT]
        expected_values = ['a', 'я', D('-12.50'), True, False, None, '😀', 'a', D('-0.00')]
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['source'] = source
                for reader, setstring, read, kind, value in (
                    ('JSONReader', 'SetString', 'Read', 'CurrentValueType', 'CurrentValue'),
                    ('ЧтениеJSON', 'УстановитьСтроку', 'Прочитать', 'ТипТекущегоЗначения', 'ТекущееЗначение'),
                ):
                    with self.subTest(extensions=extensions, reader=reader):
                        plan = vm.prepare(f"""
                            R=New {reader}; R.{setstring}(Source);
                            Types=New Array; Values=New Array;
                            While R.{read}() Do
                                K=R.{kind}; Types.Add(K);
                                If K=JSONValueType.String Or K=JSONValueType.Number
                                  Or K=JSONValueType.Boolean Or K=JSONValueType.Null
                                  Or K=JSONValueType.PropertyName Then
                                    Values.Add(R.{value});
                                EndIf;
                            EndDo;
                            Last=R.{kind}; More=R.{read}();
                        """)
                        vm.execute_prepared(plan)
                        self.assertEqual(list(vm.variables['types']), expected_types)
                        values = list(vm.variables['values'])
                        self.assertEqual(values, expected_values)
                        self.assertEqual([type(v) for v in values], [type(v) for v in expected_values])
                        self.assertEqual(values[2].as_tuple(), expected_values[2].as_tuple())
                        self.assertEqual(values[-1].as_tuple(), expected_values[-1].as_tuple())
                        self.assertIs(vm.variables['last'], T.NONE)
                        self.assertIs(vm.variables['more'], False)

    def test_bilingual_end_to_end(self):
        for reader, writer, read, write, setstring, close in (
            ('JSONReader', 'JSONWriter', 'ReadJSON', 'WriteJSON', 'SetString', 'Close'),
            ('ЧтениеJSON', 'ЗаписьJSON', 'ПрочитатьJSON', 'ЗаписатьJSON', 'УстановитьСтроку', 'Закрыть'),
        ):
            self.vm.execute(f'r=New {reader};r.{setstring}("{{""name"":""Привет"",""values"":[1.25,true,null]}}");'
                            f'x={read}(r);w=New {writer};w.{setstring}(New JSONWriterSettings(JSONLineBreak.None));'
                            f'{write}(w,x);s=w.{close}();')
            self.assertEqual(self.vm.execute('s'), '{"name":"Привет","values":[1.25,true,null]}')
            self.assertIs(self.vm.execute('x.values[2]'), None)
            self.assertEqual(self.vm.execute(f'(TypeOf(r)=Type("{reader}"))'), True)
            self.assertEqual(self.vm.execute(f'(TypeOf(w)=Type("{writer}"))'), True)

    def test_constructor_dispatch_does_not_call_host_equality(self):
        class Extension:
            def __eq__(self, other): raise AssertionError('unexpected constructor equality')
            def __call__(self): return D(42)
        self.vm.register_type('Extension', Extension())
        self.assertEqual(self.vm.execute('New Extension'), D(42))

    def test_null_enum_member_is_not_the_null_literal(self):
        for namespace in ('JSONValueType', 'ТипЗначенияJSON'):
            self.assertIs(self.vm.execute(namespace + '.Null'), T.NULL)
        self.assertIs(self.vm.execute('Null'), NULL)
        self.assertFalse(self.vm.execute('Null=1;'))
        self.assertIs(self.vm.execute('Null'), NULL)
        self.assertIs(self.vm.execute('TypeOf(JSONValueType.Null)'), self.vm.execute('Type("JSONValueType")'))

    def test_exact_decimal_null_boolean_unicode(self):
        values = self.read('[12345678901234567890.123456789,-2e-20,true,false,null,"\\uD83D\\uDE00"]')
        self.assertEqual(values.items, [D('12345678901234567890.123456789'), D('-2e-20'), True, False, None, '😀'])
        self.assertEqual(self.read(self.write(values)).items, values.items)
        self.assertEqual(self.write('\u2028\u2029'), '"\\u2028\\u2029"')

    def test_structure_map_and_fixed_collections(self):
        with self.assertRaises(ValueError): self.read('{"bad-key":1}')
        mapping = self.read('{"bad-key":1,"":2}', True)
        self.assertEqual(self.write(mapping), '{"bad-key":1,"":2}')
        for value in (BSLFixedMap(mapping), BSLFixedStructure(BSLStructure('a', D(1))),
                      BSLFixedArray(self.read('[1,2]'))):
            self.assertEqual(self.write(self.read(self.write(value), True)), self.write(value))
        mapping.insert(D(3), 'invalid')
        with self.assertRaises(TypeError): self.write(mapping)

    def test_direct_fixed_map_writes_detached_snapshot_with_string_keys(self):
        self.vm.execute('''M=New Map; M.Insert("Name", "ёж"); M.Insert("name", 7);
            F=New FixedMap(M); M.Clear();
            W=New JSONWriter; W.SetString(New JSONWriterSettings(JSONLineBreak.None));
            WriteJSON(W,F); S=W.Close();''')
        self.assertEqual(self.vm.variables['s'], '{"Name":"ёж","name":7}')
        for key in (D(0), False):
            with self.subTest(key=key):
                mapping = PlainMap()
                mapping[key] = 'not a string property'
                writer = BSLJSONWriter()
                writer.set_string()
                with self.assertRaisesRegex(TypeError, 'ожидается Строка'):
                    write_json(writer, PlainFixedMap(mapping))
                write_json(writer, D(3))
                self.assertEqual(writer.close(), '3')

    def test_direct_fixed_map_codec_uses_native_slots_not_foreign_mappings(self):
        class ForeignMapping:
            def __getitem__(self, key): raise AssertionError('getitem hook')
            def __iter__(self): raise AssertionError('iterator hook')
            def __len__(self): raise AssertionError('length hook')
            def items(self): raise AssertionError('items hook')

        mapping = PlainMap()
        mapping['a'] = D(1)
        fixed = PlainFixedMap(mapping)
        fixed._items = MappingProxyType(ForeignMapping())
        with patch.object(PlainFixedMap, '__iter__', ForeignMapping.__iter__), \
             patch.object(PlainFixedMap, '__getattribute__', ForeignMapping.__getitem__):
            self.assertEqual(self.write(fixed), '{"a":1}')
        fixed._snapshot = MappingProxyType(ForeignMapping())
        with self.assertRaisesRegex(TypeError, 'недопустимый снимок'):
            self.write(fixed)

    def test_nested_document_roundtrips(self):
        rng = random.Random(20261031)
        def value(depth):
            if depth == 0:
                return rng.choice([None, True, False, 12345678901234567890, -125, 'quote"\\\n', 'Привет😀'])
            kind = rng.randrange(3)
            if kind == 0: return [value(depth - 1) for _ in range(rng.randrange(5))]
            if kind == 1: return {f'key-{i}': value(depth - 1) for i in range(rng.randrange(5))}
            return value(0)
        for _ in range(100):
            expected = value(5)
            encoded = self.write(self.read(json.dumps(expected, ensure_ascii=False), True))
            self.assertEqual(json.loads(encoded), expected)

    def test_tokens_and_skip(self):
        r = BSLJSONReader(); r.set_string('[{"a":[1,2]},true,null]')
        self.assertIs(r.get_member('CurrentValueType'), T.NONE)
        with self.assertRaises(ValueError): r.get_member('CurrentValue')
        self.assertTrue(r.read()); self.assertIs(r.get_member('CurrentValueType'), T.START_ARRAY)
        with self.assertRaises(ValueError): r.get_member('CurrentValue')
        self.assertTrue(r.read()); self.assertIs(r._current[0], T.START_OBJECT)
        self.assertTrue(r.skip()); self.assertEqual(r._current, (T.BOOLEAN, True))
        self.assertTrue(r.read()); self.assertEqual(r._current, (T.NULL, None))
        self.assertTrue(r.read()); self.assertIs(r._current[0], T.END_ARRAY)
        self.assertFalse(r.read()); self.assertFalse(r.read())
        r.close()
        with self.assertRaises(ValueError): r.read()

    def test_read_subtree_and_continue(self):
        r = BSLJSONReader(); r.set_string('[{"a":1},2]'); r.read()
        self.assertEqual(self.write(read_json(r)), '{"a":1}')
        self.assertIs(r._current[0], T.END_OBJECT)
        self.assertEqual(read_json(r), D(2))
        r.read(); self.assertIs(r._current[0], T.END_ARRAY)

    def test_native_cursor_and_replacement(self):
        r = BSLJSONReader(); r.set_string('[1,2]'); r.read(); r.read()
        self.assertEqual(read_json(r), D(2))
        self.assertIsNone(read_json(r))
        r.close(); r.set_string('[1]'); r.read(); r.set_string('{"b":2}')
        self.assertEqual(read_json(r), D(1))
        r.close(); r.set_string('{"b":2}')
        self.assertEqual(self.write(read_json(r)), '{"b":2}')
        self.assertEqual(self.write(self.read('[1,]')), '[1]')
        self.assertEqual(self.write(self.read('["comma,]",[],]')), '["comma,]",[]]')
        for text in ('[,]', '[1,,]', '[,1,]', '{"a":1,}'):
            with self.subTest(text=text), self.assertRaises(ValueError): self.read(text)

    def test_manual_writer_mixed_with_global(self):
        w = BSLJSONWriter(); w.set_string(BSLJSONWriterSettings(BSLJSONLineBreak.NONE))
        w.write_start_object(); w.write_property_name('a'); w.write_start_array()
        w.write_value('quote"\\\n'); write_json(w, BSLStructure('b', D(3)))
        w.write_end_array(); w.write_end_object()
        self.assertEqual(w.close(), '{"a":["quote\\"\\\\\\n",{"b":3}]}')
        with self.assertRaises(ValueError): w.write_value(D(1))

    def test_files_with_bom_and_encodings(self):
        with tempfile.TemporaryDirectory(prefix='yadinassi-json-') as tmp:
            for encoding, bom, prefix in [('UTF-8', False, b'"'), ('UTF-8', True, b'\xef\xbb\xbf'),
                                           ('UTF-16', True, b'\xff\xfe'), ('UTF-16', False, b'"\x00'), ('windows-1251', False, b'"')]:
                path = Path(tmp) / 'data.json'
                w = BSLJSONWriter(); w.open_file(str(path), encoding, bom); w.write_value('Привет')
                self.assertEqual(w.close(), '')
                self.assertTrue(path.read_bytes().startswith(prefix))
                r = BSLJSONReader(); r.open_file(str(path), encoding)
                self.assertEqual(read_json(r), 'Привет')
                r.close(); path.unlink()

    def test_file_lifecycle_errors_and_regular_file_guard(self):
        with tempfile.TemporaryDirectory(prefix='yadinassi-json-life-') as tmp:
            path = Path(tmp) / 'data.json'; path.write_bytes(b'previous')
            w = BSLJSONWriter()
            with self.assertRaises(ValueError): w.open_file(str(path), 'unsupported')
            self.assertEqual(path.read_bytes(), b'previous')
            w.open_file(str(path)); self.assertEqual(path.read_bytes(), b'')
            old = w._file; w.set_string(); self.assertTrue(old.closed)
            w.open_file(str(path), 'windows-1251'); stream = w._file; w.write_value('😀')
            with self.assertRaises(UnicodeError): w.close()
            self.assertTrue(stream.closed)
            if hasattr(os, 'mkfifo'):
                fifo = Path(tmp) / 'pipe'; os.mkfifo(fifo)
                with self.assertRaises(ValueError): BSLJSONReader().open_file(str(fifo))
                with self.assertRaises((ValueError, OSError)): w.open_file(str(fifo))

    def test_bsl_file_workflow_optional_slots(self):
        with tempfile.TemporaryDirectory(prefix='yadinassi-json-bsl-') as tmp:
            path = str(Path(tmp) / 'данные.json').replace('"', '""')
            self.vm.execute('p=New JSONWriterSettings(, "  ");'
                            'w=New JSONWriter;w.OpenFile("' + path + '",,True,New JSONWriterSettings(JSONLineBreak.None));'
                            'WriteJSON(w,New Structure("name", "Привет"));s=w.Close();'
                            'r=New JSONReader;r.OpenFile("' + path + '",);x=ReadJSON(r);r.Close();')
            self.assertEqual(self.vm.execute('s'), '')
            self.assertEqual(self.vm.execute('x.name'), 'Привет')
            self.assertEqual(Path(tmp, 'данные.json').read_bytes(),
                             b'\xef\xbb\xbf' + '{"name":"Привет"}'.encode())

    def test_direct_structure_write_keeps_original_names_and_order(self):
        inner = new_structure('MixedCase', 'Привет')
        inner['MIXEDCASE'] = 'Новое'
        structure = new_structure('Nested,Second', inner, 'text')
        self.assertEqual(self.write(structure), '{"Nested":{"MixedCase":"Новое"},"Second":"text"}')

    def test_direct_structure_write_rejects_cycles(self):
        structure = new_structure('Self')
        structure['self'] = structure
        with self.assertRaisesRegex(ValueError, 'циклическая коллекция'):
            self.write(structure)

    def test_callback_free_file_omissions_use_canonical_json_defaults(self):
        for writer, reader, settings, open_file, write, read, close in (
            ('JSONWriter','JSONReader','JSONWriterSettings','OpenFile','WriteJSON','ReadJSON','Close'),
            ('ЗаписьJSON','ЧтениеJSON','ПараметрыЗаписиJSON','ОткрытьФайл','ЗаписатьJSON','ПрочитатьJSON','Закрыть'),
        ):
            with self.subTest(writer=writer), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'test.json'
                name = str(path).replace('"','""')
                self.vm.execute(
                    f's=New {settings}(, "  "); w=New {writer}; w.{open_file}("{name}",,True,s);'
                    f'{write}(w,"Привет"); w.{close}();'
                    f'r=New {reader}; r.{open_file}("{name}",); result={read}(r); r.{close}();'
                )
                self.assertEqual(path.read_bytes(), b'\xef\xbb\xbf' + '"Привет"'.encode())
                self.assertEqual(self.vm.variables['result'], 'Привет')
                opts = self.vm.variables['s']
                self.assertIs(opts.new_lines, BSLJSONLineBreak.AUTO)
                self.assertEqual(opts.padding_symbols, '  ')

    def test_json_file_omission_rejects_missing_path_and_arity_before_actual_effects(self):
        self.vm.execute('Function Tick() Raise "unexpected argument effect"; Return "utf-8"; EndFunction')
        self.vm.execute('r=New JSONReader; w=New JSONWriter;')
        for source, regex in (
            ('r.OpenFile(,Tick());','обязательного аргумента'),
            ('w.OpenFile(,Tick());','обязательного аргумента'),
            ('r.OpenFile(Tick(),,);','количество аргументов'),
            ('w.OpenFile(Tick(),,,,);','количество аргументов'),
            ('s=New JSONWriterSettings(Tick(),,);','от 0 до 2 аргументов'),
        ):
            with self.subTest(source=source), self.assertRaisesRegex(BSLError,regex):
                self.vm.execute(source)

    def test_explicit_internal_codec_refusal(self):
        for expression in ('New JSONReader', 'New JSONWriter', 'New JSONWriterSettings',
                           'JSONValueType.Number', 'JSONLineBreak.Auto', 'Type("JSONReader")'):
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.vm.execute('ValueToStringInternal(' + expression + ')')

    def test_invalid_documents_and_types(self):
        for text in ('', '{', '[1,,]', '{"a":}', 'NaN', 'Infinity', '1 2', '"bad\nline"'):
            with self.subTest(text=text), self.assertRaises(ValueError): self.read(text)
        for value in (NULL, object(), D('NaN'), D('Infinity')):
            with self.subTest(value=type(value)), self.assertRaises((TypeError, ValueError)): self.write(value)
        for code in ('New JSONReader(1)', 'ReadJSON(1)', 'WriteJSON(1,2)', 'r=New JSONReader;r.SetString(1)',
                     'r=New JSONReader;r.CurrentValue=1', 'JSONValueType.Number=1',
                     's=New JSONWriterSettings(JSONLineBreak.None);s.NewLines=JSONLineBreak.Auto'):
            with self.subTest(code=code), self.assertRaises(BSLError): self.vm.execute(code)

    def test_streaming_primitives_do_not_start_the_collection_encoder(self):
        writer = BSLJSONWriter()
        writer.set_string(BSLJSONWriterSettings(BSLJSONLineBreak.NONE))
        writer.write_start_array()
        with patch('yadinassi.formats.json.json_processing.encode_json_events',
                   side_effect=AssertionError('unexpected collection encoder')):
            for value in (None, False, True, 'ёж\u2028\u2029"\\', 4, D('1.250')):
                writer.write_value(value)
            writer.write_value(D('1.25E+9'), True)
            with self.assertRaises(ValueError):
                writer.write_value(D('Infinity'))
            writer.write_value(D('1E+150'), True)
            writer.write_end_array()
        self.assertEqual(writer.close(), '[null,false,true,"ёж\\u2028\\u2029\\"\\\\",4,1.250,1.25E9,1E150]')

    def test_bad_writer_sequences_and_reuse(self):
        w = BSLJSONWriter()
        with self.assertRaises(ValueError): w.write_value(D(1))
        w.set_string(); w.write_start_object()
        with self.assertRaises(ValueError): w.write_value(D(1))
        with self.assertRaises(ValueError): w.write_end_array()
        w.write_property_name('a')
        with self.assertRaises(ValueError): w.close()
        w.write_value(D(1)); w.write_end_object()
        self.assertEqual(self.write(self.read(w.close())), '{"a":1}')
        w.set_string(); w.write_value(True); self.assertEqual(w.close(), 'true')

    def test_cycles_and_no_host_hooks(self):
        a = BSLArray(); a.add(a)
        with self.assertRaises(ValueError): self.write(a)
        class Hostile:
            def __str__(self): raise AssertionError('host hook')
        with self.assertRaises(TypeError): self.write(Hostile())
        with self.assertRaises(ValueError): self.write(D('Infinity'))

    def test_ordinary_json_above_former_text_token_and_depth_quotas(self):
        text = 'Я' * 1_000_001
        self.assertEqual(self.read(self.write(text)), text)
        writer = BSLJSONWriter()
        writer.set_string()
        writer.write_value(text)
        self.assertEqual(self.read(writer.close()), text)
        data = self.read('[' + ','.join(['0'] * 100_001) + ']')
        self.assertEqual(len(data.items), 100_001)
        self.assertEqual(self.write(data), '[' + ','.join(['0'] * 100_001) + ']')
        text = '[' * 130 + '0' + ']' * 130
        self.assertEqual(self.write(self.read(text)), text)

    def test_procedure_semantics_and_private_surface(self):
        self.vm.execute('w=New JSONWriter;w.SetString();')
        for code in ('x=w.WriteStartObject()', 'x=WriteJSON(w,1)', 'x=w._parts', 'x=w.__class__'):
            with self.subTest(code=code), self.assertRaises(BSLError): self.vm.execute(code)
        self.vm.execute('WriteJSON(w,1);')
        self.assertEqual(self.vm.execute('w.Close()'), '1')

    def test_auto_layout_preserves_host_separator_and_quoted_newlines(self):
        import os
        from unittest import mock
        import yadinassi.formats.json.json_processing as json_processing
        for separator in ('\n', '\r\n'):
            with self.subTest(separator=repr(separator)):
                host_os = SimpleNamespace(**vars(os))
                host_os.linesep = separator
                with mock.patch.object(json_processing, 'os', host_os):
                    w = BSLJSONWriter()
                    w.set_string()
                    write_json(w, self.read('{"text":"a\\r\\nb\\nc"}'))
                    actual = w.close()
                self.assertEqual(actual, '{' + separator + '"text": "a\\r\\nb\\nc"' + separator + '}')
                self.assertEqual(self.read(actual).get('text'), 'a\r\nb\nc')

    def test_bsl_pretty_layout_skips_literal_string_contents(self):
        import sys
        from contextlib import closing
        from yadinassi.formats.json.json_processing import _layout

        source = """
        W=New JSONWriter;
        W.SetString(New JSONWriterSettings(JSONLineBreak.Unix,"  "));
        W.WriteStartObject();
        W.WritePropertyName("text"); W.WriteValue(Input);
        W.WritePropertyName("empty"); W.WriteStartArray(); W.WriteEndArray();
        W.WriteEndObject(); Result=W.Close();
        """
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare(source)
                steps=[]
                for value in ('x','Ж😀{}[],:x'*4096):
                    vm.variables['input']=value
                    count=0
                    def trace(frame,event,arg):
                        nonlocal count
                        if frame.f_code is _layout.__code__:
                            if event=='line':count+=1
                            return trace
                    previous=sys.gettrace();sys.settrace(trace)
                    try:vm.execute_prepared(plan)
                    finally:sys.settrace(previous)
                    steps.append(count)
                    expected='{\n  "text": '+json.dumps(value,ensure_ascii=False)+',\n  "empty": []\n}'
                    self.assertEqual(vm.variables['result'],expected)
                self.assertEqual(steps[0],steps[1])

    def test_bsl_layout_preserves_structural_tokens_and_escaping_in_all_modes(self):
        from contextlib import closing

        # The JSON encoder supplies the string escaping. A literal quote may
        # be preceded by odd runs of backslashes, a closing quote by even ones.
        texts = ['','😀Ж\u2028\u2029\r\n\t{}[],:']
        texts.extend('before'+'\\'*n+'"{}[],:after'+'\\'*n for n in (*range(9),64,1024,4096))
        for mode,separator,padding in (('Auto',os.linesep,''),('Unix','\n','  '),
                                       ('Windows','\r\n','\t'),('None',None,'  ')):
            source = f"""
            W=New JSONWriter;
            W.SetString(New JSONWriterSettings(JSONLineBreak.{mode}, Pad));
            W.WriteStartArray(); W.WriteStartObject();
            W.WritePropertyName(Name); W.WriteValue(Input);
            W.WritePropertyName("n"); W.WriteValue(1.25);
            W.WriteEndObject(); W.WriteStartObject(); W.WriteEndObject();
            W.WriteStartArray(); W.WriteEndArray(); W.WriteValue(True);
            W.WriteValue(Undefined); W.WriteEndArray(); Result=W.Close();
            """
            with closing(Interpreter()) as vm:
                vm.variables['pad']=padding
                plan=vm.prepare(source)
                for text in texts:
                    with self.subTest(mode=mode,text=text):
                        name='key'+text
                        vm.variables['name'],vm.variables['input']=name,text
                        vm.execute_prepared(plan)
                        obj=[{name:text,'n':1.25},{},[],True,None]
                        expected=json.dumps(obj,ensure_ascii=False,indent=padding if separator else None,
                                            separators=None if separator else (',',':'))
                        expected=expected.replace('\u2028','\\u2028').replace('\u2029','\\u2029')
                        if separator:expected=expected.replace('\n',separator)
                        self.assertEqual(vm.variables['result'],expected)

    def test_layout_and_settings_types(self):
        w = BSLJSONWriter(); w.set_string(BSLJSONWriterSettings(BSLJSONLineBreak.WINDOWS, '  '))
        write_json(w, self.read('{"a":[1,2]}'))
        self.assertEqual(w.close(), '{\r\n  "a": [\r\n    1,\r\n    2\r\n  ]\r\n}')
        for name in ('JSONValueType', 'JSONLineBreak', 'JSONWriterSettings'):
            self.assertIsNotNone(self.vm.execute(f'Type("{name}")'))


if __name__ == '__main__': unittest.main()
