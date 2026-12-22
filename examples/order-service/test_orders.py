"""Tiny editable local fixture for the first run. No private data or network."""
import unittest

from orders import total


class BasketTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(total([]), 0)

    def test_counts_items(self):
        self.assertEqual(total([(2500, 2), (1200, 3)]), 8600)

    def test_negative_quantity(self):
        with self.assertRaises(ValueError):
            total([(1400, -1)])
