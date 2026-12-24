"""Section transfer through a startup module of an imported configuration."""
import unittest

import test_source_document_sections as fixture
import test_source_record_enums as enums


class SourceSectionTransferTests(unittest.TestCase):
    setUp = fixture.SourceDocumentSectionTests.setUp
    run_body = fixture.SourceDocumentSectionTests.run_body
    app = enums.SourceRecordEnumTests.app

    def test_detached_round_trip_between_documents(self):
        _, out = self.run_body("""
            A=D.Lines.Add(); A.Flag=True;
            B=D.Lines.Add(); B.Flag=False;
            D.Write();
            Target=Documents.Invoice.CreateDocument();
            Target.Number="B"; Target.Date=Date(2026,1,1);
            Old=Target.Lines.Add(); Old.Flag=False;
            Target.Write();
            T=D.Lines.Выгрузить();
            Message(T.Columns.Flag.ValueType.ContainsType(Type("Boolean")));
            A.Flag=False;
            T.Columns.Add("NotInTarget");
            Target.Lines.Загрузить(T);
            T.Get(0).Flag=False;
            Message(Target.Lines.Count());
            Message(Target.Lines.Get(0).Flag);
            Message(Target.Lines.Get(1).Flag);
            Try Message(Old.Flag); Except Message("detached"); EndTry;
            Unchanged=Target.Ref.GetObject();
            Message(Unchanged.Lines.Count());
            Target.Write();
            Saved=Target.Ref.GetObject();
            Message(Saved.Lines.Count());
            Message(Saved.Lines.Get(0).Flag);
        """)
        self.assertEqual(out, ['Да', '2', 'Да', 'Нет', 'detached', '1', '2', 'Да'])

    def test_load_accepts_integral_bsl_number_from_untyped_table(self):
        import test_source_catalog_definitions as catalog

        number_type = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
                       '<v8:Digits>6</v8:Digits><v8:FractionDigits>2</v8:FractionDigits>'
                       '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')
        children = fixture.SECTION.replace(
            '</ChildObjects>',
            catalog.attribute('Amount', number_type) + '</ChildObjects>',
        )
        _, out = self.run_body("""
            T=New ValueTable; T.Columns.Add("fLAg"); T.Columns.Add("aMOUNT");
            A=T.Add(); A.Flag=True; A.Amount=3+4;
            B=T.Add(); B.Flag=False; B.Amount=-2.25;
            D.Lines.Load(T);
            Message(D.Lines[0].Amount=7 And D.Lines[0].Flag);
            Message(D.Lines[1].Amount=-2.25 And Not D.Lines[1].Flag);
            D.Write(); O=D.Ref.GetObject();
            Message(O.Lines[0].Amount=7 And O.Lines[1].Amount=-2.25);
            Typed=O.Lines.Unload();
            O.Lines.Загрузить(Typed);
            Message(O.Lines[0].Amount=7 And O.Lines[1].Amount=-2.25);
            Old=O.Lines[0];
            T.Clear(); R=T.Add(); R.Flag=True; R.Amount=True;
            Try O.Lines.Загрузить(T); Except Message("boolean"); EndTry;
            R.Amount="7";
            Try O.Lines.Load(T); Except Message("string"); EndTry;
            R.Amount=10000;
            Try O.Lines.Load(T); Except Message("range"); EndTry;
            Message(O.Lines.Count()=2 And Old.Amount=7);
        """, children=children)
        self.assertEqual(out, ['Да'] * 4 + ['boolean', 'string', 'range', 'Да'])

    def test_failed_load_keeps_original_rows(self):
        _, out = self.run_body("""
            Old=D.Lines.Add(); Old.Flag=True;
            T=New ValueTable; T.Columns.Add("fLAg");
            T.Add().fLAg=False; T.Add().fLAg="wrong";
            Try D.Lines.Load(T); Except Message("invalid"); EndTry;
            Message(D.Lines.Count()); Message(Old.Flag);
            T.Clear(); T.Add().fLAg=False; D.Lines.Load(T);
            Message(D.Lines.Get(0).Flag);
        """)
        self.assertEqual(out, ['invalid', '1', 'Да', 'Нет'])

    def test_typed_enum_and_empty_reference_survive_transfer(self):
        _, out = enums.SourceRecordEnumTests.run_body(self, fixture.CREATE + """
            D.Lines.Add().Choice=Enums.State.Active;
            D.Lines.Add().Choice=Enums.State.EmptyRef();
            T=D.Lines.Unload();
            Message(T.Columns.Choice.ValueType.ContainsType(Type("EnumRef.State")));
            D.Lines.Load(T);
            Message(D.Lines[0].Choice=Enums.State.Active);
            Message(D.Lines[1].Choice.IsEmpty());
        """, 'section')
        self.assertEqual(out, ['Да', 'Да', 'Да'])

    def test_loading_empty_table_clears_section(self):
        _, out = self.run_body("""
            T=D.Lines.Unload();
            D.Lines.Add().Flag=True;
            D.Lines.Load(T);
            Message(D.Lines.Count());
        """)
        self.assertEqual(out, ['0'])

    def test_projected_unload_leaves_unselected_fields_unread(self):
        import test_source_catalog_definitions as catalog

        children = fixture.SECTION.replace(
            '</ChildObjects>',
            catalog.attribute('Other') + '</ChildObjects>',
        )
        _, out = self.run_body("""
            D.Lines.Add().Flag=True;
            D.Lines.Add().Flag=False;
            T=D.Lines.Выгрузить(,"fLaG");
            Message(T.Columns.Count());
            Message(T.Columns.Flag.ValueType.ContainsType(Type("Boolean")));
            Message(T.Get(0).Flag);
            Message(T.Get(1).Flag);
            T.Get(0).Flag=False;
            Message(D.Lines.Get(0).Flag);
        """, children=children)
        self.assertEqual(out, ['1', 'Да', 'Да', 'Нет', 'Да'])

    def test_projected_unload_resolves_columns_before_reading_rows(self):
        import test_source_catalog_definitions as catalog

        children = fixture.SECTION.replace(
            '</ChildObjects>',
            catalog.attribute('Other') + '</ChildObjects>',
        )
        _, out = self.run_body("""
            T=D.Lines.Unload(," Other, Flag ");
            Message(T.Columns.Get(0).Name);
            Message(T.Columns.Get(1).Name);
            Message(T.Count());
            Try T=D.Lines.Unload(,"Unknown"); Except Message("unknown"); EndTry;
            Try T=D.Lines.Unload(,"Flag,FLAG"); Except Message("duplicate"); EndTry;
        """, children=children)
        self.assertEqual(out, ['Other', 'Flag', '0', 'unknown', 'duplicate'])
