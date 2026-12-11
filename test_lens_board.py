from decimal import Decimal
import unittest

from lens_board import board, metrics
from pool_lens import parse
from test_pool_lens import MINT, pool


class BoardTest(unittest.TestCase):
    def test_weighted_gap_and_material_filter(self):
        rows, _ = parse({'data': [pool('A' * 32, price='100', reserve='90000'),
                                  pool('B' * 32, price='110', reserve='10000'),
                                  pool('C' * 32, price='500', reserve='5')]}, MINT)
        m = metrics(rows)
        self.assertEqual(m['reference'], Decimal(100))
        self.assertGreater(m['weighted_gap'], 0)
        self.assertAlmostEqual(float(m['top_share']), 90000 / 100005, places=6)
        self.assertEqual(m['material_gap'], None)  # fixture pools report no 24h volume, so none is active
        self.assertEqual(m['idle_off'], 1)  # B: $10k reserves, no volume, 10% away

    def test_active_pool_counts_for_material_gap(self):
        a, b = pool('A' * 32, price='100', reserve='90000'), pool('B' * 32, price='110', reserve='10000')
        for p in (a, b):
            p['attributes']['volume_usd'] = {'h24': '5'}
        m = metrics(parse({'data': [a, b]}, MINT)[0])
        self.assertAlmostEqual(float(m['material_gap']), 0.10)
        self.assertEqual(m['idle_off'], 0)

    def test_single_pool_has_no_reference(self):
        rows, _ = parse({'data': [pool('A' * 32)]}, MINT)
        m = metrics(rows)
        self.assertIsNone(m['reference'])
        self.assertIsNone(m['weighted_gap'])

    def test_board_escapes_and_lists_failures(self):
        entries = [{'symbol': '<b>X</b>', 'mint': MINT, 'file': 'token-1.html', 'm': metrics([]), 'error': 'HTTP 429'}]
        doc = board(entries, 'fixture', 'now')
        self.assertNotIn('<b>X', doc)
        self.assertIn('HTTP 429', doc)


if __name__ == '__main__':
    unittest.main()
