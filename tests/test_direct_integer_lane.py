"""Closed dynamic numbers are native internally and Decimal at public edges."""
import ast
from decimal import Decimal as D, localcontext
import unittest
from yadinassi import Interpreter, BSLError
from yadinassi.syntax.parser import parse

class IntegerLaneTests(unittest.TestCase):
    def run_source(self, text):
        vm=Interpreter();self.addCleanup(vm.close)
        plan=vm.prepare(text)
        result=vm.execute_prepared(plan)
        return vm,plan,result

    def test_closed_sum_native_loop_and_decimal_publication(self):
        vm,plan,result=self.run_source('S=0; For i=1 To 100 Do S=S+i*i; EndDo; S;')
        self.assertEqual(result,D(338350));self.assertIs(type(result),D)
        self.assertEqual(vm.variables,{'s':D(338350),'i':D(101)})
        self.assertTrue(all(type(v) is D for v in vm.variables.values()))
        tree=ast.parse(plan._plan.generated_source)
        loop=next(n for n in ast.walk(tree) if isinstance(n,(ast.For,ast.While)))
        self.assertFalse(any(isinstance(node, ast.Call) for node in ast.walk(loop)))

    def test_unary_and_subtraction_and_repeat(self):
        vm,plan,result=self.run_source('S=100; For i=1 To 3 Do S=S-i*2; EndDo; R=-S+5; R;')
        self.assertEqual(result,D(-83))
        self.assertEqual(vm.execute_prepared(plan),D(-83))

    def test_integer_intermediates_are_unbounded(self):
        vm,_,_=self.run_source('S=99999999999999999999999999999999999999; S=S+2;')
        self.assertEqual(vm.variables['s'],D('100000000000000000000000000000000000001'))

    def test_fraction_mixed_and_division_stay_decimal(self):
        cases=(('S=0.1; For i=1 To 10 Do S=S+i; EndDo;',D('55.1')),
               ('S=1; S=S/8;',D('.125')),
               ('S=1.25; S=S*2;',D('2.50')))
        for text,expected in cases:
            vm,_,_=self.run_source(text)
            self.assertEqual(vm.variables['s'],expected);self.assertIs(type(vm.variables['s']),D)

    def test_division_zero_partial_state(self):
        vm=Interpreter();self.addCleanup(vm.close)
        with self.assertRaisesRegex(Exception,'Деление на ноль'):
            vm.execute('S=5; X=1/0; After=1;')
        self.assertEqual(vm.variables,{'s':D(5)})

    def test_host_boundary_observes_decimal(self):
        vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close);seen=[]
        vm.register_function('Observe',lambda x:seen.append(type(x)))
        vm.execute('S=0; For i=1 To 10 Do S=S+i; EndDo; Observe(S);')
        self.assertEqual(seen,[D])

    def test_scale_and_signed_zero_stay_decimal(self):
        for tail,expected in (('S=1.0; S;',D('1.0')), ('S=-0; S;',D('-0'))):
            source='S=0; For i=1 To 2 Do S=S+i; EndDo; '+tail
            vm,_,result=self.run_source(source)
            self.assertEqual(result.as_tuple(),expected.as_tuple())
            self.assertEqual(vm.variables['s'].as_tuple(),expected.as_tuple())

    def test_interrupted_loop_publishes_decimal_partial_state(self):
        vm=Interpreter();self.addCleanup(vm.close)
        vm.variables['preserved']=D(42)
        plan=vm.prepare('S=0; For I=1 To 10 Do If I=3 Then Raise "interrupt integer loop"; EndIf; S=S+I; EndDo;')
        with self.assertRaisesRegex(Exception, 'interrupt integer loop'):
            vm.execute_prepared(plan)
        self.assertEqual((vm.variables['s'], vm.variables['i']), (D(3), D(3)))
        self.assertEqual(vm.variables['preserved'],D(42))
        self.assertTrue(all(type(value) is D for value in vm.variables.values()))

    def test_native_integer_context_divergence_is_explicit(self):
        from decimal import ROUND_FLOOR
        with localcontext() as ctx:
            ctx.rounding=ROUND_FLOOR;ctx.Emax=1
            _,plan,result=self.run_source('S=0; For i=1 To 10 Do S=S+i*i; EndDo; S;')
            self.assertEqual(result,D(385))
            self.assertNotIn('_integer_context_ok',plan._plan.generated_source)
        _,_,result=self.run_source('S=-1*0; S;')
        self.assertEqual(result.as_tuple(),D(0).as_tuple())

    def test_remainder_has_dividend_sign_and_decimal_errors(self):
        for source,expected in (('S=-7%3; S;',D(-1)),('S=7%-3; S;',D(1)),('S=-6%3; S;',D('-0')),('S=-7.5%3; S;',D('-1.5'))):
            _,_,result=self.run_source(source)
            self.assertEqual(result.as_tuple(),expected.as_tuple())
        vm=Interpreter();self.addCleanup(vm.close)
        with self.assertRaises(Exception):vm.execute('S=3; X=5%0; After=1;')
        self.assertEqual(vm.variables,{'s':D(3)})

    def test_native_builtin_result_feeds_integer_loop_and_preserves_public_type(self):
        vm=Interpreter();self.addCleanup(vm.close)
        vm.variables['s']='Я😀'
        plan=vm.prepare('R=0; For I=1 To 20 Do R=R+StrLen(S); EndDo; R;')
        self.assertEqual(vm.execute_prepared(plan),D(60))
        self.assertIs(type(vm.variables['r']),D)
        self.assertEqual(plan._plan.constants,())

    def test_whole_builtin_and_method_results_stay_int_until_publication(self):
        import sys

        source = """
        L=New ValueList; L.Add(1);
        T=New ValueTable; T.Add();
        W=New ValueTree; W.Rows.Add();
        TextSize=StrLen("Я😀")+StrLineCount("abc")+Find("abc","b")+StrFind("abc","b");
        TextCode=StrOccurrenceCount("abab","ab")+CharCode("A")+StrCompare("a","b");
        DatePart=Year(Date(2026,12,8))+WeekDay(Date(2026,12,8));
        Rows=L.Count()+T.Count()+W.Rows.Count();
        Fraction=1+0.5;
        """
        expected = {'textsize': 8, 'textcode': 66, 'datepart': 2028, 'rows': 3}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def observe(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update({key: result[key] for key in (*expected, 'fraction')})

                previous = sys.getprofile()
                sys.setprofile(observe)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D)
                    self.assertEqual(vm.variables[key], D(value))
                self.assertIs(type(observed['fraction']), D)
                self.assertEqual(observed['fraction'], D('1.5'))

    def test_builtin_numeric_text_input_preserves_bsl_formatting(self):
        for source, expected in (
            ('R=StrLen(1234); R;', D(5)),
            ('If True Then S=1234; EndIf; R=StrLen(S); R;', D(5)),
            ('R=Upper(1234); R;', '1\u00a0234'),
            ('StrLen("😀")%2;', D(0)),
            ('R=10+СтрЧислоСтрок("abc")+StrLineCount(""); R;', D(12)),
        ):
            with self.subTest(source=source):
                _,_,result=self.run_source(source)
                self.assertEqual(result,expected)
                self.assertIs(type(result),type(expected))
        # Exact integers supplied from Python represent the same BSL Number,
        # and presentation must not depend on how an operand reached the call.
        vm=Interpreter();self.addCleanup(vm.close);vm.variables['x']=1234
        self.assertEqual(vm.execute('R=StrLen(X); R;'),D(5))
        self.assertEqual(vm.execute('String(X)'), '1\u00a0234')

    def test_integer_presentation_matches_decimal_including_large_values(self):
        from yadinassi.types.values import to_string

        for value in (0, 7, -7, 999, -1000, 1000, 1000000001,
                      2**64-1, -(2**64-1), 2**64, -2**64, 10**100):
            with self.subTest(value=value):
                self.assertEqual(to_string(value), to_string(D(value)))
        value = 10**4096
        rendered = to_string(value)
        self.assertEqual(rendered, to_string(D(value)))
        self.assertEqual(rendered.replace('\u00a0', ''), '1' + '0' * 4096)

    def test_native_remainder_keeps_fractional_operands_and_large_quotient_error(self):
        from decimal import InvalidOperation
        from yadinassi.execution.direct.python_direct_numbers import remainder
        self.assertIs(type(remainder(7,2)),int)
        self.assertEqual(remainder(7,-2),1)
        self.assertEqual(remainder(-7,2),-1)
        self.assertEqual(remainder(-6,-2).as_tuple(),D('-0').as_tuple())
        self.assertEqual(remainder(D('7.5'),2),D('1.5'))
        with localcontext() as context:
            context.prec=38
            with self.assertRaises(InvalidOperation):
                remainder(10**39,1)
            with self.assertRaises(InvalidOperation):
                remainder(5,0)

    def test_boolean_and_fractional_counter(self):
        _,_,result=self.run_source('S=True; S;')
        self.assertIs(result,True)
        vm,_,result=self.run_source('S=0; For i=0.5 To 2.5 Do S=S+i; EndDo; S;')
        self.assertEqual(result,D('4.5'));self.assertEqual(vm.variables['i'],D('3.5'))

    def test_no_two_body_cost_for_one_off_or_nonarithmetic_loop(self):
        for source in ('S=1;', 'S=10*20+3; S;', 'For i=1 To 100 Do S=i; EndDo;'):
            vm,plan,_=self.run_source(source)
            self.assertNotIn('_integer_context_ok',plan._plan.generated_source)

    def test_table_raw_numbers_publish_through_public_access(self):
        from yadinassi.collections.plain_table_storage import RowStorage
        source='T=New ValueTable; T.Columns.Add("N"); For i=0 To 3 Do R=T.Add(); R.N=i*2; EndDo; S=0; For i=0 To 3 Do If T[i].N>=0 Then S=S+T[i]["N"]; EndIf; EndDo; S;'
        for mode in ('default','prepared'):
            vm=Interpreter(allow_extensions=True);self.addCleanup(vm.close)
            plan=vm.prepare(source)
            result=vm.execute_prepared(plan) if mode=='prepared' else vm.execute_program(parse(source))
            self.assertEqual(result,D(12));self.assertIs(type(result),D)
            table=vm.variables['t']
            self.assertIs(type(RowStorage.get_value(table.get(1),'N')),int)
            self.assertIs(type(table.get(1).get_member('N')),D)
            seen=[];vm.register_function('Observe',lambda value:seen.append(type(value)))
            vm.execute('Observe(T[1].N); Kind=TypeOf(T[1].N);')
            self.assertEqual(seen,[D])
            from yadinassi.types.values import BSLType
            self.assertIs(vm.variables['kind'],BSLType.NUMBER)

    def test_array_find_positions_stay_int_inside_bsl(self):
        import sys

        source = """
        A=New Array; A.Add(True); A.Add(1); A.Add("x");
        D=Date(2026,12,24); A.Add(D);
        U=New UUID("d2303a3a-5d52-4ce8-afa0-5f60ef30a100"); A.Add(U);
        M=New Map; A.Add(M); A.Add("x");
        F=New FixedArray(A);
        N=A.Find(1); S=A.Найти("x"); B=A.Find(True);
        DT=A.Find(D); ID=A.Find(U); Identity=A.Find(M);
        FN=F.Find(1); FS=F.Найти("x"); FB=F.Find(True);
        FD=F.Find(D); FID=F.Find(U); FIdentity=F.Find(M);
        Capture=A.Find; Saved=F.Find;
        CS=Capture("x"); CF=Saved("x"); CD=Saved(D); CI=Saved(M);
        Miss=F.Find("missing"); Count=F.Count();
        Fraction=FS+0.5;
        """
        expected = {'n': 1, 's': 2, 'b': 0, 'dt': 3, 'id': 4, 'identity': 5,
                    'fn': 1, 'fs': 2, 'fb': 0, 'fd': 3, 'fid': 4, 'fidentity': 5,
                    'cs': 2, 'cf': 2, 'cd': 3, 'ci': 5, 'count': 7}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    with self.subTest(key=key):
                        self.assertEqual(observed[key], value)
                        self.assertIs(type(observed[key]), int)
                        self.assertEqual(vm.variables[key], D(value))
                        self.assertIs(type(vm.variables[key]), D)
                self.assertIsNone(observed['miss'])
                self.assertIs(type(observed['fraction']), D)
                self.assertEqual(observed['fraction'], D('2.5'))
                self.assertIs(type(vm.variables['f'].find('x')), D)

    def test_declared_name_written_by_execute_is_public_number(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('Var R; Execute("R=1;");')
        self.assertEqual(vm.variables['r'], D(1))
        self.assertIs(type(vm.variables['r']), D)

    def test_array_public_numbers_and_single_body(self):
        vm,plan,_=self.run_source('A=New Array; For i=1 To 2 Do A.Add(i); EndDo;')
        for index, expected in enumerate((D(1), D(2))):
            value = vm.execute(f'A[{index}];')
            self.assertIs(type(value), D)
            self.assertEqual(value, expected)
        _,plan,_=self.run_source('S=0; For i=1 To 2 Do S=S+i; EndDo; S;')
        self.assertEqual(sum(isinstance(node,(ast.For,ast.While)) for node in ast.walk(ast.parse(plan._plan.generated_source))),1)

    def test_numeric_map_keeps_integer_storage_and_public_number_contract(self):
        vm,plan,result = self.run_source(
            'M=New Map; For I=0 To 300 Do M.Insert(I,I); EndDo; '
            'S=0; For I=0 To 300 Do S=S+M.Get(I); EndDo; S;')
        self.assertEqual(result,D(45150))
        self.assertIs(type(result),D)
        self.assertTrue(all(type(key) is int and type(value) is int
                            for key,value in dict.items(vm.variables['m'])))
        loops = [node for node in ast.walk(ast.parse(plan._plan.generated_source))
                 if isinstance(node,(ast.For,ast.While))]
        self.assertEqual(len(loops),2)
        from yadinassi.types.values import BSLType
        self.assertIs(vm.execute('TypeOf(M.Get(300))'),BSLType.NUMBER)
        self.assertIs(type(vm.execute('M[300]')),D)
        self.assertIs(type(vm.execute('For Each Entry In M Do K=Entry.Key; Break; EndDo; K;')),D)

    def test_native_for_reuses_counter_slot_with_existing_exit_semantics(self):
        for source, expected in (
                ('For I=1 To 8 Do If I=4 Then Break; EndIf; EndDo; I;',D(4)),
                ('For I=9 To 8 Do EndDo; I;',D(9)),
                ('For I=1 To 8 Do EndDo; I;',D(9))):
            with self.subTest(source=source):
                vm,plan,result = self.run_source(source)
                self.assertEqual(result,expected)
                self.assertIs(type(vm.variables['i']),D)

    def test_numeric_map_fractional_keys_and_values_remain_decimal(self):
        vm,_,result = self.run_source('M=New Map; M.Insert(1.25,2.50); M.Get(1.25);')
        key,value = next(iter(dict.items(vm.variables['m'])))
        self.assertEqual(key.as_tuple(),D('1.25').as_tuple())
        self.assertEqual(value.as_tuple(),D('2.50').as_tuple())
        self.assertEqual(result.as_tuple(),D('2.50').as_tuple())

    def test_stream_result_methods_keep_integers_until_publication(self):
        import sys

        source = """
        B=New BinaryDataBuffer(3);
        S=New MemoryStream(B);
        T=New MemoryStream;
        Size=S.Size();
        Pos=S.Seek(1,PositionInStream.Begin);
        Read=S.Read(B,0,1);
        P=S.CurrentPosition();
        Copied=S.CopyTo(T);
        Eof=S.Read(B,0,1);
        Fraction=Copied+0.5;
        """
        expected = {'size': 3, 'pos': 1, 'read': 1, 'p': 2, 'copied': 1, 'eof': 0}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D, key)
                self.assertIs(type(observed['fraction']), D)
                self.assertEqual(observed['fraction'], D('1.5'))
                stream = vm.variables['s']
                for value in (stream.size(), stream.current_position()):
                    self.assertIs(type(value), D)

    def test_list_index_and_tree_depth_keep_integers_until_publication(self):
        import sys

        source = """
        L=New ValueList;
        A=L.Add(1);
        Found=L.IndexOf(A);
        Other=New ValueList;
        Missing=Other.Индекс(A);
        T=New ValueTree;
        Root=T.Rows.Add();
        Child=Root.Rows.Add();
        Depth=Child.Уровень();
        """
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare(source)
        observed = {}

        def capture(frame, event, result):
            if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                observed.update(result)

        previous = sys.getprofile()
        sys.setprofile(capture)
        try:
            vm.execute_prepared(plan)
        finally:
            sys.setprofile(previous)
        for key, value in {'found': 0, 'missing': -1, 'depth': 1}.items():
            self.assertIs(type(observed[key]), int, key)
            self.assertEqual(observed[key], value)
            self.assertIs(type(vm.variables[key]), D, key)
        self.assertIs(type(vm.variables['l'].index_of(vm.variables['a'])), D)
        self.assertIs(type(vm.variables['child'].level()), D)

    def test_file_text_and_archive_counts_stay_int_in_bsl(self):
        from pathlib import Path
        import sys
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile

        source = """
        F=New File(P); B=New BinaryData(P); A=New ZIPFileReader(P);
        T=New TextDocument; T.SetText("alpha"+Chars.LF+"beta");
        FileSize=F.Size(); BinarySize=B.Size(); Lines=T.LineCount(); Entries=A.Items.Count();
        """
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'entries.zip'
            with ZipFile(path, 'w') as archive:
                archive.writestr('entry', 'data')
            expected = {'filesize': path.stat().st_size, 'binarysize': path.stat().st_size,
                        'lines': 2, 'entries': 1}
            for extensions in (False, True):
                with self.subTest(extensions=extensions):
                    vm = Interpreter(allow_extensions=extensions)
                    try:
                        vm.variables['p'] = str(path)
                        plan = vm.prepare(source)
                        observed = {}

                        def capture(frame, event, result):
                            if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                                observed.update(result)

                        previous = sys.getprofile()
                        sys.setprofile(capture)
                        try:
                            vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        for key, value in expected.items():
                            self.assertIs(type(observed[key]), int, key)
                            self.assertEqual(observed[key], value)
                            self.assertIs(type(vm.variables[key]), D)
                        for value in (vm.variables['f'].size(), vm.variables['b'].size(),
                                      vm.variables['t'].line_count(), vm.variables['a'].get_member('Items').count()):
                            self.assertIs(type(value), D)
                    finally:
                        vm.close()

    def test_xml_and_dom_counts_stay_int_in_bsl(self):
        import sys

        source = """
        R=New XMLReader; R.SetString("<r a='1' b='2'/>"); R.Read();
        AttributeCount=R.AttributeCount();
        R.SetString("<r a='1' b='2'><a/><b/></r>");
        Builder=New DOMBuilder; Doc=Builder.Read(R);
        Root=Doc.DocumentElement;
        Nodes=Root.ChildNodes.Count(); Attrs=Root.Attributes.Count();
        Elements=Doc.GetElementByTagName("*").Count();
        """
        expected = {'attributecount': 2, 'nodes': 2, 'attrs': 2, 'elements': 3}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D)
                self.assertIs(type(vm.variables['root'].get_member('ChildNodes').count()), D)
                self.assertIs(type(vm.variables['r'].attribute_count()), D)

    def test_binary_read_integers_use_native_values_in_bsl(self):
        import sys
        from yadinassi.streams.binary_streams import BSLPositionInStream

        source = """
        B=New BinaryDataBuffer(8);
        B.WriteInt64(0,18446744073709551615);
        First=B.Get(0); Small=B.ReadInt16(0); Medium=B.ReadInt32(0); Large=B.ReadInt64(0);
        S=New MemoryStream; W=New DataWriter(S,,ByteOrder.BigEndian);
        W.WriteByte(254); W.WriteInt16(258); W.WriteInt32(16909060);
        W.WriteInt64(18446744073709551615); W.WriteByte(99); W.Close();
        S.Seek(0,PositionInStream.Begin); R=New DataReader(S,,ByteOrder.BigEndian);
        Octet=R.ReadByte(); Short=R.ReadInt16(); Word=R.ReadInt32(); Wide=R.ReadInt64();
        Missing=R.ReadInt16(); EndByte=R.ReadByte();
        """
        expected = {'first': 255, 'small': 65535, 'medium': 4294967295,
                    'large': 18446744073709551615, 'octet': 254, 'short': 258,
                    'word': 16909060, 'wide': 18446744073709551615, 'endbyte': 99}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D)
                self.assertIsNone(observed['missing'])
                self.assertIs(type(vm.variables['b'].get(0)), D)
                self.assertIs(type(vm.variables['b'].read64(0)), D)
                vm.variables['s'].seek(0, BSLPositionInStream.BEGIN)
                self.assertIs(type(vm.variables['r'].read_byte()), D)

    def test_data_reader_transfer_counts_stay_int_in_bsl(self):
        import sys
        from yadinassi.streams.binary_streams import BSLBinaryDataBuffer

        source = """
        S=New MemoryStream; W=New DataWriter(S);
        W.WriteChars("abc:de"); W.Close(); S.Seek(0,PositionInStream.Begin);
        R=New DataReader(S); Dest=New BinaryDataBuffer(2); Out=New MemoryStream;
        Position=R.Skip(1); Copied=R.CopyTo(Out,1);
        Marker=R.SkipTo(":"); Written=R.ReadIntoBinaryDataBuffer(Dest,0,1);
        Tail=R.ReadIntoBinaryDataBuffer(1); Absent=R.SkipTo(":");
        PositionAfter=R.Skip(0);
        """
        expected = {'position': 1, 'copied': 1, 'marker': 0, 'written': 1,
                    'absent': -1, 'positionafter': 6}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D)
                self.assertEqual(vm.variables['dest'].get(0), ord('d'))
                self.assertIs(type(observed['tail']), BSLBinaryDataBuffer)
                self.assertEqual(observed['tail'].get(0), ord('e'))
                reader = vm.variables['r']
                self.assertIs(type(reader.skip(0)), D)
                self.assertIs(type(reader.skip_to(':')), D)
                self.assertIs(type(reader.copy_to(vm.variables['out'], 0)), D)
                self.assertIs(type(reader.read_buffer(vm.variables['dest'], 0, 0)), D)
                self.assertIs(type(reader.read_buffer(0)), BSLBinaryDataBuffer)

    def test_value_table_index_results_stay_int_in_bsl(self):
        import sys

        source = """
        T=New ValueTable; C=T.Columns; Kept=C.Add("Keep"); Removed=C.Add("Remove");
        Row=T.Add(); Other=New ValueTable; Foreign=Other.Add();
        T.Indexes.Add("Keep"); Handles=T.Indexes.Count();
        RowIndex=T.IndexOf(Row); NoRow=T.IndexOf(Foreign);
        ColumnIndex=C.IndexOf(Removed); C.Delete(Removed); Deleted=C.IndexOf(Removed);
        """
        expected = {'handles': 1, 'rowindex': 0, 'norow': -1, 'columnindex': 1,
                    'deleted': (1 << 32) - 1}
        for extensions in (False, True):
            with self.subTest(extensions=extensions):
                vm = Interpreter(allow_extensions=extensions)
                self.addCleanup(vm.close)
                plan = vm.prepare(source)
                observed = {}

                def capture(frame, event, result):
                    if event == 'return' and frame.f_code.co_name == 'naked_module' and type(result) is dict:
                        observed.update(result)

                previous = sys.getprofile()
                sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                for key, value in expected.items():
                    self.assertIs(type(observed[key]), int, key)
                    self.assertEqual(observed[key], value)
                    self.assertIs(type(vm.variables[key]), D)
                table = vm.variables['t']
                self.assertIs(type(table.indexes.count()), D)
                self.assertIs(type(table.index_of(vm.variables['row'])), D)
                self.assertIs(type(table.columns.index_of(vm.variables['removed'])), D)

    def test_binary_buffer_fields_indices_and_iteration_stay_native(self):
        import sys
        from contextlib import closing
        from decimal import getcontext
        original_flags=dict(getcontext().flags)
        wide=2**128-1  # Project-local int lane, not a native 1C precision claim.
        source=f"""
        B=New BinaryDataBuffer(3); B.Set(0,7); B[1]=5; B[2]=1;
        W={wide}; Counted=B.Size+W; RussianSize=B.Размер+W;
        Indexed=B[0]+W; Method=B.Get(0)+W; Sum=W;
        For Each ByteValue In B Do Sum=Sum+ByteValue;EndDo;
        S=New MemoryStream(B); R=New DataReader(S); Q=R.Read(3);
        DataSize=Q.Size+W; Marker=Q.MarkerIndex+W; Missing=Q.MarkerFound;
        M=New Array; M.Add(":"); M.Add("::");
        R=New DataReader(GetBinaryDataFromString("a::b")); Found=R.ReadTo(M);
        FoundSize=Found.Размер+W; FoundIndex=Found.ИндексМаркера+W;
        HasMarker=Found.MarkerFound; Fraction=B[0]+0.25;
        Quotient=B[0]/3;
        """
        expected={'counted':wide+3,'russiansize':wide+3,
                  'indexed':wide+7,'method':wide+7,'sum':wide+13,'bytevalue':1,
                  'datasize':wide+3,'marker':wide-1,'foundsize':wide+1,'foundindex':wide+1}
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare(source);observed={}
                def capture(frame,event,result):
                    if event=='return' and frame.f_code.co_name=='naked_module' and type(result) is dict:
                        observed.update(result)
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                self.assertEqual(dict(getcontext().flags),original_flags)
                for key,value in expected.items():
                    with self.subTest(key=key):
                        self.assertEqual(observed[key],value)
                        self.assertIs(type(observed[key]),int)
                        self.assertEqual(vm.variables[key],D(value))
                        self.assertIs(type(vm.variables[key]),D)
                self.assertIs(observed['missing'],False); self.assertIs(observed['hasmarker'],True)
                self.assertEqual(observed['fraction'],D('7.25'))
                self.assertEqual(observed['quotient'],D('2.333333333333333333333333333'))
                self.assertIs(type(observed['quotient']),D)
                buffer=vm.variables['b']; result=vm.variables['q']; found=vm.variables['found']
                for value in (buffer.get(0),buffer.get_index(0),buffer.get_member('Size'),
                              next(iter(buffer)),result.get_member('Size'),result.get_member('MarkerIndex'),
                              found.get_member('ИндексМаркера')):
                    self.assertIs(type(value),D)
                    # Python's inexact division intentionally sets Decimal flags.
                    # Isolate only this host reference assertion, not the BSL run.
                    with localcontext():
                        self.assertIs(type(value/3),D)
                self.assertEqual(tuple(iter(buffer)),(D(7),D(5),D(1)))
                with self.subTest(key='raw property protocol'):
                    self.assertIs(type(buffer['Size']),int)
                    self.assertIs(type(found['MarkerIndex']),int)
                # The native BSL iterator remains live, not a copied snapshot.
                vm.execute('Live=0; For Each X In B Do Live=Live+X; B.Set(1,9); EndDo;')
                self.assertEqual(vm.variables['live'],D(17))
                self.assertEqual(dict(getcontext().flags),original_flags)

    def test_binary_single_byte_and_fixed_width_operations_validate_only_supplied_arguments(self):
        import sys
        from contextlib import closing
        from yadinassi.streams.binary_streams import _number
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.execute('B=New BinaryDataBuffer(4);')
                plan=vm.prepare('B.Set(0,7); A=B.Get(0); B[1]=5; C=B[1]; '
                                'B.WriteInt16(2,258,ByteOrder.BigEndian); '
                                'Word=B.ReadInt16(2,ByteOrder.BigEndian);')
                checks=[]
                def capture(frame,event,result):
                    if event=='call' and frame.f_code is _number.__code__:
                        checks.append(frame.f_locals['value'])
                previous=sys.getprofile();sys.setprofile(capture)
                try:vm.execute_prepared(plan)
                finally:sys.setprofile(previous)
                self.assertEqual(checks,[0,7,0,1,5,1,2,258,2])
                self.assertEqual((vm.variables['a'],vm.variables['c'],vm.variables['word']),
                                 (D(7),D(5),D(258)))
                self.assertEqual(vm.execute('B.ReadInt16(2,ByteOrder.LittleEndian)'),D(513))
                self.assertEqual(tuple(vm.variables['b']),(D(7),D(5),D(1),D(2)))
                for code in ('B.Get(-1)','B[4]','B.Set(0,256)','B[0.5]','B.Get(True)',
                             'B.ReadInt16(3)','B.WriteInt16(3,1)'):
                    with self.subTest(code=code),self.assertRaises(BSLError):
                        vm.execute(code)
                vm.execute('B.SetReadOnly();')
                for code in ('B.Set(0,1)','B[1]=2','B.WriteInt16(0,1)'):
                    with self.subTest(code=code),self.assertRaises(BSLError):
                        vm.execute(code)

    def test_source_native_binary_size_and_result_fields(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        wide=2**128-1
        source=f"""Procedure OnStart()
        B=New BinaryDataBuffer(3); B.Set(0,7);
        Message(B.Size+{wide}={wide+3});
        Message(B.Get(0)+{wide}={wide+7});
        S=New MemoryStream(B); R=New DataReader(S); X=R.Read(3);
        Message(X.Size+{wide}={wide+3});
        Message(X.MarkerIndex+{wide}={wide-1});
        EndProcedure""".encode()
        output=[]
        app=SourceApplication(package(code=source),output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['Да','Да','Да','Да'])
