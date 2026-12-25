import unittest
import test_source_catalog_definitions as catalog
import test_source_document_records as fixture

NUMBER = ('<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers>'
          '<v8:Digits>4</v8:Digits><v8:FractionDigits>0</v8:FractionDigits>'
          '<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>')

class SourceNumericMembershipTests(unittest.TestCase):
    setUp = fixture.SourceDocumentRecordTests.setUp
    run_app = fixture.SourceDocumentRecordTests.run_app

    def run_query(self, operator, argument, preparation=''):
        statement = 'SELECT CalendarYear FROM Document.Invoice WHERE CalendarYear ' + operator + ' (&Years) ORDER BY CalendarYear'
        _, out = self.run_app('''
            A=Documents.Invoice.CreateDocument(); A.Number="A"; A.Date=Date(2026,1,1); A.CalendarYear=2026.0; A.Write();
            B=Documents.Invoice.CreateDocument(); B.Number="B"; B.Date=Date(2027,1,1); B.CalendarYear=2027.0; B.Write();
            Years=New Array; Years.Add(2027);
            ''' + preparation + '''
            Q=New Query("''' + statement + '''");
            Q.SetParameter("Years",''' + argument + ''');
            S=Q.Execute().Select();
            While S.Next() Do Message(S.CalendarYear=2027); EndDo;
        ''', children=catalog.attribute("CalendarYear", NUMBER))
        return out

    def test_package_numeric_membership(self):
        _,out=self.run_app(
            'D=Documents.Invoice.CreateDocument(); D.Number="A"; D.Date=Date(2027,1,1); '
            'D.CalendarYear=2027; D.Write(); Years=New Array; Years.Add(2027); '
            'Q=New Query("SELECT CalendarYear INTO YearsTable FROM Document.Invoice; '
            'SELECT CalendarYear FROM YearsTable WHERE CalendarYear IN (&Years)"); '
            'Q.SetParameter("Years",Years); S=Q.Execute().Select(); '
            'While S.Next() Do Message(S.CalendarYear=2027); EndDo;',
            children=catalog.attribute("CalendarYear", NUMBER))
        self.assertEqual(out,['Да'])

    def test_scalar_control(self):
        self.assertEqual(self.run_query('IN','2027'), ['Да'])

    def test_array_parenthesized(self):
        self.assertEqual(self.run_query('IN','Years'), ['Да'])

    def test_fixed_array_parenthesized_not_in(self):
        self.assertEqual(self.run_query('НЕ В','New FixedArray(Years)'), ['Нет'])

    def test_empty_array_membership(self):
        self.assertEqual(self.run_query('IN', 'New Array'), [])

    def test_empty_array_not_in(self):
        self.assertEqual(self.run_query('NOT IN', 'New Array'), ['Нет', 'Да'])

    def test_mixed_array_rejected(self):
        from yadinassi.types.errors import BSLError
        with self.assertRaisesRegex(BSLError, 'IN requires exact operand types'):
            self.run_query('IN', 'Years', 'Years.Add(True);')

    def test_decimal_and_integer_elements(self):
        self.assertEqual(self.run_query('IN', 'Years', 'Years.Add(2026.0); Years.Add(2027);'),
                         ['Нет', 'Да'])
