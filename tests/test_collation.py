"""Fixed UCA baseline invariants; only the owner fixture asserts native parity."""

from hashlib import sha256
from itertools import product
from pathlib import Path
import unittest
from unittest.mock import patch

import pyuca

from yadinassi import BSLError, Interpreter
from yadinassi.text.collation import (
    TABLE_NAME, TABLE_SHA256, _collator, normalized_sort_key, string_key,
)
from yadinassi.numeric.numbers import minimum, maximum


class CollationTests(unittest.TestCase):
    def test_selected_table_hash_and_explicit_version(self):
        self.assertEqual(sha256(Path(pyuca.__file__).with_name(TABLE_NAME).read_bytes()).hexdigest(),
                         TABLE_SHA256)
        self.assertEqual(_collator().UCA_VERSION, '10.0.0')

    def test_shared_relational_operators(self):
        vm = Interpreter()
        for lower, upper in [('a', 'A'), ('Aa', 'az'), ('е', 'ё'), ('я', 'Я')]:
            vm.variables.update(left=lower, right=upper)
            for expression in ('left < right', 'left <= right', 'right > left',
                               'right >= left', 'left <> right'):
                self.assertTrue(vm.execute(expression))
            self.assertFalse(vm.execute('(left = right)'))
            self.assertEqual(vm.execute('Min(left, right)'), lower)

    def test_order_invariants(self):
        values = ['', 'a', 'A', 'aa', 'az', 'Aa', 'е', 'ё', 'я', 'Я', '10', '2',
                  'é', 'e\u0301', '\x00', '🙂']
        keys = [string_key(value) for value in values]
        for a in keys:
            self.assertEqual(a, a)
            self.assertFalse(a < a)
        for a, b in product(keys, repeat=2):
            self.assertEqual(a < b, b > a)
            self.assertEqual(a <= b and b <= a, a == b)
        for a, b, c in product(keys, repeat=3):
            if a <= b and b <= c:
                self.assertLessEqual(a, c)

    def test_key_equivalence_keeps_exact_equality_separate(self):
        # UCA behavior, not a claim about unprobed native canonical equivalents.
        vm = Interpreter()
        for a, b in [('é', 'e\u0301'), ('', '\x00')]:
            self.assertEqual(string_key(a), string_key(b))
            vm.variables.update(a=a, b=b)
            self.assertFalse(vm.execute('(a = b)'))
            self.assertTrue(vm.execute('a <= b'))
            self.assertTrue(vm.execute('a >= b'))
            for function in (minimum, maximum):
                self.assertIs(function(a, b), a)
                self.assertIs(function(b, a), b)

    def test_long_text_and_no_input_cache(self):
        self.assertIs(_collator(), _collator())
        self.assertEqual(_collator.cache_info().maxsize, 1)
        self.assertFalse(hasattr(string_key, 'cache_info'))
        text = 'á' * 20_000
        self.assertEqual(string_key(text), string_key('a\u0301' * 20_000))
        vm = Interpreter()
        vm.variables['large'] = text
        self.assertEqual(vm.execute('Min(large)'), text)
        self.assertEqual(vm.execute('Max("", large)'), text)
        self.assertTrue(vm.execute('large < "b"'))
        self.assertTrue(vm.execute('(large = large)'))

    def test_shared_cursor_matches_both_pinned_collation_tables(self):
        from yadinassi.collections.value_table_collation import _collator as table_collator
        from random import Random
        from unicodedata import normalize
        random = Random(1906)
        alphabet = (' aAAéáыйёİß\x00😀\u0345\u0315\u0300\u0301'
                    '\u3099\u0e40\u0e01\u0eb0\u0ec4\u0e9a'
                    '\u0378\ud800\udc00\ue000\u4e00\U00020000\U0010ffff')
        for collator in (_collator(), table_collator()):
            for _ in range(1000):
                text = ''.join(random.choices(alphabet, k=random.randrange(40)))
                normalized = normalize('NFD', text)
                expected = collator.sort_key(text)
                self.assertEqual(normalized_sort_key(collator, normalized), expected)
                second_separator = expected.index(0, expected.index(0) + 1)
                self.assertEqual(normalized_sort_key(collator, normalized, caseless=True),
                                 expected[:second_separator])

    def test_rejects_modified_table(self):
        _collator.cache_clear()
        try:
            with patch('yadinassi.text.collation.Path.read_bytes', return_value=b'changed'):
                with self.assertRaisesRegex(ValueError, 'таблица'):
                    string_key('a')
                with self.assertRaises(BSLError):
                    Interpreter().execute('Min("a", "b")')
            with patch('yadinassi.text.collation.Path.read_bytes', side_effect=OSError('missing')):
                output = []
                Interpreter(output=output.append).execute(
                    'Try Max("a", "b"); Except Message("caught"); EndTry;')
                self.assertEqual(output, ['caught'])
        finally:
            _collator.cache_clear()


if __name__ == '__main__':
    unittest.main()
