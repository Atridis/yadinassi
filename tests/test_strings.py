"""String unit tests, including regressions from committed native 1C output.

Native-derived cases are identified below; broader Unicode simple-case tests
check the interpreter contract, not full native-platform equivalence.
"""

from decimal import Decimal
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest

from yadinassi import BSLError, Interpreter
from yadinassi.types.values import BSLArray


class StringTests(unittest.TestCase):
    def setUp(self):
        self.output = []
        self.vm = Interpreter(output=self.output.append)

    def evaluate(self, expression):
        return self.vm.execute(expression, 'strings.bsl')

    def assert_cases(self, cases):
        for expression, expected in cases:
            with self.subTest(expression=expression):
                result = self.evaluate(expression)
                self.assertIs(type(result), type(expected))
                self.assertEqual(result, expected)

    def test_shared_ascii_and_bmp_operations_avoid_per_character_and_decimal_work(self):
        from contextlib import closing
        from yadinassi.text import strings
        from yadinassi.types.values import number
        for text,needle,chunk,left,right,middle,replaced,joined,upper,lower,code in (
                ('abcabcXYZ','b','abc','abc','XYZ','bca','qqXYZ','ab/ab/XYZ','ABCABCXYZ','abcabcxyz',98),
                ('абвабвЯЁж','б','абв','абв','ЯЁж','бва','qqЯЁж','аб/аб/ЯЁж','АБВАБВЯЁЖ','абвабвяёж',1073)):
            source=f"""
            S="{text}"; N="{needle}"; Chunk="{chunk}";
            L=Left(S,3); R=Прав(S,3); M=Mid(S,2,3);
            Position=Find(S,N); Second=СтрНайти(S,N,,,2);
            Count=StrOccurrenceCount(S,Chunk); Replaced=StrReplace(S,Chunk,"q");
            Prefix=StrStartsWith(S,Chunk); Suffix=СтрЗаканчиваетсяНа(S,Right(S,3));
            Code=CharCode(S,2); Letter=Символ(65);
            U=Upper(S); Lowered=НРег(S);
            Parts=StrSplit(S,Right(Chunk,1)); Joined=StrConcat(Parts,"/");
            Line=StrGetLine(S,1);
            """
            expected={'l':left,'r':right,'m':middle,'position':Decimal(2),
                      'second':Decimal(5),'count':Decimal(2),'replaced':replaced,
                      'prefix':True,'suffix':True,'code':Decimal(code),'letter':'A',
                      'u':upper,'lowered':lower,'joined':joined,'line':text}
            for extensions in (False,True):
                with self.subTest(text=text,extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                    plan=vm.prepare(source)
                    calls={'ord':0,'encode':0,'decode':0,'number':0,'simple_case':0}
                    def capture(frame,event,arg):
                        if event=='call':
                            if frame.f_code is number.__code__:
                                calls['number']+=1
                            elif frame.f_code in (strings._simple_upper.__code__,strings._simple_lower.__code__):
                                calls['simple_case']+=1
                        if event=='c_call' and frame.f_code.co_filename==strings.__file__:
                            name=getattr(arg,'__name__','')
                            if name in ('ord','encode','decode'):
                                calls[name]+=1
                    previous=sys.getprofile();sys.setprofile(capture)
                    try:vm.execute_prepared(plan)
                    finally:sys.setprofile(previous)
                    self.assertEqual({key:vm.variables[key] for key in expected},expected)
                    expected_calls={'ord':1,'number':0,'decode':0,'simple_case':0}
                    if text.isascii():expected_calls.update(encode=0)
                    for name,count in expected_calls.items():
                        with self.subTest(work=name):
                            self.assertEqual(calls[name],count)


    def test_bsl_casing_uses_native_strings_outside_expanding_uppercase(self):
        from contextlib import closing
        from yadinassi.text import strings
        for extensions in (False,True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare('U=ВРег(S); L=Lower(S);')
                for text,upper,lower in (
                        ('ёжЯЁ'*4096,'ЁЖЯЁ'*4096,'ёжяё'*4096),
                        ('aé漢Ω'*4096,'AÉ漢Ω'*4096,'aé漢ω'*4096),
                        ('𐐨𐐀😀'*4096,'𐐀𐐀😀'*4096,'𐐨𐐨😀'*4096),
                        ('ΟΣ İ ς İΣ'*1024,'ΟΣ İ Σ İΣ'*1024,'οσ i ς i̇σ'*1024)):
                    with self.subTest(extensions=extensions,text=text[:8]):
                        vm.variables['s']=text
                        calls=0
                        def profile(frame,event,arg):
                            nonlocal calls
                            if (event=='call' and frame.f_code in
                                    (strings._simple_upper.__code__,strings._simple_lower.__code__)):
                                calls+=1
                        previous=sys.getprofile()
                        try:
                            sys.setprofile(profile);vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        self.assertEqual((vm.variables['u'],vm.variables['l']),(upper,lower))
                        self.assertEqual(calls,0)

    def test_bsl_astral_unit_operations_do_not_loop_over_units_in_python(self):
        from contextlib import closing
        from yadinassi.text import strings
        source="""
        L=Left(S,2); R=Right(S,2); M=Mid(S,2,2);
        Position=Find(S,"B"); Second=StrFind(S,"😀",,,2);
        Count=StrOccurrenceCount(S,"😀"); Replaced=StrReplace(S,"😀","!");
        Prefix=StrStartsWith(S,"A😀"); Suffix=StrEndsWith(S,"😀B");
        Code=CharCode(S,3); Parts=StrSplit("A😀B","😀");
        """
        text='A😀B'*4096
        expected={'l':'A\ud83d','r':'\ude00B','m':'😀','position':Decimal(4),
                  'second':Decimal(6),'count':Decimal(4096),'replaced':'A!B'*4096,
                  'prefix':True,'suffix':True,'code':Decimal(56832)}
        for extensions in (False,True):
            with self.subTest(extensions=extensions),closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['s']=text
                plan=vm.prepare(source)
                calls=0
                def profile(frame,event,arg):
                    nonlocal calls
                    if (event=='call'
                            and frame.f_code in strings._units.__code__.co_consts):
                        calls+=1
                previous=sys.getprofile()
                try:
                    sys.setprofile(profile);vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                self.assertEqual({key:vm.variables[key] for key in expected},expected)
                self.assertEqual(vm.variables['parts'].items,['A','','B'])
                self.assertEqual(calls,0)

    def test_prepared_plain_needles_search_without_materializing_utf16_units(self):
        from contextlib import closing
        from yadinassi.text import strings

        cases = (
            ('A😀B' * 4096, 'B', 'Ж'),
            ('A😀Б' * 4096, 'Б', '😀'),
            ('A😀Б' * 4096, 'x', 'Ж'),
            ('A😀Б' * 4096, 'Ж', '😀'),
            ('A😀Б' * 4096, '', 'ignored'),
            ('\ud83dX\ude00😀', 'X', ''),
            ('A😀B' * 4096, 'B', '\ud83d\ude00'),
            ('é\0😀Я', 'é\0', 'a'),
        )

        def units(text):
            data = text.encode('utf-16-le', errors='surrogatepass')
            return ''.join(chr(int.from_bytes(data[i:i+2], 'little'))
                           for i in range(0, len(data), 2))

        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('P=Find(S,N); C=СтрЧислоВхождений(S,N); R=StrReplace(S,N,V);')
                for text, needle, replacement in cases:
                    with self.subTest(extensions=extensions, text=text[:8], needle=needle):
                        raw, n, v = map(units, (text, needle, replacement))
                        expected = (raw.find(n) + 1, raw.count(n) if n else 0,
                                    strings.normalize_utf16_pairs(raw.replace(n, v) if n else raw))
                        vm.variables.update(s=text, n=needle, v=replacement)
                        joins = 0

                        def profile(frame, event, arg):
                            nonlocal joins
                            if (event == 'c_call' and frame.f_code is strings._units.__code__
                                    and getattr(arg, '__name__', '') == 'join'):
                                joins += 1

                        previous = sys.getprofile()
                        try:
                            sys.setprofile(profile)
                            vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        self.assertEqual(tuple(vm.variables[k] for k in ('p', 'c', 'r')), expected)
                        self.assertEqual(joins, 0)

    def test_utf16_surrogate_and_nonexpanding_case_controls(self):
        cases=(
            ('Left("A😀B",2)','A\ud83d'),
            ('Right("A😀B",2)','\ude00B'),
            ('Mid("A😀B",2,2)','😀'),
            ('Find("A😀B","B")',Decimal(4)),
            ('CharCode("A😀B",3)',Decimal(56832)),
            ('StrReplace("A😀B",Char(55357),"X")','AX\ude00B'),
            ('Left(Char(55357),1)','\ud83d'),
            ('StrConcat(New Array)',''),
            ('Upper("Straße")','STRAßE'),
            ('Lower("ΟΣ")','οσ'),
            ('Upper("aéя漢")','AÉЯ漢'),
        )
        self.assert_cases(cases)

    def test_utf16_normalization_of_raw_inputs_matches_codec_units(self):
        from contextlib import closing
        samples=('', 'ascii\0', 'кириллица', 'é漢Ω', 'A😀B',
                 '\ud83d\ude00', '\ud83dX\ude00', '\ude00\ud83d',
                 '\ud83d😀', '\ud83d\ude00\ud83d',
                 '\U0010ffff\ud800\udfff\0\ufeff\ud83d\ude00',
                 '😀\udc00\ud800Z')
        source='Whole=Left(S,StrLen(S)); Copy=StrReplace(S,"","ignored"); First=CharCode(S,1); Last=CharCode(S,StrLen(S));'
        for extensions in (False,True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan=vm.prepare(source)
                for text in samples:
                    with self.subTest(text=repr(text),extensions=extensions):
                        data=text.encode('utf-16-le',errors='surrogatepass')
                        expected=data.decode('utf-16-le',errors='surrogatepass')
                        vm.variables['s']=text
                        vm.execute_prepared(plan)
                        self.assertEqual(vm.variables['whole'],expected)
                        self.assertEqual(vm.variables['copy'],expected)
                        self.assertEqual(vm.variables['first'],Decimal(int.from_bytes(data[:2],'little') if data else -1))
                        self.assertEqual(vm.variables['last'],Decimal(int.from_bytes(data[-2:],'little') if data else -1))

    def test_source_startup_uses_same_utf16_and_integer_position_contract(self):
        from test_source_language_metadata import package
        from yadinassi.configuration.configuration_source_runtime import SourceApplication
        source="""Procedure OnStart()
        Message(Left("abc",2)="ab");
        Message(Left("абв",2)="аб");
        Message(Mid("A😀B",2,2)="😀");
        Message(CharCode("A😀B",3)=56832);
        Message(StrFind("abcabc","b",,,2)=5);
        Message(Upper("Straße")="STRAßE");
        EndProcedure""".encode()
        output=[]
        app=SourceApplication(package(code=source),output=output.append)
        self.addCleanup(app.close)
        self.assertTrue(app.start())
        self.assertEqual(output,['Да']*6)

    def test_bilingual_aliases_and_case_insensitive_names(self):
        cases = [
            ('сТрДлИнА("Ёж")', Decimal(2)), ('STRLEN("Ёж")', Decimal(2)),
            ('Лев("абв", 2)', 'аб'), ('LEFT("абв", 2)', 'аб'),
            ('Прав("абв", 2)', 'бв'), ('RIGHT("абв", 2)', 'бв'),
            ('Сред("абв", 2)', 'бв'), ('MID("абв", 2)', 'бв'),
            ('Найти("абв", "б")', Decimal(2)), ('FIND("абв", "б")', Decimal(2)),
            ('СтрЗаменить("абв", "б", "!")', 'а!в'),
            ('STRREPLACE("абв", "б", "!")', 'а!в'),
            ('СокрЛ(" аб ")', 'аб '), ('TRIML(" аб ")', 'аб '),
            ('СокрП(" аб ")', ' аб'), ('TRIMR(" аб ")', ' аб'),
            ('СокрЛП(" аб ")', 'аб'), ('TRIMALL(" аб ")', 'аб'),
            ('ПустаяСтрока(" ")', True), ('ISBLANKSTRING(" ")', True),
            ('ВРег("ёж abc")', 'ЁЖ ABC'), ('UPPER("ёж abc")', 'ЁЖ ABC'),
            ('НРег("ЁЖ ABC")', 'ёж abc'), ('LOWER("ЁЖ ABC")', 'ёж abc'),
            ('СтрСоединить(СтрРазделить("а,б", ","), ":")', 'а:б'),
            ('STRCONCAT(STRSPLIT("а,б", ","), ":")', 'а:б'),
        ]
        self.assert_cases(cases)

    def test_left_and_right_lengths(self):
        self.assert_cases([
            ('Left("abc", 0)', ''), ('Right("abc", 0)', ''),
            ('Left("abc", -2)', ''), ('Right("abc", -2)', ''),
            ('Left("abc", 1)', 'a'), ('Right("abc", 1)', 'c'),
            ('Left("abc", 3)', 'abc'), ('Right("abc", 3)', 'abc'),
            ('Left("abc", 99)', 'abc'), ('Right("abc", 99)', 'abc'),
            ('Left("", 2)', ''), ('Right("", 2)', ''),
            ('Right("abc", 99999999999999999999999999999999999999)', 'abc'),
        ])

    def test_mid_one_based_start_and_optional_length(self):
        self.assert_cases([
            ('Mid("abcdef", 2, 3)', 'bcd'), ('Mid("abcdef", 2)', 'bcdef'),
            ('Mid("abcdef", 0, 2)', 'ab'), ('Mid("abcdef", -4, 2)', 'ab'),
            ('Mid("abcdef", 0)', 'abcdef'), ('Mid("abcdef", -4)', 'abcdef'),
            ('Mid("abcdef", 6)', 'f'), ('Mid("abcdef", 7)', ''),
            ('Mid("abcdef", 99, 2)', ''), ('Mid("", 1)', ''),
            ('Mid("abcdef", 2, 0)', ''), ('Mid("abcdef", 2, -1)', 'bcdef'),
            ('Mid("abcdef", 2, -5)', 'bcdef'), ('Mid("abcdef", 5, 99)', 'ef'),
        ])

    def test_numeric_arguments_convert_without_binary_float(self):
        self.assert_cases([
            ('Left("abcd", 2.99)', 'ab'), ('Right("abcd", 2.99)', 'cd'),
            ('Mid("abcd", 2.99, 1.99)', 'b'), ('Left("abcd", -0.99)', ''),
            ('Mid("abcd", -0.99, 2)', 'ab'), ('Left("abcd", "2.9")', 'ab'),
            ('Right("abcd", True)', 'd'), ('Right("abcd", False)', ''),
        ])

    def test_enormous_numeric_positions_are_clamped_before_integer_conversion(self):
        code = ('Message(Left("abc", "1e1000000")); '
                'Message(Right("abc", "1e1000000")); '
                'Message(Mid("abc", "1e1000000")); '
                'Message(Mid("abc", 2, "1e1000000")); '
                'Message(Left("abc", "-1e1000000")); '
                'Message(Mid("abc", "-1e1000000", "-1e1000000"));')
        result = subprocess.run([sys.executable, '-m', 'yadinassi', '-c', code],
                                capture_output=True, text=True, encoding='utf-8',
                                cwd=Path(__file__).resolve().parents[1], timeout=5)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, 'abc\nabc\n\nbc\n\nabc\n', ''))

    def test_find_is_case_sensitive_one_based_and_returns_decimal(self):
        self.assert_cases([
            ('Find("абаба", "ба")', Decimal(2)), ('Find("abc", "X")', Decimal(0)),
            ('Find("Abc", "a")', Decimal(0)), ('Find("a", "abc")', Decimal(0)),
            ('Find("", "a")', Decimal(0)), ('Find("abc", "")', Decimal(1)),
            ('Find("", "")', Decimal(1)),
        ])

    def test_replace_is_literal_nonoverlapping_and_does_not_rescan(self):
        self.assert_cases([
            ('StrReplace("aaaaa", "aa", "x")', 'xxa'),
            ('StrReplace("aba", "a", "aa")', 'aabaa'),
            ('StrReplace("abc", "", "x")', 'abc'),
            ('StrReplace("a.b.a", ".", "$")', 'a$b$a'),
            ('StrReplace("aAa", "a", "")', 'A'),
            ('StrReplace("abc", "z", "x")', 'abc'),
            ('StrReplace("", "a", "x")', ''),
        ])

    def test_whitespace_trim_preserves_internal_characters(self):
        text = '\t\r\n\u00a0 A\t B \u00a0\r\n\t'
        self.vm.variables['text'] = text
        self.assertEqual(self.evaluate('TrimL(text)'), 'A\t B \u00a0\r\n\t')
        self.assertEqual(self.evaluate('TrimR(text)'), '\t\r\n\u00a0 A\t B')
        self.assertEqual(self.evaluate('TrimAll(text)'), 'A\t B')
        self.assertEqual(self.vm.variables['text'], text)

    def test_declared_unicode_whitespace_set_and_nonwhitespace(self):
        for character in ' \t\n\v\f\r\u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000':
            with self.subTest(code=hex(ord(character))):
                self.vm.variables['space'] = character
                self.assertEqual(self.evaluate('TrimAll(space)'), '')
                self.assertIs(self.evaluate('IsBlankString(space)'), True)
        for character in '\x00\x1c\x1d\x1e\x1f\u200b\ufeff':
            with self.subTest(code=hex(ord(character))):
                self.vm.variables['space'] = character
                self.assertEqual(self.evaluate('TrimAll(space)'), character)
                self.assertIs(self.evaluate('IsBlankString(space)'), False)

    def test_empty_trim_and_blank(self):
        self.assert_cases([
            ('TrimL("")', ''), ('TrimR("")', ''), ('TrimAll("")', ''),
            ('IsBlankString("")', True), ('IsBlankString(" a ")', False),
            ('IsBlankString("0")', False), ('TrimAll(" a b ")', 'a b'),
        ])

    def test_upper_and_lower_preserve_numbers_punctuation_and_spaces(self):
        self.assert_cases([
            ('Upper("ёж ёлка, abc-123!")', 'ЁЖ ЁЛКА, ABC-123!'),
            ('Lower("ЁЖ ЁЛКА, ABC-123!")', 'ёж ёлка, abc-123!'),
            ('Upper("")', ''), ('Lower("")', ''),
            ('Upper("中文🙂")', '中文🙂'), ('Lower("中文🙂")', '中文🙂'),
        ])

    def test_case_regressions_from_native_string_output(self):
        # strings.bsl/out at 6958f83: case.expanding and case.dotted-i.
        self.assert_cases([
            ('Upper("Straße")', 'STRAßE'), ('ВРег("Straße")', 'STRAßE'),
            ('Lower("İ")', 'i'), ('НРег("İ")', 'i'),
        ])

    def test_simple_casing_does_not_expand_or_remove_existing_marks(self):
        # Unicode simple-case generalization, beyond the two native examples.
        self.assert_cases([
            ('Upper("ß ﬀ ﬃ և")', 'ß ﬀ ﬃ և'),
            ('Lower("İİ I İ̇")', 'ii i i̇'),
            ('Lower("ẞ")', 'ß'), ('Upper("ǆǅǄ")', 'ǄǄǄ'),
            ('Lower("ΟΣ ΟΣΑ")', 'οσ οσα'),
        ])

    def test_simple_uppercase_uses_greek_single_character_alternatives(self):
        # UnicodeData field 12: these 27 letters have a simple uppercase even
        # though Python full uppercase expands them into multiple characters.
        pairs = [(chr(code), chr(code + 8))
                 for start in (0x1f80, 0x1f90, 0x1fa0)
                 for code in range(start, start + 8)]
        pairs.extend([('ᾳ', 'ᾼ'), ('ῃ', 'ῌ'), ('ῳ', 'ῼ')])
        for source, expected in pairs:
            with self.subTest(code=hex(ord(source))):
                self.vm.variables['text'] = source
                self.assertEqual(self.evaluate('Upper(text)'), expected)
                self.vm.variables['text'] = expected
                self.assertEqual(self.evaluate('Upper(text)'), expected)
                self.assertEqual(self.evaluate('Lower(text)'), source)

    def test_simple_casing_keeps_supplementary_letters_and_surrogates(self):
        # Unicode Deseret simple-case mappings are supplementary code points;
        # they remain paired, while isolated surrogate halves stay unchanged.
        self.assert_cases([
            ('Upper("𐐨🙂")', '𐐀🙂'), ('Lower("𐐀🙂")', '𐐨🙂'),
            ('StrLen(Upper("ßᾳİ𐐨"))', Decimal(5)),
            ('StrLen(Lower("ßᾼİ𐐀"))', Decimal(5)),
        ])
        self.vm.variables['text'] = '\ud83dA\ude42'
        self.assertEqual(self.evaluate('Upper(text)'), '\ud83dA\ude42')
        self.assertEqual(self.evaluate('Lower(text)'), '\ud83da\ude42')

    def test_string_arguments_use_current_string_presentation(self):
        self.assert_cases([
            ('StrLen(123)', Decimal(3)), ('StrLen(Undefined)', Decimal(0)),
            ('Left(1234, 2)', '1\u00a0'), ('Right(True, 1)', 'а'),
            ('Mid(1234, 2, 2)', '\u00a02'), ('Find(1234, 23)', Decimal(3)),
            ('StrReplace(1212, 12, False)', '1\u00a02Нет'), ('TrimAll(12.50)', '12,5'),
            ('TrimL(True)', 'Да'), ('TrimR(False)', 'Нет'),
            ('IsBlankString(Undefined)', True), ('Upper(Undefined)', ''),
            ('Lower(True)', 'да'), ('StrConcat(StrSplit(1203, 0), 9)', '1\u00a0293'),
        ])

    def test_numeric_representation_is_shared_at_text_boundaries(self):
        plan = self.vm.prepare("""
            N = -1200 - 34;
            Message(N);
            FromString = String(N);
            FromLeft = Left(N, 6);
            FromBoolean = Boolean(N);
        """)
        self.assertIn(' - 34', plan._plan.generated_source)
        self.vm.execute_prepared(plan)
        self.assertEqual(self.output, ['-1\u00a0234'])
        self.assertEqual(self.vm.variables['fromstring'], self.output[0])
        self.assertEqual(self.vm.variables['fromleft'], self.output[0])
        self.assertIs(self.vm.variables['fromboolean'], True)

    def test_split_scans_characters_in_native_operations(self):
        from contextlib import closing
        from yadinassi.text import strings
        # Fixed number of fields; varying input length must not increase the
        # number of Python-level loop iterations inside StrSplit.
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('R=StrSplit(S,D,KeepEmpty);')
                for character in ("b", "ж"):
                    for delimiter, middle in ((',', ','), (',;|', ';'), ('', '')):
                        for keep_empty in (False, True):
                            samples = []
                            for length in (16, 32768):
                                left, right = 'a' * length, character * length
                                vm.variables.update(s=left + middle + right,
                                                    d=delimiter, keepempty=keep_empty)
                                lines = 0
                                def trace(frame, event, arg):
                                    nonlocal lines
                                    if frame.f_code is strings.split.__code__:
                                        if event == 'line':
                                            lines += 1
                                        return trace
                                    return None
                                previous = sys.gettrace()
                                try:
                                    sys.settrace(trace)
                                    vm.execute_prepared(plan)
                                finally:
                                    sys.settrace(previous)
                                result = vm.variables['r']
                                self.assertIs(type(result), BSLArray)
                                self.assertEqual(result.items, [left, right] if middle else [left + right])
                                samples.append(lines)
                            with self.subTest(extensions=extensions, character=character, delimiter=delimiter,
                                              keep_empty=keep_empty):
                                self.assertEqual(samples[0], samples[1])

    def test_split_publishes_native_list_without_individual_array_add_calls(self):
        from contextlib import closing
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['s'] = 'a,b;' * 4096
                plan = vm.prepare('R=StrSplit(S,",;",False);')
                calls = 0
                def profile(frame, event, arg):
                    nonlocal calls
                    if event == 'call' and frame.f_code is BSLArray.add.__code__:
                        calls += 1
                previous = sys.getprofile()
                try:
                    sys.setprofile(profile)
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                self.assertEqual(vm.variables['r'].items, ['a', 'b'] * 4096)
                self.assertEqual(calls, 0)

    def test_prepared_split_ordinary_delimiters_do_not_expand_utf16_source(self):
        from contextlib import closing
        from yadinassi.text import strings
        samples = (
            ('a' * 16384, ',', 'b' * 16384),
            ('Ж' * 16384, 'ж', 'é' * 16384),
            ('A😀Ж' * 8192, ',;', '😀B' * 8192),
            ('\ud83d\ude00' * 8192, ',;', '\ud800X\udc00'),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                for source in ('R=StrSplit(S,D,KeepEmpty);',
                               'R=СтрРазделить(S,D,KeepEmpty);'):
                    plan = vm.prepare(source)
                    for left, delimiters, right in samples:
                        for keep_empty in (False, True):
                            with self.subTest(extensions=extensions, delimiters=delimiters,
                                              keep_empty=keep_empty, source=source):
                                separator = delimiters[0]
                                text = separator + left + separator + right + separator
                                vm.variables.update(s=text, d=delimiters, keepempty=keep_empty)
                                calls = 0

                                def profile(frame, event, arg):
                                    nonlocal calls
                                    if event == 'call' and frame.f_code is strings._units.__code__:
                                        calls += 1

                                previous = sys.getprofile()
                                try:
                                    sys.setprofile(profile)
                                    vm.execute_prepared(plan)
                                finally:
                                    sys.setprofile(previous)
                                expected = [left, right]
                                expected = [part.encode('utf-16-le', 'surrogatepass').decode(
                                    'utf-16-le', 'surrogatepass') for part in expected]
                                if keep_empty:
                                    expected = ['', *expected, '']
                                self.assertEqual(vm.variables['r'].items, expected)
                                self.assertEqual(calls, 0)

    def test_split_keeps_utf16_unit_delimiters_and_raw_surrogates(self):
        from contextlib import closing
        samples = (
            ('x😀y😀z', '😀', ['x', '', 'y', '', 'z']),
            ('A😀B,😀', ',', ['A😀B', '😀']),
            ('a,b', '😀,', ['a', 'b']),
            ('a,b', '😀', ['a,b']),
            ('A😀B', '\ud83d', ['A', '\ude00B']),
            ('A\ud83dX\ude00B', 'X', ['A\ud83d', '\ude00B']),
            ('A\ud83d\ude00B', '', ['A😀B']),
            ('a[-]b\\c^d', '[]-\\^', ['a', '', '', 'b', 'c', 'd']),
            ('ж[-]б\\в^г', '[]-\\^', ['ж', '', '', 'б', 'в', 'г']),
            ('a\0b\0', '\0\0', ['a', 'b', '']),
            ('', '', ['']),
        )
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                for text, delimiter, expected in samples:
                    for keep_empty in (False, True):
                        with self.subTest(extensions=extensions, text=text,
                                          delimiter=delimiter, keep_empty=keep_empty):
                            vm.variables.update(s=text, d=delimiter, keepempty=keep_empty)
                            actual = vm.execute('СтрРазделить(S,D,KeepEmpty)')
                            self.assertEqual(actual.items,
                                             expected if keep_empty else [part for part in expected if part])

    def test_split_delimiters_are_individual_characters(self):
        result = self.evaluate('StrSplit("red,green;blue|white", ",;|")')
        self.assertIsInstance(result, BSLArray)
        self.assertEqual(result.items, ['red', 'green', 'blue', 'white'])
        self.assertEqual(self.evaluate('StrSplit("a::b", "::")').items, ['a', '', 'b'])
        self.assertEqual(self.evaluate('StrSplit("a.*b", ".*")').items, ['a', '', 'b'])

    def test_split_defaults_leading_trailing_and_adjacent_delimiters(self):
        self.assertEqual(self.evaluate('StrSplit(",a,,b,", ",")').items,
                         ['', 'a', '', 'b', ''])
        self.assertEqual(self.evaluate('StrSplit(",a,,b,", ",", False)').items, ['a', 'b'])
        self.assertEqual(self.evaluate('StrSplit(" a  b ", " ", 0)').items, ['a', 'b'])
        self.assertEqual(self.evaluate('StrSplit(" a  b ", " ", 1)').items,
                         ['', 'a', '', 'b', ''])
        # Removing empty fields is not trimming nonempty fields.
        self.assertEqual(self.evaluate('StrSplit("a, ,b", ",", False)').items, ['a', ' ', 'b'])

    def test_split_explicit_undefined_drops_empty_fields(self):
        # strings.bsl/out at 6958f83: split.undefined-flag produces [а, б].
        self.assertEqual(self.evaluate('СтрРазделить("а,,б", ",", Неопределено)').items,
                         ['а', 'б'])
        self.assertEqual(self.evaluate('StrSplit(",a,,b,", ",", Undefined)').items,
                         ['a', 'b'])
        self.assertEqual(self.evaluate('StrSplit(",a,,b,", ",")').items,
                         ['', 'a', '', 'b', ''])
        self.assertEqual(self.evaluate('StrSplit("", ",", Undefined)').items, [])
        self.assertEqual(self.evaluate('StrSplit(" , ", ",", Undefined)').items, [' ', ' '])
        self.assertEqual(self.evaluate('StrSplit("a,b", "", Undefined)').items, ['a,b'])
        with self.assertRaises(BSLError):
            self.evaluate('Boolean(Undefined)')

    def test_split_empty_input_and_empty_delimiters(self):
        cases = [('StrSplit("", ",")', ['']), ('StrSplit("", ",", False)', []),
                 ('StrSplit("a b,c", "")', ['a b,c']), ('StrSplit("", "")', ['']),
                 ('StrSplit("", "", False)', []), ('StrSplit(",,", ",")', ['', '', '']),
                 ('StrSplit(",,", ",", False)', [])]
        for expression, expected in cases:
            with self.subTest(expression=expression):
                self.assertEqual(self.evaluate(expression).items, expected)

    def test_split_returns_independent_mutable_arrays(self):
        self.vm.execute('a = StrSplit("x,y", ","); b = StrSplit("x,y", ","); '
                        'a[0] = "changed"; a.Add("z");')
        self.assertEqual(self.evaluate('StrConcat(a, ":")'), 'changed:y:z')
        self.assertEqual(self.evaluate('StrConcat(b, ":")'), 'x:y')

    def test_join_does_not_convert_existing_string_elements(self):
        from contextlib import closing
        from yadinassi.text import strings

        for extensions in (False, True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['source'] = 'аб🙂,' * 4096 + 'last'
                vm.execute('A=StrSplit(Source,","); B=New FixedArray(A); C=New Array; '
                           'For Each Entry In A Do C.Add(Entry); EndDo;')
                plan = vm.prepare('X=StrConcat(A,"|"); Y=СтрСоединить(B,"|"); Z=StrConcat(C,"|");')
                calls = 0
                def profile(frame, event, arg):
                    nonlocal calls
                    if event == 'call' and frame.f_code is strings.to_string.__code__:
                        calls += 1

                previous = sys.getprofile()
                try:
                    sys.setprofile(profile)
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                expected = 'аб🙂|' * 4096 + 'last'
                self.assertEqual(vm.variables['x'], expected)
                self.assertEqual(vm.variables['y'], expected)
                self.assertEqual(vm.variables['z'], expected)
                # Delimiter conversion is constant work, not per element.
                self.assertLessEqual(calls, 3)

    def test_join_preserves_host_presentation_order_and_iteration(self):
        from yadinassi.text.strings import join

        events = []
        class Presented(str):
            def __str__(self):
                events.append(str.__str__(self))
                return str.__str__(self).upper()

        class ObservedArray(BSLArray):
            def __iter__(self):
                for entry in super().__iter__():
                    events.append('next')
                    yield entry

        values = ObservedArray()
        values.items = [Presented('a'), 'plain', Presented('b')]
        self.assertEqual(join(values, Presented('sep')), 'ASEPplainSEPB')
        self.assertEqual(events, ['sep', 'next', 'a', 'next', 'next', 'b'])
        self.assertEqual(values.items, ['a', 'plain', 'b'])

    def test_join_default_literal_separator_and_empty_elements(self):
        self.assert_cases([
            ('StrConcat(New Array)', ''), ('StrConcat(New Array, "x")', ''),
            ('StrConcat(StrSplit("a,b", ","))', 'ab'),
            ('StrConcat(StrSplit(",a,,b,", ","), "<>")', '<>a<><>b<>'),
            ('StrConcat(StrSplit("solo", ","), "ignored")', 'solo'),
        ])

    def test_join_converts_array_elements_and_does_not_mutate(self):
        self.vm.execute('a = New Array; a.Add(12.50); a.Add(True); '
                        'a.Add(Undefined); a.Add("x"); a.Add(New Array);')
        items = list(self.vm.variables['a'])
        self.assertEqual(self.evaluate('StrConcat(a, "|")'), '12,5|Да||x|Массив')
        self.assertEqual(list(self.vm.variables['a']), items)

    def test_join_accepts_fixed_arrays_with_bilingual_names_and_default_separator(self):
        # collections.bsl/out at 1c4e20f: fixed-array.join is [а;б].
        self.vm.execute('''
            source = StrSplit("а,б", ","); fixed = New FixedArray(source);
            source[0] = "changed"; source.Clear();
        ''')
        self.assert_cases([
            ('StrConcat(fixed, ";")', 'а;б'), ('СтрСоединить(fixed, ";")', 'а;б'),
            ('sTrCoNcAt(fixed)', 'аб'), ('сТрСоЕдИнИтЬ(fixed)', 'аб'),
            ('StrConcat(New FixedArray(New Array), ";")', ''),
            ('СтрСоединить(New FixedArray(New Array))', ''),
        ])
        self.assertEqual(self.evaluate('fixed.Count()'), Decimal(2))
        self.assertEqual(self.evaluate('fixed[0]'), 'а')

    def test_join_fixed_arrays_preserves_element_conversion_and_utf16_reassembly(self):
        self.vm.execute('''
            source = New Array; source.Add(12.50); source.Add(True);
            source.Add(Undefined); source.Add("x"); source.Add(New Array);
            fixed = New FixedArray(source);
            halves = New Array; halves.Add(Left("🙂", 1)); halves.Add(Right("🙂", 1));
            fixedHalves = New FixedArray(halves);
        ''')
        items = self.vm.variables['fixed'].items
        self.assertEqual(self.evaluate('StrConcat(fixed, "|")'),
                         '12,5|Да||x|ФиксированныйМассив')
        self.assertEqual(self.evaluate('СтрСоединить(fixedHalves)'), '🙂')
        self.assertIs(self.vm.variables['fixed'].items, items)
        self.assertEqual(self.evaluate('source.Count()'), Decimal(5))

    def test_string_length_matches_utf16_units_for_python_inputs(self):
        from yadinassi.text.strings import string_length

        for text in ('', 'abcdefgh', 'abc\x00def', 'кириллица', '\uffff',
                     '😀', 'Я😀a', '\ud800', '\udc00', '\ud83d\ude00'):
            with self.subTest(text=text):
                result = string_length(text)
                self.assertIs(type(result), Decimal)
                self.assertEqual(result, len(text.encode('utf-16-le', 'surrogatepass')) // 2)
        self.assertEqual(string_length(None), Decimal(0))
        self.assertEqual(string_length(Decimal('1234.5')), Decimal(7))
        self.assertEqual(string_length(True), Decimal(2))

    def test_prepared_string_length_on_dynamic_ascii_and_non_ascii(self):
        plan = self.vm.prepare('Результат = СтрДлина(Текст);')
        for text, length in (('abc', 3), ('Я', 1), ('Я😀', 3), ('\ud800', 1)):
            self.vm.variables['текст'] = text
            self.vm.execute_prepared(plan)
            result = self.vm.variables['результат']
            self.assertIs(type(result), Decimal)
            self.assertEqual(result, length)

    def test_prepared_slices_do_not_materialize_the_whole_utf16_string(self):
        from contextlib import closing
        from yadinassi.text import strings
        samples = ('A😀B' * 4096, 'ё漢' * 8192, 'abc' * 4096,
                   '\ud83d\ude00X😀\ud800\udfff\0\ufeff',
                   '\ud83dX\ude00', '', 'A', 'Я')
        def index(value, low, high):
            return int(max(low, min(high, Decimal(value))))
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                plan = vm.prepare('L=Лев(S,C); R=Right(S,C); M=Сред(S,P,C); Tail=Mid(S,P);')
                for text in samples:
                    data = text.encode('utf-16-le', errors='surrogatepass')
                    n = len(data) // 2
                    vm.variables['s'] = text
                    for position, count in (
                            (1, 2), (2, 1), (3, 2), (4, 0), (n, 1),
                            (n - 1, 3), (n + 1, n + 1), (0, -1),
                            (-2, Decimal('-0.9')), (Decimal('2.9'), Decimal('1.9')),
                            ('2', '3'), (Decimal('1e1000000'), Decimal('1e1000000')),
                            (Decimal('-1e1000000'), Decimal('-1e1000000'))):
                        with self.subTest(extensions=extensions, text=text[:8],
                                          position=position, count=count):
                            offset = index(position, 1, n + 1) - 1
                            size = index(count, 0, n)
                            middle_size = index(count, -1, n)
                            stop = n if middle_size < 0 else offset + middle_size
                            expected = [data[:2 * size], data[2 * (n - size):],
                                        data[2 * offset:2 * stop], data[2 * offset:]]
                            expected = [piece.decode('utf-16-le', errors='surrogatepass')
                                        for piece in expected]
                            vm.variables.update(p=position, c=count)
                            joins = 0
                            def capture(frame, event, arg):
                                nonlocal joins
                                if (event == 'c_call' and frame.f_code.co_filename == strings.__file__
                                        and getattr(arg, '__name__', '') == 'join'):
                                    joins += 1
                            previous = sys.getprofile()
                            try:
                                sys.setprofile(capture)
                                vm.execute_prepared(plan)
                            finally:
                                sys.setprofile(previous)
                            actual = [vm.variables[key] for key in ('l', 'r', 'm', 'tail')]
                            self.assertEqual(actual, expected)
                            self.assertTrue(all(type(item) is str for item in actual))
                            self.assertEqual(joins, 0)

    def test_utf16_length_slices_find_and_reassembly(self):
        self.assert_cases([
            ('StrLen("A🙂B")', Decimal(4)), ('Left("A🙂B", 3)', 'A🙂'),
            ('Right("A🙂B", 3)', '🙂B'), ('Mid("A🙂B", 2, 2)', '🙂'),
            ('Mid("A🙂B", 4)', 'B'), ('Find("A🙂B", "B")', Decimal(4)),
            ('Find("A🙂B", "🙂")', Decimal(2)),
            ('Left("🙂", 1) + Right("🙂", 1)', '🙂'),
            ('StrLen(Left("🙂", 1))', Decimal(1)),
            ('StrLen(Right("🙂", 1))', Decimal(1)),
            ('StrReplace("A🙂B🙂", "🙂", "!")', 'A!B!'),
        ])
        self.assertEqual(self.evaluate('Left("🙂", 1)'), '\ud83d')
        self.assertEqual(self.evaluate('Right("🙂", 1)'), '\ude42')
        self.assertEqual(self.evaluate('Mid("A🙂B", 3, 1)'), '\ude42')

    def test_utf16_search_never_matches_unaligned_bytes(self):
        # UTF-16 LE for U+0100,U+0200 is 00 01 00 02. The bytes 01 00
        # (U+0001) exist only at an odd offset and must not count as a match.
        self.vm.variables['needle'] = '\x01'
        self.assertEqual(self.evaluate('Find("ĀȀ", needle)'), Decimal(0))
        self.assertEqual(self.evaluate('StrReplace("ĀȀ", needle, "x")'), 'ĀȀ')

    def test_utf16_split_and_join_preserve_code_unit_contract(self):
        self.assertEqual(self.evaluate('StrSplit("🙂,a", ",")').items, ['🙂', 'a'])
        # Each UTF-16 unit in the separator is independently a delimiter.
        self.assertEqual(self.evaluate('StrSplit("A🙂B", "🙂")').items, ['A', '', 'B'])
        self.vm.execute('a = New Array; a.Add(Left("🙂", 1)); a.Add(Right("🙂", 1));')
        self.assertEqual(self.evaluate('StrConcat(a)'), '🙂')
        self.assertEqual(self.evaluate('StrReplace("🙂", Left("🙂", 1), "")'), '\ude42')

    def test_combining_marks_are_not_grapheme_clusters(self):
        self.assert_cases([
            ('StrLen("é")', Decimal(2)), ('Left("é", 1)', 'e'),
            ('Right("é", 1)', '́'), ('Find("é", "é")', Decimal(0)),
        ])

    def test_bad_numeric_or_boolean_arguments_raise_catchable_bsl_errors(self):
        for expression in ['Left("x", Undefined)', 'Right("x", New Array)',
                           'Mid("x", "bad")', 'Mid("x", 1, Undefined)',
                           'StrSplit("x", ",", "yes")',
                           'StrConcat("x")', 'StrConcat(Undefined)',
                           'StrConcat(New FixedStructure)',
                           'СтрСоединить(New FixedMap(New Map))']:
            with self.subTest(expression=expression):
                with self.assertRaises(BSLError) as caught:
                    self.evaluate('\n  ' + expression)
                self.assertEqual((caught.exception.source, caught.exception.line,
                                  caught.exception.column), ('strings.bsl', 2, 3))
                self.vm.execute('Try ' + expression + '; Except Message("caught"); EndTry;')
                self.assertEqual(self.output.pop(), 'caught')

    def test_arity_errors_and_omitted_positions_remain_bsl_errors(self):
        for expression in ['StrLen()', 'Left("x")', 'Right("x", 1, 2)', 'Mid("x")',
                           'Mid("x", 1, 2, 3)', 'Find("x")', 'StrReplace("x", "a")',
                           'TrimL()', 'TrimR("x", 1)', 'TrimAll()', 'IsBlankString()',
                           'Upper()', 'Lower("x", 1)', 'StrSplit("x")',
                           'StrSplit("x", ",", True, 1)', 'StrConcat()',
                           'StrConcat(New Array, ",", 1)', 'Mid("x",,1)']:
            with self.subTest(expression=expression), self.assertRaises(BSLError):
                self.evaluate(expression)

    def test_arguments_evaluated_once_left_to_right(self):
        self.vm.execute('''
            Var n; n = 0;
            Function Next() n = n + 1; Return n; EndFunction
            Message(StrReplace(Next(), Next(), Next()));
            Message(n);
        ''')
        self.assertEqual(self.output, ['1', '3'])

    def test_string_pipeline_in_an_imported_exported_routine(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'Names.bsl').write_text('''
                Function Normalize(Val source) Export
                    parts = StrSplit(source, ",;", False);
                    result = New Array;
                    For Each part In parts Do
                        cleaned = TrimAll(part);
                        If Not IsBlankString(cleaned) Then result.Add(Upper(cleaned)); EndIf;
                    EndDo;
                    Return StrConcat(result, " / ");
                EndFunction
            ''', encoding='utf-8')
            self.vm.execute('// #Импорт Names.bsl\n'
                            'Сообщить(Names.Normalize(" ёж,; бор, ; лес "));',
                            str(path / 'main.bsl'))
        self.assertEqual(self.output, ['ЁЖ / БОР / ЛЕС'])


if __name__ == '__main__':
    unittest.main()
