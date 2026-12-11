from decimal import Decimal
import unittest

from pool_lens import comparison, parse, render


MINT = 'So11111111111111111111111111111111111111112'


def pool(address, *, base=True, price='2', reserve='3', dex='test'):
    mint = 'solana_' + MINT
    left, right = (mint, 'other') if base else ('other', mint)
    return {
        'attributes': {'address': address, 'base_token_price_usd': price if base else '900',
                       'quote_token_price_usd': price if not base else '900', 'reserve_in_usd': reserve},
        'relationships': {'base_token': {'data': {'id': left}}, 'quote_token': {'data': {'id': right}},
                          'dex': {'data': {'id': dex}}},
    }


class PoolLensTest(unittest.TestCase):
    def test_weighted_reference_and_token_side(self):
        rows, excluded = parse({'data': [pool('A' * 32, price='1'),
                                         pool('B' * 32, base=False, price='2', reserve='7')]}, MINT)
        self.assertEqual(comparison(rows), (Decimal(10), Decimal(2)))
        self.assertEqual(rows[0][2], Decimal(2))
        self.assertFalse(excluded)

    def test_duplicate_and_wrong_mint_are_not_counted(self):
        selected = pool('A' * 32)
        wrong = pool('B' * 32)
        wrong['relationships']['base_token']['data']['id'] = 'solana_' + MINT.lower()
        rows, excluded = parse({'data': [selected, selected, wrong, pool('C' * 32, price='NaN')]}, MINT)
        self.assertEqual(len(rows), 1)
        self.assertEqual(sum(excluded.values()), 3)
        self.assertIsNone(comparison(rows)[1])

    def test_zero_reserve_cannot_supply_reference(self):
        rows, _ = parse({'data': [pool('A' * 32, reserve='0'), pool('B' * 32, reserve='0')]}, MINT)
        self.assertEqual(comparison(rows), (0, None))

    def test_remote_text_is_escaped(self):
        rows, excluded = parse({'data': [pool('A' * 32, dex='<img onerror="x">')]}, MINT)
        doc = render(rows, excluded, MINT, '<untrusted>', 'now')
        self.assertNotIn('<img', doc)
        self.assertIn('&lt;img', doc)
        self.assertIn('&lt;untrusted&gt;', doc)
        self.assertIn('Unavailable', doc)

    def test_invalid_payload_and_empty_are_distinct(self):
        with self.assertRaises(ValueError):
            parse({'error': 'blocked'}, MINT)
        rows, excluded = parse({'data': []}, MINT)
        self.assertIn('No usable pools', render(rows, excluded, MINT, 'fixture', 'no capture'))


if __name__ == '__main__':
    unittest.main()
