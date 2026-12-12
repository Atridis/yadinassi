"""Direct canonical stream constructors on scratch files and memory."""
import tempfile
import unittest
from pathlib import Path

from yadinassi import BSLError, Interpreter


class DirectStreamConstructorTests(unittest.TestCase):
    def test_bound_stream_enum_namespaces_are_readonly_on_both_routes(self):
        from yadinassi.streams.binary_streams import BSLByteOrder, BSLFileAccess, BSLFileOpenMode, BSLPositionInStream
        from yadinassi.streams.data_hashing import BSLHashFunction
        from yadinassi.http.http_client import BSLByteOrderMarkUse

        vm = Interpreter()
        self.addCleanup(vm.close)
        for source, value in (
                ('ПорядокБайтов.LittleEndian', BSLByteOrder.LITTLE),
                ('FileOpenMode.Открыть', BSLFileOpenMode.OPEN),
                ('ДоступКФайлу.Чтение', BSLFileAccess.READ),
                ('ПозицияВПотоке.Начало', BSLPositionInStream.BEGIN),
                ('ХешФункция.SHA256', BSLHashFunction.SHA256),
                ('ИспользованиеByteOrderMark.Использовать', BSLByteOrderMarkUse.USE)):
            with self.subTest(source=source):
                self.assertIs(vm.execute(source), value)
                self.assertIs(vm.execute_prepared(vm.prepare(source)), value)
                with self.assertRaises(BSLError):
                    vm.execute(source + ' = 1;')

    def test_file_stream_and_data_constructor_share_existing_handle(self):
        vm=Interpreter()
        self.addCleanup(vm.close)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'run.bin'
            vm.variables['p']=str(path)
            vm.execute('''S=New FileStream(P,FileOpenMode.Create,FileAccess.ReadAndWrite);
W=Новый ЗаписьДанных(S,,ByteOrder.BigEndian); W.WriteInt16(258); W.Close();
S.Seek(0,PositionInStream.Begin); R=New DataReader(S,,ПорядокБайтов.BigEndian);
Out=R.ReadInt16(); R.Close(); S.Close();''')
            self.assertEqual(vm.variables['out'],258)
            self.assertEqual(path.read_bytes(),b'\x01\x02')

    def test_missing_source_does_not_evaluate_later_actuals(self):
        events=[]
        vm=Interpreter(output=events.append)
        self.addCleanup(vm.close)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'not-opened.txt'
            vm.variables['p']=str(path)
            vm.execute('''Function Actual()
    Message("evaluated"); Return P;
EndFunction
R=Новый ЧтениеТекста;''')
            for source in ('W=New DataWriter(,Actual());','R.Open(,Actual());'):
                with self.subTest(source=source), self.assertRaises(BSLError):
                    vm.execute(source)
            self.assertEqual(events,[])
            self.assertFalse(path.exists())

    def test_static_stream_families_construct_real_classes_in_both_profiles(self):
        from yadinassi.streams.binary_streams import BSLFileStream, BSLMemoryStream
        from yadinassi.streams.data_io import BSLDataReader, BSLDataWriter
        from yadinassi.streams.file_io import BSLBinaryData, BSLTextReader, BSLTextWriter

        program = '''Empty=New MemoryStream;
        TW=New TextWriter(TextPath); TW.Write("test"); TW.Close();
        TR=Новый ЧтениеТекста(TextPath); TextResult=TR.Read(); TR.Close();
        F=New FileStream(DataPath,FileOpenMode.Create,FileAccess.ReadAndWrite);
        DW=Новый ЗаписьДанных(F,,ByteOrder.BigEndian); DW.WriteInt16(258); DW.Close();
        F.Seek(0,PositionInStream.Begin); DR=New DataReader(F,,ByteOrder.BigEndian);
        NumberResult=DR.ReadInt16(); DR.Close(); F.Close();
        Bytes=New BinaryData(DataPath); ByteCount=Bytes.Size(); Empty.Close();'''
        classes = dict(empty=BSLMemoryStream, tw=BSLTextWriter, tr=BSLTextReader,
                       f=BSLFileStream, dw=BSLDataWriter, dr=BSLDataReader, bytes=BSLBinaryData)
        for extensions in (False, True):
            with self.subTest(extensions=extensions), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                vm = Interpreter(allow_extensions=extensions)
                try:
                    vm.variables.update(textpath=str(root/'text.txt'), datapath=str(root/'data.bin'))
                    plan = vm.prepare(program)
                    generated = plan._plan.generated_source
                    self.assertNotIn('bind_registered_constructor', generated)
                    self.assertNotIn('resolve_service', generated)
                    for name, cls in classes.items():
                        self.assertIn(f'{name} = _New_{cls.__name__}(', generated)
                    vm.execute_prepared(plan)
                    self.assertEqual((vm.variables['textresult'], vm.variables['numberresult'],
                                      vm.variables['bytecount']), ('test', 258, 2))
                    self.assertEqual((root/'data.bin').read_bytes(), b'\x01\x02')
                    for name, cls in classes.items():
                        self.assertIs(type(vm.variables[name]), cls)
                finally:
                    vm.close()

    def test_constructor_binding_is_checked_after_filename_expression(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'existing.txt'
            path.write_bytes(b'keep')
            vm = Interpreter(allow_extensions=True)
            self.addCleanup(vm.close)

            def filename():
                vm.types.pop('textwriter')
                return str(path)

            vm.register_function('Filename', filename)
            plan = vm.prepare('W=New TextWriter(Filename());')
            self.assertIn('w = _New_BSLTextWriter(', plan._plan.generated_source)
            with self.assertRaises(BoundaryViolation):
                vm.execute_prepared(plan)
            self.assertEqual(path.read_bytes(), b'keep')
            self.assertNotIn('w', vm.variables)

    def test_binary_data_checks_zip_allocator_after_filename_expression(self):
        from unittest.mock import patch
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.streams.file_io import BSLBinaryData

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        attempts = []
        def filename():
            obsolete = patch.object(BSLBinaryData, '__init__',
                                    lambda *args, **kwargs: attempts.append(1))
            obsolete.start()
            self.addCleanup(obsolete.stop)
            return 'not-opened'
        vm.register_function('Filename', filename)
        plan = vm.prepare('B=New BinaryData(Filename());')
        self.assertIn('b = _New_BSLBinaryData(', plan._plan.generated_source)
        with self.assertRaises(BoundaryViolation):
            vm.execute_prepared(plan)
        self.assertEqual(attempts, [])
        self.assertNotIn('b', vm.variables)
