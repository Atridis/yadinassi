"""Local API/budget/generalization policy; observed native witnesses are separate."""
from decimal import Decimal as D, localcontext, Inexact, Rounded
import unittest
from unittest.mock import patch

from yadinassi import BSLError, Interpreter
from yadinassi.streams.text_documents import BSLTextDocument
from yadinassi.types.values import BSLArray, BSLType
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.types.type_values import type_by_name, type_of
from yadinassi.formats.storage.serialization import value_to_string_internal
from yadinassi.types.value_checks import value_is_filled
from yadinassi.formats.xml.xml_values import xml_string


class TextDocumentLocalPolicyTests(unittest.TestCase):
    def setUp(self):
        self.doc = BSLTextDocument()
        self.doc.set_text('A\r\nB')

    def snapshot(self):
        return (self.doc.get_text(), self.doc.line_count(),
                [self.doc.get_line(D(i)) for i in range(1, int(self.doc.line_count()) + 1)])

    def test_aliases_dynamic_constructor_and_displays(self):
        vm = Interpreter(lambda _: None)
        for name in ('TextDocument', 'ТекстовыйДокумент', 'тЕкСтОвЫйДоКуМеНт'):
            vm.execute(f'd = New {name}();')
            self.assertIs(vm.execute('TypeOf(d)'), BSLType.TEXT_DOCUMENT)
            self.assertEqual(vm.execute('d.lInEcOuNt()'), D(0))
            self.assertEqual(vm.execute('String(d)'), 'ТекстовыйДокумент')
            self.assertEqual(vm.execute('String(TypeOf(d))'), 'Текстовый документ')
            self.assertIs(type(vm.execute(f'New("{name}")')), BSLTextDocument)
            self.assertIs(type(vm.execute(f'New(Type("{name}"))')), BSLTextDocument)
        self.assertIs(type_of(self.doc), type_by_name('TextDocument'))
        with self.assertRaises(ValueError): type_by_name('Текстовый документ')

    def test_argument_arity_and_no_implicit_text_conversion(self):
        vm = Interpreter(lambda _: None)
        vm.execute('d = New TextDocument(); d.SetText("A");')
        for code in ('New TextDocument(Undefined)', 'd.SetText()', 'd.AddLine()',
                     'd.GetLine()', 'd.LineCount(1)', 'd.Clear(1)',
                     'd.InsertLine(1)', 'd.ReplaceLine(1)', 'd.DeleteLine()',
                     'd.SetText(1)', 'd.SetText(True)', 'd.SetText(Undefined)',
                     'd.InsertLine(1, False)', 'd.ReplaceLine(1, Null)'):
            with self.subTest(code=code), self.assertRaises(BSLError): vm.execute(code)
            self.assertEqual(vm.execute('d.GetText()'), 'A')

    def test_unmeasured_indices_fail_without_mutation(self):
        before = self.snapshot()
        for index in (D(-1), D('0.1'), D('NaN'), D('Infinity'), True, 1, '1', None):
            for method, args in ((self.doc.get_line, ()), (self.doc.insert_line, ('X',)),
                                 (self.doc.replace_line, ('X',)), (self.doc.delete_line, ())):
                with self.subTest(index=index, method=method.__name__), self.assertRaises((TypeError, ValueError)):
                    method(index, *args)
                self.assertEqual(self.snapshot(), before)

    def test_unmeasured_line_delimiters_are_local_errors_not_native_claims(self):
        before = self.snapshot()
        for value in ('X\rY', 'X\r\nY', 'X\n', '\n', '\r', 'X\r'):
            for method, args in ((self.doc.add_line, ()), (self.doc.insert_line, (D(1),)),
                                 (self.doc.replace_line, (D(1),))):
                with self.subTest(value=value, method=method.__name__), self.assertRaises(ValueError):
                    method(*args, value)
                self.assertEqual(self.snapshot(), before)
        # The same delimiters are supported as exact SetText input.
        self.doc.set_text('X\r\nY\rZ\n')
        self.assertEqual(self.snapshot(), ('X\r\nY\rZ\n', D(3), ['X', 'Y', 'Z']))

    def test_local_scalar_unicode_policy_rejects_lone_surrogates_atomically(self):
        before = self.snapshot()
        for value in ('\ud800', '\udfff', 'x\ud83d\ude00'):
            with self.assertRaises(ValueError): self.doc.set_text(value)
            self.assertEqual(self.snapshot(), before)
        self.doc.set_text('Ж😀e\u0301\u2028Z')
        self.assertEqual(self.doc.line_count(), D(1))
        self.assertEqual(self.doc.get_line(D(1)), 'Ж😀e\u0301\u2028Z')

    def test_bsl_text_edits_validate_unicode_without_python_character_loop(self):
        import sys
        from contextlib import closing
        from yadinassi.streams import text_documents

        source=('D.SetText(Input); D.AddLine(Input); D.InsertLine(1,Input); '
                'D.ReplaceLine(2,Input); Result=D.GetText();')
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.execute('D=New TextDocument;')
                plan=vm.prepare(source)
                for payload in ('a'*4096, 'ж'*4096, '漢é'*2048, '😀e\u0301'*1366, '\0\uffff\U0010ffff'):
                    with self.subTest(extensions=extensions, payload=payload[:4]):
                        vm.variables['input']=payload
                        calls={'ord':0,'encode':0}
                        def profile(frame,event,arg):
                            if event=='c_call' and frame.f_code.co_filename==text_documents.__file__:
                                if arg is ord:
                                    calls['ord']+=1
                                elif frame.f_code is text_documents._text.__code__ and getattr(arg,'__name__','')=='encode':
                                    calls['encode']+=1
                        previous=sys.getprofile()
                        try:
                            sys.setprofile(profile);vm.execute_prepared(plan)
                        finally:
                            sys.setprofile(previous)
                        self.assertEqual(vm.variables['result'],(payload+'\n')*3)
                        self.assertEqual(vm.execute('D.LineCount()'),D(3))
                        self.assertEqual(calls,{'ord':0,'encode':0 if payload.isascii() else 4})

    def test_bsl_raw_surrogate_rejection_does_not_mutate_document(self):
        from contextlib import closing
        for extensions in (False, True):
            with closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.execute('D=New TextDocument; D.SetText("kept"+Chars.CR+Chars.LF+"tail");')
                before=vm.variables['d'].get_text()
                for raw in ('\ud800','\udfff','x\ud83d\ude00'):
                    vm.variables['bad']=raw
                    for operation in ('SetText(Bad)','AddLine(Bad)',
                                      'InsertLine(1,Bad)','ReplaceLine(2,Bad)'):
                        with self.subTest(extensions=extensions, raw=raw, operation=operation):
                            with self.assertRaisesRegex(BSLError,'отдельные суррогаты'):
                                vm.execute('D.'+operation+';')
                            self.assertEqual(vm.variables['d'].get_text(),before)
                            self.assertEqual(vm.execute('D.LineCount()'),D(2))

    def test_new_crlf_edit_seams_are_rejected_without_collapsing_empty_lines(self):
        # These shapes are not in native44. Fail closed rather than infer the
        # platform's line-boundary handling from the raw concatenated text.
        for initial, method, args in (
                ('A\r', 'add_line', ('',)),
                ('A\rB', 'insert_line', (D(2), '')),
                ('A\rB', 'replace_line', (D(2), '')),
                ('A\rX\n\nB', 'delete_line', (D(2),))):
            self.doc.set_text(initial)
            before = self.snapshot()
            with self.subTest(method=method), self.assertRaises(ValueError):
                getattr(self.doc, method)(*args)
            self.assertEqual(self.snapshot(), before)
        # Keeping an already present CRLF is not the unmeasured seam case.
        self.doc.set_text('A\r\n')
        self.doc.add_line('')
        self.assertEqual(self.snapshot(), ('A\r\n\n', D(2), ['A', '']))

    def test_text_and_mutations_cross_former_size_and_line_limits(self):
        self.doc.set_text(('😀\n' * 100_000) + 'x' * 1_000_001)
        self.assertEqual(self.doc.line_count(), D(100_001))
        self.doc.add_line('final')
        self.assertEqual(self.doc.get_line(D(100_002)), 'final')
        self.doc.delete_line(D(100_001))
        self.assertEqual(self.doc.get_line(D(100_001)), 'final')

    def test_huge_integer_indices_never_expand_to_host_integers(self):
        huge = D('1e1000000')
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.traps[Inexact] = ctx.traps[Rounded] = True
            self.assertEqual(self.doc.get_line(huge), '')
            before = self.snapshot()
            self.doc.replace_line(huge, 'X')
            self.doc.delete_line(huge)
            self.assertEqual(self.snapshot(), before)
            self.doc.insert_line(huge, 'X')
        self.assertEqual(self.snapshot(), ('A\r\nB\nX\n', D(3), ['A', 'B', 'X']))

    def test_bsl_line_edits_scan_only_replacement_text_and_affected_line(self):
        import sys
        from contextlib import closing
        from yadinassi.streams.text_documents import _spans

        expected = ['x', 'q', 'r'] + ['H']*62 + ['tail'] + ['z']*8
        source = """
        For I=1 To 8 Do D.AddLine("z"); EndDo;
        D.InsertLine(2,"x");
        D.ReplaceLine(3,"q"+Chars.LF+"r");
        D.DeleteLine(1);
        Result=D.GetText(); Counted=D.LineCount();
        """
        for extensions in (False, True):
            with self.subTest(extensions=extensions), closing(Interpreter(allow_extensions=extensions)) as vm:
                vm.variables['input']='H\n'*64+'tail'
                vm.execute('D=New TextDocument; D.SetText(Input);')
                plan=vm.prepare(source)
                scanned=[]
                def capture(frame,event,result):
                    if event=='call' and frame.f_code is _spans.__code__:
                        scanned.append(frame.f_locals['text'])
                previous=sys.getprofile();sys.setprofile(capture)
                try:
                    vm.execute_prepared(plan)
                finally:
                    sys.setprofile(previous)
                self.assertEqual(vm.variables['result'],'\n'.join(expected)+'\n')
                self.assertEqual(vm.variables['counted'],D(len(expected)))
                document=vm.variables['d']
                self.assertEqual([document.get_line(D(i)) for i in range(1,len(expected)+1)],expected)
                self.assertEqual(document._spans,_spans(document.get_text()))
                self.assertEqual(scanned,['tail\nz\n']+['z\n']*7+['x\n','q\nr\n',''])

    def test_incremental_line_spans_match_full_parse_for_all_edit_seams(self):
        from yadinassi.streams.text_documents import _spans

        initial_texts = ('', 'A', 'A\r', 'A\n', 'A\r\n', '\n', '\r', '\r\n',
                         'A\rB', 'A\nB', 'A\r\nB', 'A\rX\n\nB', '\r\n\n\r',
                         'Ж😀e\u0301\r\nB\rC')
        payloads = ('', 'X', 'a\nb', '\nX', 'Ж😀e\u0301')
        for initial in initial_texts:
            spans = _spans(initial)
            edits = [('add_line', (payload,)) for payload in payloads]
            for index in range(len(spans)+3):
                edits.append(('delete_line',(D(index),)))
                edits.extend((method,(D(index),payload))
                             for method in ('insert_line','replace_line') for payload in payloads)
            for method,args in edits:
                with self.subTest(initial=initial,method=method,args=args):
                    self.doc.set_text(initial)
                    # Independent full-parse reference is intentionally retained
                    # for the test, not for runtime edits.
                    try:
                        getattr(self.doc,method)(*args)
                    except ValueError as exc:
                        self.assertIn('новый CRLF на границе',str(exc))
                        self.assertEqual(self.doc.get_text(),initial)
                    raw=self.doc.get_text()
                    parsed=_spans(raw)
                    self.assertEqual(self.doc._spans,parsed)
                    self.assertEqual(self.doc.line_count(),D(len(parsed)))
                    self.assertEqual([self.doc.get_line(D(i)) for i in range(1,len(parsed)+1)],
                                     [raw[a:b] for a,b,_ in parsed])

    def test_algorithmic_extensions_do_not_hardcode_captured_witnesses(self):
        # Generic bounded model beyond the original A/B/X/Y witnesses, not new
        # native measurements. Unchanged mixed separators survive every edit.
        self.doc.set_text('one\rtwo\nthree\r\nfour')
        self.doc.insert_line(D(3), 'alpha\nbeta')
        self.assertEqual(self.doc.get_text(), 'one\rtwo\nalpha\nbeta\nthree\r\nfour')
        self.doc.replace_line(D(2), 'changed')
        self.doc.delete_line(D(5))
        self.assertEqual(self.snapshot(), ('one\rchanged\nalpha\nbeta\nfour', D(5),
                                          ['one', 'changed', 'alpha', 'beta', 'four']))
        self.doc.delete_line(D(0))
        self.doc.insert_line(D(0), '')
        self.assertEqual(self.snapshot(), ('\n', D(1), ['']))

    def test_no_ui_properties_indexer_iteration_or_host_members(self):
        vm = Interpreter(lambda _: None)
        vm.execute('d = New TextDocument();')
        for code in ('d.Show()',
                     'd.ReadAsync("not-opened")', 'd.Text', 'd._text', 'd.Encoding',
                     'd.Text="X"', 'd[0]', 'd[0]="X"', 'For Each x In d Do EndDo;'):
            with self.subTest(code=code), self.assertRaises(BSLError): vm.execute(code)
        self.assertEqual(vm.execute('d.GetText()'), '')

    def test_codecs_descriptors_filled_and_context_transport_remain_closed(self):
        for value in (self.doc, BSLType.TEXT_DOCUMENT):
            with self.assertRaisesRegex(ValueError, 'ТекстовыйДокумент пока не поддерживается'):
                value_to_string_internal(value)
            with self.assertRaises((TypeError, ValueError)): xml_string(value)
            with self.assertRaises((TypeError, ValueError)): value_is_filled(value)
        for argument in ('TextDocument', 'ТекстовыйДокумент'):
            with self.assertRaises((TypeError, ValueError)): BSLTypeDescription(argument)
        kinds = BSLArray(); kinds.items = [BSLType.TEXT_DOCUMENT]
        with self.assertRaises((TypeError, ValueError)): BSLTypeDescription(kinds)
        vm = Interpreter(lambda _: None)
        vm.execute('&AtServer\nProcedure Reject(Val x)\nEndProcedure\nd=New TextDocument(); d.SetText("kept");')
        with self.assertRaises(BSLError): vm.execute('Reject(d);')
        vm.execute('a=New Array(); a.Add(d);')
        with self.assertRaises(BSLError): vm.execute('Reject(a);')
        vm.execute('&AtServer\nFunction GiveDocument()\nReturn New TextDocument();\nEndFunction')
        with self.assertRaises(BSLError): vm.execute('GiveDocument();')
        self.assertEqual(vm.execute('d.GetText()'), 'kept')

    def test_same_side_aliases_keep_one_mutable_document_without_properties(self):
        vm = Interpreter(lambda _: None)
        vm.execute('Procedure Fill(Val d) d.SetText("changed"); EndProcedure\n'
                   'd=New TextDocument(); a=d; Fill(d);')
        self.assertEqual(vm.execute('a.GetText()'), 'changed')
        vm.execute('d.Clear(); d.AddLine("again");')
        self.assertEqual(vm.execute('a.GetLine(1)'), 'again')

    def test_direct_line_indices_do_not_coerce_boolean_or_fraction(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        vm.execute('d=New TextDocument; d.SetText("A");')
        for index in ('True', '0.5', '-1'):
            for operation in ('GetLine({})', 'InsertLine({}, "B")',
                              'ReplaceLine({}, "B")', 'DeleteLine({})'):
                with self.subTest(index=index, operation=operation), self.assertRaises(BSLError):
                    vm.execute('d.' + operation.format(index) + ';')
                self.assertEqual(vm.execute('d.GetText()'), 'A')
        self.assertEqual(vm.execute('d.GetLine(1)'), 'A')


if __name__ == '__main__': unittest.main()
