"""Pure grammar tests: no SQL execution, native process or shared fixture."""
from pathlib import Path
import sys
import unittest
from decimal import Decimal
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yadinassi.db.query.query_parser import parse_query, Parameter, Predicate


class QueryParserTests(unittest.TestCase):
    def test_english_projection_alias_order_and_parameter(self):
        q = parse_query('SELECT TOP 15 P.Code AS ItemCode, P.Amount FROM Catalog.Products AS P '
                        'WHERE P.Amount >= &Minimum AND (P.Active = TRUE OR P.Text = "a""b") '
                        'ORDER BY P.Amount DESC, P.Code ASC')
        self.assertEqual((q.catalog, q.source_alias, q.limit), ('Products', 'P', 15))
        self.assertEqual(q.projections[0].alias, 'ItemCode')
        self.assertTrue(q.projections[0].explicit_alias)
        self.assertFalse(q.projections[1].explicit_alias)
        self.assertEqual(q.predicate.kind, 'and')
        self.assertEqual(q.predicate.terms[0].value, Parameter('Minimum'))
        self.assertEqual(q.predicate.terms[1].terms[1].value, 'a"b')
        self.assertEqual([x.descending for x in q.order], [True, False])

    def test_russian_and_precedence(self):
        q = parse_query('ВЫБРАТЬ Код КАК Артикул ИЗ Справочник.Товары '
                        'ГДЕ Код = "1" ИЛИ Число <> -1.25 И Флаг = ЛОЖЬ '
                        'УПОРЯДОЧИТЬ ПО Код УБЫВ')
        self.assertEqual(q.predicate.kind, 'or')
        self.assertIsInstance(q.predicate.terms[1], Predicate)
        self.assertEqual(q.predicate.terms[1].terms[0].value, Decimal('-1.25'))

    def test_unsupported_language_is_never_partially_accepted(self):
        variants = [
            'SELECT * FROM Catalog.Products',
            'SELECT Code FROM AccountingRegister.Balances',
            'SELECT Code FROM Catalog.Products, Catalog.Categories',
            'SELECT Code FROM Catalog.Products; SELECT Code FROM Catalog.Products',
            'DELETE FROM Catalog.Products',
            'SELECT Code FROM Catalog.Products WHERE Code = (SELECT Code FROM Catalog.Categories)',
            'SELECT Code FROM Catalog.Products WHERE Code LIKE "A%"',
            'SELECT P.Category.Parent.Code FROM Catalog.Products AS P',
        ]
        for text in variants:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_query(text)

    def test_reference_paths_and_existing_qualifiers_keep_all_segments(self):
        q = parse_query('SELECT P.Code, Category.Description, P.Category.Code AS CategoryCode '
                        'FROM Catalog.Products AS P ORDER BY Category.Description, CategoryCode')
        self.assertEqual(tuple(part.field.parts for part in q.projections),
                         (('P','Code'),('Category','Description'),('P','Category','Code')))
        self.assertEqual(tuple(part.alias for part in q.projections),
                         ('Code','Description','CategoryCode'))
        self.assertEqual(tuple(part.field.parts for part in q.order),
                         (('Category','Description'),('CategoryCode',)))
        q = parse_query('ВЫБРАТЬ П.Ссылка.Номер ИЗ Документ.Заказы КАК П')
        self.assertEqual(q.projections[0].field.parts, ('П','Ссылка','Номер'))
        self.assertEqual(q.projections[0].alias, 'Номер')

    def test_relational_extension_accepts_previously_unsupported_shapes(self):
        from yadinassi.db.query.query_parser import Aggregate, Field
        materialized = parse_query('SELECT Code INTO Temp FROM Catalog.Products')
        self.assertEqual(materialized.into, 'Temp')
        temporary = parse_query('SELECT Code FROM Temp')
        self.assertTrue(temporary.temporary)
        aggregate = parse_query('SELECT COUNT(Code) FROM Catalog.Products')
        self.assertIsInstance(aggregate.projections[0].field, Aggregate)
        joined = parse_query('SELECT P.Code FROM Catalog.Products AS P JOIN Catalog.Categories AS C ON P.Category=C.Ref')
        self.assertEqual(joined.joins[0].source.catalog, 'Categories')
        grouped = parse_query('SELECT Code FROM Catalog.Products GROUP BY Code')
        self.assertEqual(grouped.groups, (Field(('Code',)),))
        compared = parse_query('SELECT Code FROM Catalog.Products WHERE Code=Code')
        self.assertEqual(compared.predicate.value, Field(('Code',)))

    def test_document_family_and_section_remain_explicit(self):
        query = parse_query('SELECT D.Number FROM Document.Orders AS D JOIN Catalog.Orders AS C ON D.Number=C.Code')
        self.assertEqual((query.family, query.catalog), ('document', 'Orders'))
        self.assertEqual(query.joins[0].source.family, 'catalog')
        query = parse_query('ВЫБРАТЬ НомерСтроки ИЗ Документ.Orders.Lines')
        self.assertEqual((query.family, query.catalog, query.section), ('document', 'Orders', 'Lines'))
        for source in ('Document.Orders.Lines.Extra', 'Document.Orders()'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_query('SELECT Ref FROM ' + source)

    def test_information_register_family_rejects_virtual_tables(self):
        for family in ('InformationRegister', 'РегистрСведений'):
            query = parse_query('SELECT Key FROM '+family+'.Rates')
            self.assertEqual(query.family, 'information_register')
            self.assertIsNone(query.section)
            with self.assertRaises(ValueError): parse_query('SELECT Key FROM '+family+'.Rates.SliceLast')

    def test_duplicate_projection_and_invalid_top(self):
        for text in ('SELECT Code, Code FROM Catalog.Products',
                     'SELECT Code AS X, Description AS x FROM Catalog.Products',
                     *('SELECT TOP '+n+' Code FROM Catalog.Products' for n in ('0','1.1','-1'))):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_query(text)

    def test_large_explicit_top_is_not_capped(self):
        self.assertEqual(parse_query('SELECT TOP 10001 Code FROM Catalog.Products').limit, 10001)

    def test_number_precision_and_host_types(self):
        with self.assertRaises(TypeError): parse_query(object())
        for text in (' ' * 70000,
                     'SELECT Code FROM Catalog.Products WHERE Amount = '+'1'*10000):
            with self.assertRaises(ValueError): parse_query(text)

    def test_query_nesting_beyond_old_quotas(self):
        arithmetic = '(' * 48 + 'Amount' + ')' * 48
        predicate = '(' * 48 + 'Code = "x"' + ')' * 48
        plan = parse_query(f'SELECT {arithmetic} AS Amount FROM Catalog.Products WHERE {predicate}')
        self.assertEqual(plan.projections[0].field.parts, ('Amount',))
        self.assertEqual(plan.predicate.value, 'x')
        query = 'SELECT Code FROM Catalog.Products'
        for _ in range(10):
            query = f'SELECT Code FROM ({query}) AS Nested'
        self.assertIsNotNone(parse_query(query))


if __name__ == '__main__': unittest.main()
