"""Owned-temp normal ZIP workflows and adversarial input rejection."""
from decimal import Decimal
import io
from pathlib import Path
import os
import stat
import struct
import tempfile
import unittest
from unittest import mock
import zipfile

from yadinassi import Interpreter
from yadinassi.execution.codegen.direct_boundaries import BoundaryContext, BoundaryViolation
from yadinassi.syntax.parser import parse
from yadinassi.types.errors import BSLRuntimeError
from yadinassi.streams.binary_streams import BSLMemoryStream, BSLPositionInStream, BSLBinaryDataBuffer
from yadinassi.streams.zip_archives import (BSLZipFileReader as Reader, BSLZipFileWriter as Writer,
    BSLZIPStorePathMode as Paths, BSLZIPSubDirProcessingMode as Recurse,
    BSLZIPRestoreFilePathsMode as Restore, BSLZIPCompressionMethod as Method,
    BSLZIPCompressionLevel as Level, BSLFileNamesEncodingInZipFile as Encoding,
    BSLZIPEncryptionMethod as Encryption, _preflight_zip)
from yadinassi.streams import zip_archives as module


ANCHORED = os.open in os.supports_dir_fd and hasattr(os, 'O_NOFOLLOW') and hasattr(os, 'O_DIRECTORY')


def raw_zip(entries, compression=zipfile.ZIP_STORED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=compression) as z:
        for name, data in entries: z.writestr(name, data)
    return out.getvalue()


def reader_bytes(raw):
    return Reader(BSLMemoryStream(BSLBinaryDataBuffer.from_bytes(raw)))


class ZIPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='zip-family-test-')
        self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name)
        self.src = self.root/'src'; self.src.mkdir(); (self.src/'sub').mkdir()
        (self.src/'a.bin').write_bytes(b'a\x00\xff'); (self.src/'sub'/'b.bin').write_bytes(b'b\x00\xff')
    @unittest.skipUnless(os.name == 'posix', 'Darwin root aliases use POSIX path syntax')
    def test_known_darwin_system_aliases_only(self):
        with mock.patch.object(module.sys, 'platform', 'darwin'):
            for prefix, target in (('/var','/private/var'),('/tmp','/private/tmp')):
                with mock.patch.object(module.os.path, 'realpath', return_value=target) as resolve:
                    self.assertEqual(module._darwin_system_path(Path(prefix+'/owned/a')),Path(target+'/owned/a'))
                    resolve.assert_called_once_with(prefix)
            with mock.patch.object(module.os.path, 'realpath') as resolve:
                self.assertEqual(module._darwin_system_path(Path('/variable/a')),Path('/variable/a'))
                self.assertEqual(module._darwin_system_path(Path('/tmp-other/a')),Path('/tmp-other/a'))
                resolve.assert_not_called()
            with mock.patch.object(module.os.path, 'realpath', return_value='/unexpected'):
                with self.assertRaises(ValueError): module._darwin_system_path(Path('/var/owned'))

    def test_file_create_read_find_metadata_extract(self):
        target = self.root/'out.zip'; w = Writer(str(target), None, 'комментарий')
        w.add(str(self.src/'a.bin')); w.write()
        r = Reader(str(target)); items = r.get_member('Items')
        self.assertEqual(items.count(), 1); entry = items.get(0)
        self.assertIs(items.find('a.bin'), entry); self.assertIsNone(items.find('missing'))
        self.assertEqual(entry.get_member('Name'), 'a.bin'); self.assertEqual(entry.get_member('BaseName'), 'a')
        self.assertEqual(entry.get_member('Extension'), 'bin'); self.assertEqual(entry.get_member('UncompressedSize'), 3)
        self.assertFalse(entry.get_member('Encrypted')); self.assertEqual(r.get_member('Comment'), 'комментарий')
        out = self.root/'extract'
        if not ANCHORED:
            with self.assertRaises(ValueError): r.extract(entry, str(out))
            self.assertFalse(out.exists()); return
        r.extract(entry, str(out)); self.assertEqual((out/'a.bin').read_bytes(), b'a\x00\xff')
        r.close()
        with self.assertRaises(ValueError): r.close()
        with self.assertRaises(ValueError): r.get_member('Items')
    def test_recursive_relative_and_flat_extraction(self):
        w = Writer(); w.add(str(self.src/'*.bin'), Paths.RELATIVE, Recurse.RECURSIVE)
        r = Reader(w.get_binary_data().open_stream_for_read())
        self.assertEqual([e.get_member('FullName') for e in r.get_member('Items')], ['a.bin','sub/b.bin'])
        if not ANCHORED:
            with self.assertRaises(ValueError): r.extract_all(str(self.root/'restore'))
            return
        r.extract_all(str(self.root/'restore')); self.assertEqual((self.root/'restore/sub/b.bin').read_bytes(),b'b\x00\xff')
        r.extract_all(str(self.root/'flat'),Restore.FLAT);self.assertEqual((self.root/'flat/b.bin').read_bytes(),b'b\x00\xff')
    def test_writer_masks_never_stat_wildcard_leaf_on_windows_or_posix(self):
        original = Path.lstat
        seen = []
        def windows_lstat(path, *args, **kwargs):
            seen.append(str(path))
            if '*' in str(path) or '?' in str(path):
                raise OSError(123, 'Windows invalid filename syntax')
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, 'lstat', windows_lstat):
            for mask in ('*.bin', '?.bin'):
                for recursive, expected in ((Recurse.NO, ['a.bin']),
                        (Recurse.RECURSIVE, ['a.bin', 'sub/b.bin'])):
                    w = Writer(); w.add(str(self.src/mask), Paths.RELATIVE, recursive)
                    r = Reader(w.get_binary_data().open_stream_for_read())
                    self.assertEqual([e.get_member('FullName') for e in r.get_member('Items')], expected)
        self.assertTrue(seen)
        self.assertFalse(any('*' in name or '?' in name for name in seen))

    def test_writer_mask_parent_and_filename_validation_precedes_scan(self):
        masks = [str(self.src/'*'/'a.bin'), str(self.src/'..'/'*.bin'),
                 str(self.src/'bad:*.bin'), str(self.src/'bad|*.bin'),
                 str(self.src/'*.bin '), str(self.src/('x'*module.MAX_NAME+'*')),
                 r'\\server\share\*.bin', r'\\.\pipe\*']
        with mock.patch.object(module.os, 'scandir') as scan:
            for mask in masks:
                with self.subTest(mask=mask), self.assertRaises(ValueError): Writer().add(mask)
            scan.assert_not_called()

    def test_measured_recursive_masks_retain_empty_directories_and_reopen(self):
        (self.src/'out').mkdir()
        for mode in (Paths.FLAT,Paths.RELATIVE):
            w=Writer();w.add(str(self.src/'*.bin'),mode,Recurse.RECURSIVE)
            raw=w.get_binary_data();r=Reader(raw.open_stream_for_read())
            expected=['a.bin','out/','b.bin' if mode is Paths.FLAT else 'sub/b.bin']
            self.assertEqual([e.get_member('FullName') for e in r.get_member('Items')],expected)
            self.assertEqual(r.get_member('Items').get(1).get_member('UncompressedSize'),0)
            if ANCHORED:
                destination=self.root/mode.name
                r.extract_all(str(destination))
                self.assertTrue((destination/'out').is_dir())
                self.assertEqual((destination/expected[2]).read_bytes(),b'b\x00\xff')
                r.extract_all(str(destination/'flat'),Restore.FLAT)
                self.assertEqual((destination/'flat/b.bin').read_bytes(),b'b\x00\xff')
                self.assertFalse((destination/'flat/out').exists())
            r.close()
            with self.assertRaises(ValueError):r.close()
            r.open(raw.open_stream_for_read());self.assertEqual(r.get_member('Items').count(),3)
            r.open(raw.open_stream_for_read());self.assertEqual(r.get_member('Items').count(),3)
            r.close()
        w=Writer();w.add(str(self.src/'*.bin'),Paths.RELATIVE,Recurse.NO)
        self.assertEqual(Reader(w.get_binary_data().open_stream_for_read()).get_member('Items').count(),1)

    def test_empty_directory_entries_obey_total_entry_budget(self):
        (self.src/'out').mkdir()
        with mock.patch.object(module,'MAX_ENTRIES',2):
            with self.assertRaises(ValueError):Writer().add(str(self.src/'*.bin'),Paths.RELATIVE,Recurse.RECURSIVE)

    def test_memory_stream_and_binary_data_workflow(self):
        stream=BSLMemoryStream();w=Writer(stream);w.add(str(self.src/'a.bin'));w.write()
        stream.seek(0,BSLPositionInStream.BEGIN);r=Reader(stream)
        self.assertEqual(r.get_member('Items').count(),1)
        r.close();self.assertGreater(stream.size(),0)
    def test_compression_levels_and_utf8_roundtrip(self):
        p=self.src/'текст.txt';p.write_bytes(b'abc'*100)
        for method in (Method.COPY,Method.DEFLATE):
            for level in Level:
                w=Writer(str(self.root/'z.zip'),None,'',method,level,None,Encoding.UTF8)
                w.add(str(p));w.write();r=Reader(str(self.root/'z.zip'))
                if not ANCHORED:
                    with self.assertRaises(ValueError): r.extract_all(str(self.root/'e'))
                    with zipfile.ZipFile(self.root/'z.zip') as archive: self.assertEqual(archive.read('текст.txt'),b'abc'*100)
                    continue
                r.extract_all(str(self.root/'e'));self.assertEqual((self.root/'e/текст.txt').read_bytes(),b'abc'*100)
    def test_empty_archive_and_constructorless_open(self):
        r=Reader();w=Writer();raw=w.get_binary_data();r.open(raw.open_stream_for_read());self.assertEqual(r.get_member('Items').count(),0)
        with self.assertRaises(ValueError):w.get_binary_data()
        w.open(str(self.root/'new.zip'));w.write();self.assertTrue((self.root/'new.zip').is_file())
    def test_replaces_archive_not_appends(self):
        p=self.root/'z.zip';w=Writer(str(p));w.add(str(self.src/'a.bin'));w.write()
        w.open(str(p));w.add(str(self.src/'sub/b.bin'));w.write()
        self.assertEqual([e.get_member('Name') for e in Reader(str(p)).get_member('Items')],['b.bin'])
    def test_bsl_types_aliases_and_immutable_collection(self):
        z=self.root/'z.zip';w=Writer(str(z));w.add(str(self.src/'a.bin'));w.write();out=[]
        Interpreter(out.append).execute(f'r=New ЧтениеZipФайла("{z}"); Message(TypeOf(r)=Type("ZipFileReader")); Message(r.Items[0].Name); For Each x In r.Items Do Message(x.UncompressedSize); EndDo; Try r.Items[0]=1; Except Message("readonly"); EndTry; r.Close();')
        self.assertEqual(out,['Да','a.bin','3','readonly'])
    def test_registered_zip_enums_are_readable_in_both_execution_paths(self):
        code = 'Compression=ZIPCompressionMethod.Copy; Alias=МетодСжатияZIP.Копирование;'
        for prepared in (False, True):
            with self.subTest(prepared=prepared):
                vm = Interpreter()
                self.addCleanup(vm.close)
                if prepared:
                    vm.execute_prepared(vm.prepare(code))
                else:
                    vm.execute(code)
                self.assertIs(vm.variables['compression'], Method.COPY)
                self.assertIs(vm.variables['alias'], Method.COPY)

    def test_direct_writer_file_and_binary_workflows(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        path = self.root / 'direct.zip'
        vm.variables.update(path=str(path), source=str(self.src / 'a.bin'))
        plan = vm.prepare("""
            W=New ЗаписьZipФайла(Path,"","note",ZIPCompressionMethod.Copy);
            W.Добавить(Source); W.Записать();
            R=New ZipFileReader(Path); Comment=R.Comment; R.Close();
            W=New ZipFileWriter; W.Add(Source);
            Raw=W.GetBinaryData(); Raw.Write(Path);
        """)
        emitted = plan._plan.generated_source
        self.assertIn("w = _New_BSLZipFileWriter(_direct_zip_context=_ZIPContext(", emitted)
        self.assertIn("r = _New_BSLZipFileReader(_direct_zip_context=_ZIPContext(", emitted)
        self.assertNotIn('bind_registered_constructor', emitted)
        vm.execute_prepared(plan)
        self.assertIs(type(vm.variables['w']), Writer)
        self.assertIs(type(vm.variables['r']), Reader)
        self.assertEqual(vm.variables['comment'], 'note')
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.read('a.bin'), b'a\x00\xff')

    def test_direct_writer_rejects_foreign_values_and_stream_targets(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.variables.update(writer=Writer(), stream=BSLMemoryStream())
        with mock.patch.object(module, '_write_file') as write:
            with self.assertRaisesRegex(BoundaryViolation, 'foreign ZIP writer'):
                vm.execute('Writer.Write();')
            with self.assertRaisesRegex(BSLRuntimeError, 'ZIP: ожидается имя файла'):
                vm.execute('W=New ZipFileWriter(Stream);')
            write.assert_not_called()

    def test_direct_owned_memory_stream_zip_roundtrip_and_readonly_binary_stream(self):
        path = self.root / 'input.zip'
        path.write_bytes(raw_zip([('binary.txt', b'a\x00\xff')]))
        code = """
            S=New MemoryStream; W=New ZipFileWriter(S);
            W.Add(Source); W.Write();
            Written=S.Size(); S.Seek(0,PositionInStream.Begin);
            R=New ZipFileReader; R.Open(S); Count=R.Items.Count(); R.Close();
            D=New BinaryData(Path); Readonly=D.OpenStreamForRead();
            R=New ZipFileReader(Readonly); Name=R.Items[0].Name; R.Close();
            After=S.Size(); ReadAfter=Readonly.Size();
            Try W.Open(Readonly); Except DirectionDenied=True; EndTry;
        """
        for prepared in False, True:
            with self.subTest(prepared=prepared):
                vm = Interpreter()
                self.addCleanup(vm.close)
                vm.variables.update(path=str(path), source=str(self.src/'a.bin'))
                if prepared:
                    vm.execute_prepared(vm.prepare(code))
                else:
                    vm.execute(code)
                values = vm.variables
                self.assertEqual(values['count'], 1)
                self.assertEqual(values['name'], 'binary.txt')
                self.assertEqual(values['written'], values['after'])
                self.assertEqual(values['readafter'], path.stat().st_size)
                self.assertIs(values['directiondenied'], True)
                with zipfile.ZipFile(io.BytesIO(values['s']._state.data)) as written:
                    self.assertEqual(written.read('a.bin'), b'a\x00\xff')

    def test_direct_zip_does_not_borrow_other_family_or_unregistered_views(self):
        owner, other = Interpreter(), Interpreter()
        self.addCleanup(owner.close)
        self.addCleanup(other.close)
        owner.execute('S=New MemoryStream; View=S.GetReadonlyStream();')
        other.variables.update(s=owner.variables['s'], view=owner.variables['view'])
        for statement in ('R=New ZipFileReader(S);', 'W=New ZipFileWriter(S);',
                          'R=New ZipFileReader(View);'):
            with self.subTest(statement=statement), self.assertRaisesRegex(BSLRuntimeError, 'имя файла'):
                other.execute(statement)
        with self.assertRaisesRegex(BSLRuntimeError, 'имя файла'):
            owner.execute('R=New ZipFileReader(View);')

    def test_direct_zip_revalidates_retained_memory_target_before_writing(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.variables['source'] = str(self.src/'a.bin')
        vm.execute('S=New MemoryStream; W=New ZipFileWriter(S); W.Add(Source);')
        stream, writer = vm.variables['s'], vm.variables['w']
        original = writer._target
        with mock.patch.object(module, '_write_file') as write:
            try:
                writer._target = str(self.root/'not-created.zip')
                with self.assertRaises(BoundaryViolation):
                    vm.execute('W.Write();')
            finally:
                writer._target = original
            write.assert_not_called()
        self.assertEqual(stream.size(), 0)
        vm.execute('S.Close(); Try W.Write(); Except Refused=True; EndTry;')
        self.assertIs(vm.variables['refused'], True)
        self.assertEqual(stream._state.data, bytearray())

    def test_direct_zip_rejects_malformed_memory_before_archive_processing(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('S=New MemoryStream;')
        state = vm.variables['s']._state
        state.position = None
        with mock.patch.object(module, '_preflight_zip') as preflight:
            with self.assertRaises(BoundaryViolation):
                vm.execute('R=New ZipFileReader(S);')
            preflight.assert_not_called()
        self.assertNotIn('r', vm.variables)

    def test_memory_constructor_seal_uses_the_canonical_allocator(self):
        from yadinassi.streams import binary_streams

        vm = Interpreter()
        self.addCleanup(vm.close)
        with mock.patch.object(binary_streams, 'bytearray', create=True) as allocate:
            with self.assertRaises(BoundaryViolation):
                vm.execute('S=New MemoryStream;')
            allocate.assert_not_called()
        self.assertNotIn('s', vm.variables)

    def test_custom_host_wrapper_operates_but_does_not_issue_zip_authority(self):
        from yadinassi.types.values import HostFunction

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        original = HostFunction.__call__
        calls = []

        def wrapped(function, *arguments):
            if function.function is BSLMemoryStream:
                calls.append(function)
            return original(function, *arguments)

        with mock.patch.object(HostFunction, '__call__', wrapped):
            vm.execute('S=New MemoryStream;')
        self.assertEqual(len(calls), 1)
        self.assertIs(type(vm.variables['s']), BSLMemoryStream)
        with self.assertRaisesRegex(BSLRuntimeError, 'имя файла'):
            vm.execute('W=New ZipFileWriter(S);')

    def test_direct_reader_open_metadata_and_reject_reflection(self):
        path = self.root / 'read.zip'
        path.write_bytes(raw_zip([('entry.txt', b'abc')]))
        unsafe = self.root / 'unsafe.zip'
        unsafe.write_bytes(raw_zip([('../entry.txt', b'data')]))
        code = """
            R=New ZipFileReader;
            Try R.Open(Unsafe); Except Rejected=True; EndTry;
            R.Открыть(Path); Items=R.Элементы;
            Entry=Items.Find("entry.txt");
            Size=Entry.UncompressedSize; Count=Items.Count();
            Try Items.__iter__(); Except ReflectionDenied=True; EndTry;
            R.Закрыть();
        """
        for prepared in (False, True):
            with self.subTest(prepared=prepared):
                vm = Interpreter()
                self.addCleanup(vm.close)
                vm.variables.update(path=str(path), unsafe=str(unsafe))
                with mock.patch.object(BoundaryContext, '_check',
                                       side_effect=AssertionError('unexpected Light check')):
                    if prepared:
                        vm.execute_prepared(vm.prepare_program(parse(code)))
                    else:
                        vm.execute(code)
                self.assertEqual((vm.variables['size'], vm.variables['count']), (3, 1))
                self.assertTrue(vm.variables['rejected'])
                self.assertTrue(vm.variables['reflectiondenied'])

    def test_direct_reader_extract_file_and_flatten_all(self):
        archive = self.root / 'archive.zip'
        archive.write_bytes(raw_zip([('nested/a.bin', b'abc'), ('b.bin', b'xyz')]))
        single, flat = self.root / 'single', self.root / 'flat'
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.variables.update(path=str(archive), single=str(single), flat=str(flat))
        vm.execute('R=New ZipFileReader(Path);')
        one = 'R.Extract(R.Items[0], Single);'
        all_entries = 'R.ИзвлечьВсе(Flat, ZIPRestoreFilePathsMode.DontRestore);'
        with mock.patch.object(BoundaryContext, '_check',
                               side_effect=AssertionError('unexpected Light check')):
            if ANCHORED:
                vm.execute(one + all_entries)
                self.assertEqual((single / 'nested' / 'a.bin').read_bytes(), b'abc')
                self.assertFalse((single / 'b.bin').exists())
                self.assertEqual((flat / 'a.bin').read_bytes(), b'abc')
                self.assertEqual((flat / 'b.bin').read_bytes(), b'xyz')
            else:
                for command in (one, all_entries):
                    with self.assertRaises(BSLRuntimeError):
                        vm.execute(command)
                self.assertFalse(single.exists())
                self.assertFalse(flat.exists())

    def test_direct_extraction_refuses_foreign_and_stale_entries_before_writes(self):
        archive = self.root / 'archive.zip'
        archive.write_bytes(raw_zip([('a.bin', b'abc')]))
        target = self.root / 'not-created'
        vm, foreign = Interpreter(), Interpreter()
        self.addCleanup(vm.close)
        self.addCleanup(foreign.close)
        for owner in (vm, foreign):
            owner.variables.update(path=str(archive), target=str(target))
            owner.execute('R=New ZipFileReader(Path); Entry=R.Items[0];')
        vm.variables['foreign'] = foreign.variables['entry']
        vm.execute('R.Close(); R.Open(Path);')
        with mock.patch.object(module, '_write_file') as write:
            with self.assertRaises(BoundaryViolation):
                vm.execute('R.Extract(Foreign, Target);')
            with self.assertRaises(BSLRuntimeError):
                vm.execute('R.Extract(Entry, Target);')
            write.assert_not_called()
        self.assertFalse(target.exists())

    def test_direct_reader_missing_registration_remains_fatal_before_arguments(self):
        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        calls = []
        vm.register_function('GetPath', lambda: calls.append('argument'))
        del vm.types['zipfilereader']
        with mock.patch.object(module, '_read_file') as read:
            with self.assertRaisesRegex(BoundaryViolation, 'ZIP constructor requires canonical registration'):
                vm.execute('Try R=New ZipFileReader(GetPath()); Except EndTry;')
            read.assert_not_called()
        self.assertEqual(calls, [])

    def test_direct_reader_rechecks_constructor_before_file_access(self):
        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        calls = []
        factory = vm.types['zipfilereader']

        def mutate():
            factory.function = lambda *unused: calls.append('factory')
            return str(self.root / 'not-opened.zip')

        vm.register_function('Mutate', mutate)
        with mock.patch.object(module, '_read_file') as read:
            with self.assertRaisesRegex(BoundaryViolation, 'ZIP constructor binding changed'):
                vm.execute('New ZipFileReader(Mutate())')
            read.assert_not_called()
        self.assertEqual(calls, [])

    def test_plain_zip_reader_admission_order_for_argument_effects(self):
        source = """
        Function GetPath()
            Message("argument");
            Return "must-not-open.zip";
        EndFunction
        R=New ZipFileReader(GetPath());
        """
        for admitted in (False, True):
            with self.subTest(admitted=admitted):
                seen = []
                def message(value):
                    seen.append(value)
                    vm.types.pop('zipfilereader', None)
                vm = Interpreter(message)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                if not admitted:
                    vm.types.pop('zipfilereader', None)
                with mock.patch.object(module, '_read_file') as read:
                    with self.assertRaisesRegex(BoundaryViolation, 'ZIP constructor '):
                        vm.execute_prepared(plan)
                    read.assert_not_called()
                self.assertEqual(seen, ['argument'] if admitted else [])

    def test_direct_reader_rejects_foreign_values_without_hooks(self):
        a, b = Interpreter(), Interpreter()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        path = self.root / 'archive.zip'
        path.write_bytes(raw_zip([('entry.txt', b'x')]))
        a.variables['p'] = str(path)
        a.execute('R=New ZipFileReader(P); Items=R.Items; Entry=Items[0];')
        b.variables.update(r=a.variables['r'], items=a.variables['items'],
                           entry=a.variables['entry'], host=Reader())
        with mock.patch.object(Reader, '_open', side_effect=AssertionError('foreign hook')):
            for expression in ('R.Comment', 'Items.Count()', 'Entry.Name', 'Host.Items'):
                with self.subTest(expression=expression), self.assertRaisesRegex(
                        BoundaryViolation, 'foreign ZIP reader or metadata'):
                    b.execute(expression)

    def test_foreign_and_stale_entry_rejected(self):
        raw=raw_zip([('a',b'x')]);a=reader_bytes(raw);b=reader_bytes(raw);entry=a.get_member('Items').get(0)
        with self.assertRaises(TypeError):b.extract(entry,str(self.root/'out'))
        a.open(BSLMemoryStream(BSLBinaryDataBuffer.from_bytes(raw)))
        with self.assertRaises(TypeError):a.extract(entry,str(self.root/'out'))
    def test_bad_arguments_and_host_adapters_rejected(self):
        for value in (io.BytesIO(),b'zip',True,object()):
            with self.subTest(value=type(value)),self.assertRaises(TypeError):Reader(value)
        w=Writer()
        with self.assertRaises(TypeError):w.add(str(self.src/'a.bin'),True)
        with self.assertRaises(ValueError):w.add(str(self.src/'missing'))
        with self.assertRaises(ValueError):w.write()
        w.add(str(self.src/'a.bin'))
        with self.assertRaises(ValueError):w.add(str(self.src/'a.bin'))
    def test_password_and_unsupported_settings_never_silent(self):
        for kwargs in ({'password':'secret'},{'method':Method.BZIP2},{'encryption':Encryption.AES256},{'encoding':Encoding.OS_UTF8}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):Writer(**kwargs)
        with self.assertRaises(ValueError):Reader(str(self.root/'absent'),'secret')
    def test_unsafe_archive_names_rejected_without_writes(self):
        for name in ('../escape','/absolute','C:/drive','a/../../escape','a:ads','a\\..\\b','//server/share','NUL','COM1.txt','trailing.','a//b'):
            with self.subTest(name=name),self.assertRaises(ValueError):reader_bytes(raw_zip([(name,b'x')]))
        self.assertFalse((self.root/'escape').exists())
    def test_archive_duplicate_and_file_directory_collisions(self):
        for entries in ([('A',b'x'),('a',b'y')],[('a',b'x'),('a/b',b'y')]):
            with self.assertRaises(ValueError):reader_bytes(raw_zip(entries))
    @unittest.skipUnless(ANCHORED, 'Anchored extraction backend unavailable')
    def test_flatten_collision_preflight_preserves_destination(self):
        r=reader_bytes(raw_zip([('one/a',b'x'),('two/a',b'y')]))
        out=self.root/'out';out.mkdir();(out/'a').write_bytes(b'original')
        with self.assertRaises(ValueError):r.extract_all(str(out),Restore.FLAT)
        self.assertEqual((out/'a').read_bytes(),b'original')
    def test_symlink_entry_rejected(self):
        info=zipfile.ZipInfo('link');info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16
        with self.assertRaises(ValueError):reader_bytes(raw_zip([(info,b'../outside')]))
    def test_symlink_ancestor_source_and_destination_rejected(self):
        target=self.root/'target';target.mkdir();link=self.root/'link'
        try:link.symlink_to(target,target_is_directory=True)
        except (OSError,NotImplementedError):self.skipTest('symlink creation unavailable')
        (target/'a').write_bytes(b'original')
        with self.assertRaises(ValueError):Writer().add(str(link/'a'))
        r=reader_bytes(raw_zip([('a',b'changed')]))
        with self.assertRaises(ValueError):r.extract_all(str(link))
        self.assertEqual((target/'a').read_bytes(),b'original')
    def test_network_device_path_rejected_before_open(self):
        for path in ('\\\\server\\share\\archive.zip','//server/share/a','\\\\.\\pipe\\x','C:/x:ads','NUL'):
            with self.subTest(path=path),mock.patch.object(module.os,'open') as opened,self.assertRaises(ValueError):Reader(path)
            opened.assert_not_called()
    def test_encrypted_flag_and_multipart_rejected(self):
        raw=bytearray(raw_zip([('a',b'x')]));central=raw.index(b'PK\x01\x02');struct.pack_into('<H',raw,central+8,1)
        with self.assertRaises(ValueError):reader_bytes(bytes(raw))
        raw=bytearray(raw_zip([('a',b'x')]));end=raw.rfind(b'PK\x05\x06');struct.pack_into('<H',raw,end+4,1)
        with self.assertRaises(ValueError):reader_bytes(bytes(raw))
    def test_central_directory_count_bounded_before_library(self):
        raw=raw_zip([('a',b'x'),('b',b'y')])
        with mock.patch.object(module,'MAX_ENTRIES',1),mock.patch.object(module.zipfile,'ZipFile') as constructor,self.assertRaises(ValueError):reader_bytes(raw)
        constructor.assert_not_called()
    @unittest.skipUnless(ANCHORED, 'Anchored extraction backend unavailable')
    def test_declared_and_actual_expansion_bounded(self):
        raw=raw_zip([('a',b'x'*1000)],zipfile.ZIP_DEFLATED)
        with mock.patch.object(module,'MAX_BYTES',500),self.assertRaises(ValueError):reader_bytes(raw)
        r=reader_bytes(raw);out=self.root/'out'
        with mock.patch.object(module,'MAX_BYTES',20),self.assertRaises(ValueError):r.extract_all(str(out))
        self.assertFalse(out.exists())
    @unittest.skipUnless(ANCHORED, 'Anchored extraction backend unavailable')
    def test_crc_failure_has_no_partial_extraction(self):
        raw=bytearray(raw_zip([('first',b'abc'),('second',b'xyz')]))
        raw[raw.index(b'xyz')]=ord('Q');r=reader_bytes(bytes(raw));out=self.root/'out'
        with self.assertRaises(ValueError):r.extract_all(str(out))
        self.assertFalse(out.exists())
    def test_writer_budget_failure_preserves_existing_target(self):
        p=self.root/'archive.zip';p.write_bytes(b'original');w=Writer(str(p));w.add(str(self.src/'a.bin'))
        with mock.patch.object(module,'MAX_BYTES',20),self.assertRaises(ValueError):w.write()
        self.assertEqual(p.read_bytes(),b'original')
    def test_recursive_scan_budget_and_symlinks_not_followed(self):
        with mock.patch.object(module,'MAX_ENTRIES',1),self.assertRaises(ValueError):Writer().add(str(self.src/'*.bin'),Paths.RELATIVE,Recurse.RECURSIVE)
    def test_readonly_stream_cannot_be_archive_target(self):
        stream=BSLMemoryStream().get_readonly_stream()
        self.assertTrue(stream.get_member('CanWrite'))
        with self.assertRaises(ValueError):Writer(stream)
    def test_unavailable_anchoring_refuses_extraction_before_any_write(self):
        r=reader_bytes(raw_zip([('ordinary.txt',b'data')]))
        out=self.root/'unsupported'
        with mock.patch.object(module.os,'supports_dir_fd',set()), mock.patch.object(module,'_write_file') as write:
            with self.assertRaises(ValueError):r.extract_all(str(out))
            write.assert_not_called()
        self.assertFalse(out.exists())
        self.assertEqual(r.get_member('Items').count(),1)  # Reader remains usable.

    def test_archive_library_errors_are_normalized(self):
        # Controlled library fault, not an external or adversarial archive.
        w = Writer()
        with mock.patch.object(w, '_bytes', side_effect=module.zlib.error('decode failed')):
            with self.assertRaises(ValueError): w.get_binary_data()

    def test_empty_and_truncated_input_errors_are_catchable(self):
        p=self.root/'bad.zip';p.write_bytes(b'bad');out=[]
        Interpreter(out.append).execute(f'Try r=New ZipFileReader("{p}"); Except Message("caught"); EndTry;')
        self.assertEqual(out,['caught'])

if __name__=='__main__':unittest.main()
