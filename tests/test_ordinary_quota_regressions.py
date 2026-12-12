from decimal import Decimal
from types import SimpleNamespace
import unittest

from yadinassi.db.query.queries import BSLQuery
from yadinassi.forms.reference_choice_pages import ChoicePages


class OrdinaryQuotaRegressions(unittest.TestCase):
    def test_query_accepts_more_than_128_distinct_parameters(self):
        query = BSLQuery(None, 'SELECT 1')
        for i in range(257):
            query.set_parameter(f'p{i}', Decimal(i))
        query.set_parameter('P0', Decimal(7))
        self.assertEqual((len(query._parameters), query._parameters['p0']), (257, Decimal(7)))
        with self.assertRaises(ValueError):
            query.set_parameter('invalid name', Decimal(0))

    def test_picker_can_turn_more_than_1024_times_without_reusing_a_cursor(self):
        page = ChoicePages(tuple(SimpleNamespace(key=i, values=(str(i), str(i)))
                                 for i in range(33)), full=True)
        for index in range(1030):
            navigation = page.project()[2]
            cursor = navigation['next' if index % 2 == 0 else 'previous']
            page.turn(cursor)
            page.project()
            with self.assertRaisesRegex(ValueError, 'retired'):
                page.turn(cursor)
        self.assertEqual(page.page, 1)
