"""Ordinary owned data-I/O workflows and deterministic bounded admission tests."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import tempfile
import sys
import unittest
from unittest import mock

from yadinassi import Interpreter
from yadinassi.formats.storage import serialization
from yadinassi.streams import data_io as api
from yadinassi.streams.data_io import BSLDataReader as Reader, BSLDataWriter as Writer, BSLReadDataResult as Result
from yadinassi.streams.binary_streams import (BSLMemoryStream as Memory, BSLBinaryDataBuffer as Buffer,
    BSLByteOrder as Order, BSLPositionInStream as Origin)
from yadinassi.streams.file_io import BSLBinaryData as Binary
from yadinassi.types.values import BSLArray, BSLType
from yadinassi.types.type_values import type_of


def reader(data): return Reader(Binary.from_bytes(data))
def array(*values):
    result = BSLArray()
    for value in values: result.add(value)
    return result


class DataIOTests(unittest.TestCase):
    def test_unsigned_integer_roundtrip_all_widths_and_orders(self):
        stream = Memory(); writer = Writer(stream)
        for order in (Order.LITTLE, Order.BIG):
            for width in (2,4,8): getattr(writer, 'write'+str(width*8))((1<<(width*8))-1, order)
        writer.write_byte(255); writer.close(); stream.seek(0, Origin.BEGIN)
        source = Reader(stream)
        for order in (Order.LITTLE, Order.BIG):
            for width in (2,4,8): self.assertEqual(getattr(source, 'read'+str(width*8))(order), (1<<(width*8))-1)
        self.assertEqual(source.read_byte(), 255)
        self.assertFalse(source.get_member('ReadCompleted'))
        self.assertIsNone(source.read_byte()); self.assertTrue(source.get_member('ReadCompleted'))

    def test_read_result_copy_and_readonly_stream(self):
        source = reader(b'abc'); result = source.read(2); source.close()
        self.assertEqual(result.get_member('Size'), 2)
        self.assertFalse(result.get_member('MarkerFound')); self.assertEqual(result.get_member('MarkerIndex'), -1)
        buffer = result.get_buffer(); buffer.set(0, 90)
        self.assertEqual(result.get_binary_data()._data,b'ab')
        stream = result.open_stream()
        self.assertEqual(stream._read_bytes(1),b'a')
        with self.assertRaises(ValueError): stream._write_bytes(b'z')
        self.assertEqual(result.open_stream()._read_bytes(2),b'ab')
        with self.assertRaises((ValueError,TypeError)): result.set_member('Size',0)

    def test_buffer_overloads_preflight_and_count(self):
        source = reader(b'abcd'); target = Buffer(5)
        self.assertEqual(source.read_buffer(target,1,2),2)
        self.assertEqual(bytes(target._view),b'\0ab\0\0')
        self.assertEqual(bytes(source.read_buffer(2)._view),b'cd')
        source = reader(b'ab'); readonly = Buffer(2); readonly.set_readonly()
        with self.assertRaises(ValueError): source.read_buffer(readonly,0,2)
        self.assertEqual(source.source_stream().current_position(),0)
        with self.assertRaises(ValueError): source.read_buffer(target,4,2)
        self.assertEqual(source.source_stream().current_position(),0)

    def test_marker_results_and_remaining_cursor(self):
        source = reader(b'aa::bb|cc'); marker = array('::',Buffer.from_bytes(b'|'))
        result = source.read_to(marker)
        self.assertEqual((result._data,result._marker), (b'aa',0))
        self.assertEqual(source.skip_to(marker),1)
        self.assertEqual(source.read()._data,b'cc')
        self.assertEqual(reader(b'abc').skip_to('!'),-1)
        self.assertEqual(reader(b'abc').read_to('!')._data,b'abc')

    def test_split_parts_and_delimiters(self):
        parts = reader(b'a|bb|').split('|')
        self.assertEqual([x._data for x in parts],[b'a',b'bb',b''])
        self.assertEqual([x._marker for x in parts],[0,0,-1])
        self.assertEqual([x._data for x in reader(b'abcde').split_parts(2)],[b'ab',b'cd',b'e'])
        self.assertEqual(reader(b'').split_parts(2).items,[])

    def test_more_than_old_part_limit_in_both_split_forms(self):
        count = 4097
        source = reader(b'x'*count)
        self.assertEqual(len(reader(b'|'.join([b'x']*count)).split('|').items), count)
        self.assertEqual(len(source.split_parts(1).items), count)
        self.assertEqual(source.source_stream().current_position(), count)

    def test_markers_are_closed_types(self):
        source = reader(b'abc')
        for value in ('',array(),object(),Buffer(0)):
            with self.assertRaises((ValueError,TypeError)): source.read_to(value)
        self.assertEqual(source.source_stream().current_position(),0)

    def test_direct_marker_arrays_for_read_skip_and_split(self):
        with closing(Interpreter()) as vm:
            vm.execute("""
                M=New Array; M.Add(":"); M.Add("::");
                R=New DataReader(GetBinaryDataFromString("a::b"));
                X=R.ReadTo(M); Index=X.MarkerIndex; Size=X.Size; Tail=R.ReadChars();
                R=New DataReader(GetBinaryDataFromString("a::b"));
                Skipped=R.SkipTo(M); AfterSkip=R.ReadChars();
                R=New DataReader(GetBinaryDataFromString("a::b"));
                Parts=R.Split(M); PartsCount=Parts.Count(); Marker=Parts[0].MarkerIndex;
            """)
            self.assertEqual(tuple(vm.variables[name] for name in
                ('index','size','tail','skipped','afterskip','partscount','marker')),
                (Decimal(1),Decimal(1),'b',Decimal(1),'b',Decimal(2),Decimal(1)))

    def test_exact_list_marker_validation_is_bounded_before_consumption(self):
        class ForeignList(list):
            def __iter__(self): raise AssertionError('foreign iteration')
            def __len__(self): raise AssertionError('foreign length')
            def __getitem__(self, key): raise AssertionError('foreign lookup')
        source = reader(b'abc')
        for bad in ([], ('a',), ForeignList(['a']), ['b', object()]):
            with self.subTest(kind=type(bad)),self.assertRaises((TypeError,ValueError)):
                source.read_to(bad)
            self.assertEqual(source.source_stream().current_position(),0)
        self.assertEqual(source.read_to(['b'])._data,b'a')

    def test_text_encoding_bom_and_line_conversion(self):
        stream = Memory(); writer = Writer(stream,'UTF-16BE',None,'!', '\r\n',True)
        writer.write_chars('Ж\n'); writer.write_line('Ю'); writer.close()
        self.assertTrue(bytes(stream._state.data).startswith(b'\xfe\xff'))
        stream.seek(0,Origin.BEGIN); source = Reader(stream,'UTF-16BE',None,'!')
        self.assertEqual(source.read_chars(3),'Ж\n')
        self.assertEqual(source.read_line(),'Ю')
        self.assertEqual(source.read_line(),'')

    def test_utf8_chars_and_default_line_splitters(self):
        source = reader('Ж😀X'.encode())
        self.assertEqual(source.read_chars(1),'Ж')
        self.assertEqual(source.read_chars(1),'\ud83d')
        self.assertEqual(source.read_chars(),'X')
        source = reader(b'a\r\nb\nc\rd')
        self.assertEqual([source.read_line() for _ in range(4)],['a','b','c','d'])

    def test_mixed_encoding_and_binary_fields_do_not_decode_ahead(self):
        source = reader('Ж'.encode('utf-16-le') + b'x\xff')
        self.assertEqual(source.read_chars(1, 'UTF-16LE'), 'Ж')
        self.assertEqual(source.read_chars(1, 'UTF-8'), 'x')
        self.assertEqual(source.read_byte(), 255)
        source = reader(b'hello\n\xff')
        self.assertEqual(source.read_line(), 'hello')
        self.assertEqual(source.read_byte(), 255)

    def test_measured_partial_integer_longest_marker_and_text_completion(self):
        source = reader(b'x')
        self.assertIsNone(source.read16())
        self.assertEqual(source.source_stream().current_position(), 0)
        self.assertTrue(source.get_member('ReadCompleted'))
        self.assertEqual(source.read_byte(), 120)
        source = reader(b'a::b')
        result = source.read_to(array(':', '::'))
        self.assertEqual((result._data, result._marker, source.read_chars()), (b'a', 1, 'b'))
        source = reader(b'ab')
        self.assertEqual(source.read_chars(), 'ab')
        self.assertFalse(source.get_member('ReadCompleted'))

    def test_measured_file_writer_preserves_unwritten_suffix(self):
        with tempfile.TemporaryDirectory(prefix='data-io-owned-') as tmp:
            path = Path(tmp)/'packet.bin'; path.write_bytes(b'ab')
            writer = Writer(str(path)); writer.write_chars('x'); writer.close()
            self.assertEqual(path.read_bytes(), b'xb')

    def test_measured_skip_absolute_position_and_utf16_count(self):
        source = reader(b'abc')
        self.assertEqual([source.skip(1), source.skip(1), source.skip(9)], [1,2,3])
        self.assertFalse(source.get_member('ReadCompleted'))
        for encoding in ('utf-8', 'utf-16-le', 'utf-16-be'):
            source = Reader(Binary.from_bytes('😀x'.encode(encoding)), encoding)
            self.assertEqual(source.read_chars(2), '😀')
            self.assertEqual(source.read_chars(), 'x')
            source = Reader(Binary.from_bytes('😀x'.encode(encoding)), encoding)
            self.assertEqual(source.read_chars(1), '\ud83d')
            self.assertEqual(source.read_chars(1), 'x')

    def test_measured_stream_alias_shares_cursor_close_and_readonly_authority(self):
        stream = Memory(); writer = Writer(stream); source = Reader(stream)
        alias = source.source_stream(); target = writer.target_stream()
        self.assertIsNot(alias, stream); self.assertIsNot(target, stream)
        writer.write_byte(65); self.assertEqual(alias.current_position(), 1)
        alias.seek(0, Origin.BEGIN); self.assertEqual(source.read_byte(), 65)
        alias.close()
        for obj in (stream, target):
            with self.assertRaises(ValueError): obj.current_position()
        stream = Memory(Buffer.from_bytes(b'a')); readonly = stream.get_readonly_stream()
        alias = Reader(readonly).source_stream()
        alias = Reader(Reader(alias).source_stream()).source_stream()
        self.assertIs(alias._data_io_source, readonly)
        with self.assertRaises(ValueError): alias._write_bytes(b'b')
        with self.assertRaises(ValueError): Writer(alias)
        self.assertEqual(stream._state.data, b'a')
        readonly.close()
        with self.assertRaises(ValueError): alias.current_position()

    def test_settings_mutability(self):
        source = reader(b'\x01\x02')
        source.set_member('ByteOrder',Order.BIG)
        self.assertIs(source.get_member('ByteOrder'),Order.BIG)
        self.assertEqual(source.read16(),513)
        source.set_member('TextEncoding','cp1251'); self.assertEqual(source.get_member('TextEncoding'),'cp1251')
        source.set_member('LineSplitter','!')
        for value in ('<>', '\r\n'):
            with self.assertRaises(ValueError): source.set_member('ConvertedLineDelimiter',value)
        self.assertEqual(source.get_member('ConvertedLineDelimiter'),'\r\n')
        writer = Writer(Memory())
        with self.assertRaises((ValueError,TypeError)): writer.set_member('ByteOrder',Order.BIG)
        with self.assertRaises(ValueError): source.set_member('TextEncoding','unknown-codec')
        self.assertEqual(source.get_member('TextEncoding'),'cp1251')

    def test_measured_byte_order_property_and_explicit_override(self):
        source=reader(b'\x02\x01\x01\x02\x01\x02')
        self.assertEqual(source.read16(),258)
        source.set_member('ByteOrder',Order.BIG)
        self.assertIs(source.get_member('ByteOrder'),Order.BIG)
        self.assertEqual(source.read16(),513)
        self.assertEqual(source.read16(Order.BIG),258)

    def test_owned_file_create_append_close_and_binary_transfer(self):
        with tempfile.TemporaryDirectory(prefix='data-io-owned-') as tmp:
            path=Path(tmp)/'packet.bin'
            writer=Writer(str(path)); writer.write_byte(1); writer.write(Binary.from_bytes(b'ab')); writer.close()
            writer=Writer(str(path),None,None,None,True); writer.write_byte(2); writer.close()
            source=Reader(str(path)); self.assertEqual(source.read()._data,b'\x01ab\x02'); internal=source.source_stream(); source.close()
            with self.assertRaises(ValueError): internal.current_position()
            self.assertEqual(path.read_bytes(),b'\x01ab\x02')

    def test_invalid_constructor_settings_do_not_truncate_file(self):
        with tempfile.TemporaryDirectory(prefix='data-io-owned-') as tmp:
            path=Path(tmp)/'keep.bin'; path.write_bytes(b'keep')
            for kwargs in ({'encoding':'unknown'}, {'order':'big'}, {'splitter':1}):
                with self.assertRaises((ValueError,TypeError)): Writer(str(path),**kwargs)
                self.assertEqual(path.read_bytes(),b'keep')

    def test_borrowed_stream_lifecycle_and_reader_writer_copy(self):
        source_stream=Memory(Buffer.from_bytes(b'abc')); source=Reader(source_stream)
        target_stream=Memory(); target=Writer(target_stream)
        self.assertEqual(source.copy_to(target,2),2)
        target.write(source.read()); target.flush(); source.close(); target.close()
        self.assertEqual(bytes(target_stream._state.data),b'abc')
        self.assertEqual(source_stream.current_position(),3)
        with self.assertRaises(ValueError): source.read()
        with self.assertRaises(ValueError): target.write_byte(2)

    def test_write_failure_does_not_advance_source(self):
        source=reader(b'ab'); target=Memory(Buffer(1)); writer=Writer(target)
        with self.assertRaises(ValueError): source.copy_to(writer)
        self.assertEqual(source.source_stream().current_position(),0)
        self.assertEqual(bytes(target._state.data),b'\0')

    def test_write_ranges_and_text_budget_before_mutation(self):
        target=Memory(); writer=Writer(target)
        for value in (-1,256,True,'1',Decimal('NaN'),Decimal('1.1')):
            with self.assertRaises((ValueError,TypeError)): writer.write_byte(value)
        with mock.patch.object(api,'MAX_BYTES',3),self.assertRaises(ValueError): writer.write_chars('😀')
        with mock.patch.object(api,'MAX_BYTES',3),self.assertRaises(ValueError): writer.write_chars('\n\n')
        self.assertEqual(target.current_position(),0)
        writer.write_buffer(Buffer.from_bytes(b'abcd'),1,2)
        self.assertEqual(bytes(target._state.data),b'bc')

    def test_text_byte_budget_preserves_error_precedence_and_exact_boundary(self):
        for codec in ('utf-8', 'utf-16-le', 'utf-16-be'):
            with self.subTest(codec=codec), mock.patch.object(api, 'MAX_BYTES', 4):
                stream = Memory(); writer = Writer(stream, codec)
                with self.assertRaisesRegex(ValueError, 'превышен предел ресурсов'):
                    writer.write_chars('\ud800😀')
                self.assertEqual(stream.current_position(), 0)
                with self.assertRaises(UnicodeEncodeError):
                    writer.write_chars('\ud800')
                self.assertEqual(stream.current_position(), 0)
                writer.write_chars('😀')
                self.assertEqual(bytes(stream._state.data), '😀'.encode(codec))

    def test_optional_holes_do_not_evaluate_unknown_factory_receivers(self):
        out=[]; Interpreter(out.append).execute('''S=New MemoryStream; W=New DataWriter(S);
Function Make() Message("factory-called"); Return W; EndFunction
Try Make().WriteLine("x",,"!"); Except Message("rejected"); EndTry;
Message(S.Size());''')
        self.assertEqual(out,['rejected','0'])

    def test_types_codecs_optional_dispatch_and_readonly_result(self):
        out=[]; Interpreter(out.append).execute('''S=New MemoryStream; W=New DataWriter(S,,ByteOrder.BigEndian);
W.WriteInt16(258); W.WriteLine("x",,"!"); W.Close(); S.Seek(0,PositionInStream.Begin);
R=New DataReader(S,,ByteOrder.BigEndian); Message(R.ReadInt16()); Q=R.Read();
Message(TypeOf(R)=Type("DataReader")); Message(TypeOf(W)=Type("ЗаписьДанных"));
Message(TypeOf(Q)=Type("ReadDataResult")); Message(Q.Size);
Try New ReadDataResult; Except Message("no-constructor"); EndTry;
Try ValueToStringInternal(Q); Except Message("no-codec"); EndTry;''')
        self.assertEqual(out,['258','Да','Да','Да','2','no-constructor','no-codec'])
        self.assertIs(type_of(reader(b'a')),BSLType.DATA_READER)
        with self.assertRaises(ValueError): serialization.value_to_string_internal(reader(b'a'))

class DataIOLookaheadTests(unittest.TestCase):
    def test_prepared_read_chars_fixed_width_and_surrogate_boundaries(self):
        for extensions in (False, True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                for code in (
                    "R=New DataReader(B, Encoding); X=R.ReadChars(K); "
                    "Position=R.SourceStream().CurrentPosition(); Done=R.ReadCompleted; Tail=R.ReadChars();",
                    "R=Новый ЧтениеДанных(B, Encoding); X=R.ПрочитатьСимволы(K); "
                    "Position=R.ИсходныйПоток().ТекущаяПозиция(); Done=R.ЧтениеЗавершено; Tail=R.ПрочитатьСимволы();",
                ):
                    plan = vm.prepare(code)
                    for codec in ('utf-8', 'utf-16-le', 'utf-16-be'):
                        for text, count, expected, consumed, tail, done in (
                            ('A' * 16384 + 'Ж', 16384, 'A' * 16384, 'A' * 16384, 'Ж', False),
                            ('AB', 3, 'AB', 'AB', '', True),
                            ('Ж😀x', 2, 'Ж\ud83d', 'Ж😀', 'x', False),
                            ('😀x', 0, '', '', '😀x', False),
                        ):
                            with self.subTest(codec=codec, count=count, text=text[:8]):
                                vm.variables.update(b=Binary.from_bytes(text.encode(codec)), encoding=codec, k=count)
                                vm.execute_prepared(plan)
                                self.assertEqual(tuple(vm.variables[name] for name in ('x', 'position', 'done', 'tail')),
                                    (expected, len(consumed.encode(codec)), done, tail))

    def test_prepared_read_chars_does_not_convert_each_unit(self):
        # Profile the public BSL path rather than timing or inspecting bytecode.
        # No ord() or int.from_bytes() loop is needed in the reader for these
        # normal paths, including non-ASCII UTF-16 code units.
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                for method in (
                    "R=New DataReader(B, Encoding); X=R.ReadChars({count});",
                    "R=Новый ЧтениеДанных(B, Encoding); X=R.ПрочитатьСимволы({count});",
                ):
                    for codec, text, count in (
                        ('utf-8', 'A' * 32768, 16384),
                        ('utf-8', 'Ж😀' * 8192, None),
                        ('utf-16-le', 'Ж' * 32768, 16384),
                        ('utf-16-be', 'Ж' * 32768, 16384),
                    ):
                        with self.subTest(extensions=extensions, codec=codec, count=count, method=method):
                            plan = vm.prepare(method.format(count='' if count is None else 'K'))
                            vm.variables.update(b=Binary.from_bytes(text.encode(codec)), encoding=codec, k=count)
                            calls = {'ord': 0, 'from_bytes': 0}

                            def profile(frame, event, arg):
                                if event == 'c_call' and frame.f_globals is api.__dict__:
                                    if arg is ord:
                                        calls['ord'] += 1
                                    elif arg == int.from_bytes:
                                        calls['from_bytes'] += 1

                            previous = sys.getprofile()
                            sys.setprofile(profile)
                            try:
                                vm.execute_prepared(plan)
                            finally:
                                sys.setprofile(previous)
                            self.assertEqual(vm.variables['x'], text if count is None else text[:count])
                            self.assertEqual(calls, {'ord': 0, 'from_bytes': 0})

    def test_prepared_text_encoding_has_no_redundant_width_scan(self):
        from yadinassi.http import http_client
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                for source in (
                    'S=New MemoryStream; W=New DataWriter(S,Encoding); W.WriteChars(T); W.Close();',
                    'S=Новый ПотокВПамяти; W=Новый ЗаписьДанных(S,Encoding); W.ЗаписатьСтроку(T); W.Закрыть();',
                    'R=New HTTPRequest("/"); R.SetBodyFromString(T,Encoding,ByteOrderMarkUse.DontUse);',
                    'R=Новый HTTPЗапрос("/"); R.УстановитьТелоИзСтроки(T,Encoding,ИспользованиеByteOrderMark.НеИспользовать);',
                ):
                    plan = vm.prepare(source)
                    for codec in ('utf-8', 'utf-16-le', 'utf-16-be', 'cp1251'):
                        text = 'abЖ' * 8192
                        with self.subTest(extensions=extensions, source=source, codec=codec):
                            vm.variables.update(t=text, encoding=codec)
                            calls = {"ord": 0, "encode": 0}

                            def profile(frame, event, arg):
                                if (event == 'c_call' and
                                        (frame.f_globals is api.__dict__ or frame.f_globals is http_client.__dict__)):
                                    if arg is ord:
                                        calls["ord"] += 1
                                    elif getattr(arg, '__name__', '') == 'encode':
                                        calls["encode"] += 1

                            previous = sys.getprofile()
                            try:
                                sys.setprofile(profile)
                                vm.execute_prepared(plan)
                            finally:
                                sys.setprofile(previous)
                            if 'DataWriter' in source or 'ЗаписьДанных' in source:
                                actual = bytes(vm.variables['s']._state.data)
                                expected = (text + ('\n' if 'ЗаписатьСтроку' in source else '')).encode(codec)
                            else:
                                actual = vm.variables['r'].get_body_as_binary_data()._data
                                expected = text.encode(codec)
                            self.assertEqual(actual, expected)
                            self.assertEqual(calls, {"ord": 0, "encode": 1})

    def test_read_chars_requested_bytes_scale_with_consumed_prefix(self):
        for size in (8000, 16000):
            source = reader(b'x' * size)
            with mock.patch.object(source._stream, '_read_bytes', wraps=source._stream._read_bytes) as read:
                for _ in range(size // 80): self.assertEqual(source.read_chars(80), 'x' * 80)
            self.assertLessEqual(sum(call.args[0] for call in read.call_args_list), 4 * size + 3)
            self.assertEqual(source.source_stream().current_position(), size)

    def test_short_lines_and_markers_never_request_remaining_tail(self):
        for operation, delimiter in (('read_line', b'\n'), ('read_to', b'|')):
            source = reader((b'x' * 79 + delimiter) * 200)
            with mock.patch.object(source._stream, '_read_bytes', wraps=source._stream._read_bytes) as read:
                for _ in range(200):
                    result = getattr(source, operation)(*(() if operation == 'read_line' else ('|',)))
                    self.assertEqual(result if operation == 'read_line' else result._data.decode(), 'x' * 79)
            self.assertLessEqual(max(call.args[0] for call in read.call_args_list), api._SCAN_BLOCK + 1)
            self.assertLessEqual(sum(call.args[0] for call in read.call_args_list), 200 * (api._SCAN_BLOCK + 1) + 3)

    def test_scan_boundaries_longest_markers_and_no_match(self):
        for start in (api._SCAN_BLOCK - 1, api._SCAN_BLOCK, api._SCAN_BLOCK + 1):
            source = reader(b'a' * start + b'::tail')
            result = source.read_to(array(':', '::'))
            self.assertEqual((result._data, result._marker), (b'a' * start, 1))
            self.assertEqual(source.read_chars(), 'tail')
        long = b'Z' * (api._SCAN_BLOCK + 7)
        source = reader(b'a' * 255 + long + b'tail')
        self.assertEqual(source.read_to(Buffer.from_bytes(long))._data, b'a' * 255)
        self.assertEqual(source.read_chars(), 'tail')
        self.assertEqual(reader(b'a' * 1000).read_to('!')._data, b'a' * 1000)

    def test_utf16_false_delimiters_and_real_aligned_delimiters(self):
        for codec, text in (('utf-16-le', '\u0a41\u0100'), ('utf-16-be', '\u0100\u0a41')):
            for suffix in ('', '\nend'):
                source = Reader(Binary.from_bytes((text + suffix).encode(codec)), codec)
                self.assertEqual(source.read_line(), text)
                self.assertEqual(source.read_line(), 'end' if suffix else '')
            # General binary markers deliberately retain byte-level matching.
            source = Reader(Binary.from_bytes(text.encode(codec)), codec)
            self.assertEqual(source.read_to(Buffer.from_bytes('\n'.encode(codec)))._data, text.encode(codec)[:1])

    def test_utf16_bom_custom_delimiter_and_block_boundary(self):
        for codec, bom in (('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff')):
            for count in (127, 128, 129):
                text = 'x' * count + '😀'
                source = Reader(Binary.from_bytes(bom + (text + '<>tail').encode(codec)), 'UTF-8')
                self.assertEqual(source.read_line(splitter='<>'), text)
                self.assertEqual(source.source_stream().current_position(), len(bom + (text + '<>').encode(codec)))
                self.assertEqual(source.read_chars(4, codec), 'tail')
            source = Reader(Binary.from_bytes(('x' * 127 + '\r\ntail').encode(codec)), codec)
            self.assertEqual(source.read_line(), 'x' * 127)
            self.assertEqual(source.read_chars(), 'tail')

    def test_decode_failure_zero_count_and_surrogate_boundary_preserve_contract(self):
        for codec, bom in (('utf-8', b'\xef\xbb\xbf'), ('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff')):
            source = Reader(Binary.from_bytes(bom + '😀x'.encode(codec)), codec)
            self.assertEqual(source.read_chars(0), '')
            self.assertEqual(source.source_stream().current_position(), len(bom))
            self.assertEqual(source.read_chars(1), '\ud83d')
            self.assertEqual(source.read_chars(1), 'x')
        for data, codec in ((b'\xff', 'utf-8'), (b'\xff\xfe\x00', 'utf-16-le'), (b'\xfe\xff\xd8\x00', 'utf-16-be')):
            for method in ('read_chars', 'read_line'):
                source = Reader(Binary.from_bytes(data), codec)
                with self.assertRaises(UnicodeDecodeError): getattr(source, method)()
                self.assertEqual(source.source_stream().current_position(), 0)
                self.assertFalse(source.get_member('ReadCompleted'))

    def test_shared_mutation_and_alias_cursor_do_not_use_stale_lookahead(self):
        buffer = Buffer.from_bytes(b'a\nb\nc')
        stream = Memory(buffer); source = Reader(stream); alias = source.source_stream()
        self.assertEqual(source.read_line(), 'a')
        self.assertEqual(alias.current_position(), 2)
        buffer.set(2, ord('z'))
        self.assertEqual(source.read_line(), 'z')
        self.assertEqual(alias._read_bytes(1), b'c')
        self.assertEqual(source.read_line(), '')
        alias.close()
        with self.assertRaises(ValueError): source.read_chars(1)

    def test_large_marker_list_and_scan_do_not_refuse_an_early_match(self):
        prefix = b'x'*5000
        source = reader(prefix + b'!'*4097 + b'z'*(1024*1024))
        result=source.read_to(['?']*64 + ['!'*4097])
        self.assertEqual(result._data, prefix)
        self.assertEqual(result._marker, 64)
        self.assertEqual(source.source_stream().current_position(), len(prefix)+4097)


if __name__=='__main__': unittest.main()
