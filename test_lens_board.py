from datetime import datetime, timezone
from decimal import Decimal
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError

import pool_lens
from lens_board import board, metrics
from pool_lens import parse
from test_pool_lens import MINT, pool


def with_volume(p, v):
    p['attributes']['volume_usd'] = {'h24': v}
    return p


class BoardTest(unittest.TestCase):
    def rows(self):
        return parse({'data': [with_volume(pool('A' * 32, price='100', reserve='90000'), '5'),
                               with_volume(pool('B' * 32, price='110', reserve='20000'), '0'),
                               pool('C' * 32, price='500', reserve='5000'),  # volume missing: not idle, not active
                               with_volume(pool('D' * 32, price='102', reserve='15000'), '3')]}, MINT)[0]

    def test_spread_uses_active_pools_and_idle_needs_zero_volume(self):
        m = metrics(self.rows(), Decimal('101'))
        self.assertEqual(m['reference'], Decimal(100))
        self.assertAlmostEqual(float(m['active_gap']), 0.02 * 15000 / 105000, places=9)
        self.assertAlmostEqual(float(m['material_gap']), 0.02)
        self.assertEqual([r[0] for r in m['idle']], ['B' * 32])
        self.assertAlmostEqual(float(m['ref_vs_cg']), 100 / 101 - 1)

    def test_single_pool_has_no_reference(self):
        m = metrics(parse({'data': [pool('A' * 32)]}, MINT)[0])
        self.assertIsNone(m['reference'])
        self.assertIsNone(m['active_gap'])

    def test_board_escapes_lists_failures_and_onchain_finding(self):
        rows = self.rows()
        entries = [{'symbol': '<b>X</b>', 'mint': MINT, 'file': 'token-1.html', 'm': metrics([]), 'error': 'HTTP 429'},
                   {'symbol': 'OK', 'mint': MINT, 'file': 'token-2.html', 'm': metrics(rows, Decimal(100))}]
        last = datetime(2026, 2, 20, tzinfo=timezone.utc)
        checks = {'B' * 32: {'exists': True, 'owner': 'Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB',
                             'program': 'Meteora Dynamic AMM', 'last': last}}
        doc = board(entries, 'fixture', 'now', checks, datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertNotIn('<b>X', doc)
        self.assertIn('HTTP 429', doc)
        self.assertIn('Meteora Dynamic AMM', doc)
        self.assertIn('2026-02-20 (294 days ago)', doc)


class NetworkTest(unittest.TestCase):
    def test_tier_headers_and_429_retry(self):
        seen = []

        def fake(request, timeout):
            seen.append(request)
            if len(seen) == 1:
                raise HTTPError(request.full_url, 429, 'slow down', {'Retry-After': '0'}, None)
            return io.BytesIO(b'{"data": []}')

        with mock.patch.object(pool_lens, 'urlopen', fake), mock.patch.object(pool_lens.time, 'sleep'), \
                mock.patch.dict('os.environ', {'COINGECKO_API_KEY': 'k'}):
            self.assertEqual(pool_lens.fetch(MINT, 'pro'), {'data': []})
        self.assertEqual(len(seen), 2)
        self.assertTrue(seen[1].full_url.startswith('https://pro-api.coingecko.com/api/v3/onchain/networks/solana/tokens/'))
        self.assertEqual(seen[1].unredirected_hdrs.get('X-cg-pro-api-key'), 'k')

    def test_public_tier_sends_no_key_and_token_price_parses(self):
        body = json.dumps({'data': {'attributes': {'token_prices': {MINT: '58.1'}}}}).encode()
        with mock.patch.object(pool_lens, 'urlopen', lambda r, timeout: (self.assertFalse(r.unredirected_hdrs), io.BytesIO(body))[1]), \
                mock.patch.dict('os.environ', {'COINGECKO_API_KEY': 'k'}):
            self.assertEqual(pool_lens.token_prices([MINT], 'public'), {MINT: Decimal('58.1')})

    def test_onchain_reads_owner_and_last_transaction(self):
        replies = iter([{'result': {'value': {'owner': 'Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB'}}},
                        {'result': [{'blockTime': 1771609505}]}])
        with mock.patch.object(pool_lens, '_open', lambda request, what: next(replies)):
            c = pool_lens.onchain('A' * 32, 'http://rpc')
        self.assertEqual(c['program'], 'Meteora Dynamic AMM')
        self.assertEqual(c['last'].date().isoformat(), '2026-02-20')


class ReplayTest(unittest.TestCase):
    def test_replay_rebuilds_without_network(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'run'
            src.mkdir()
            (src / 'token-1.json').write_text(json.dumps({'data': [with_volume(pool('A' * 32, price='100', reserve='90000'), '5'),
                                                                   with_volume(pool('B' * 32, price='130', reserve='20000'), '0')]}))
            (src / 'prices.json').write_text(json.dumps({MINT: '100'}))
            (src / 'checks.json').write_text(json.dumps({'B' * 32: {'exists': True, 'owner': 'x', 'program': None,
                                                                   'last': '2026-02-20T00:00:00+00:00'}}))
            (src / 'tokens.json').write_text(json.dumps([{'symbol': 'SOL', 'mint': MINT}]))
            (src / 'run.json').write_text(json.dumps({'captured': '2026-12-11T05:00:00+00:00', 'source': 'fixture'}))
            tokens = Path(tmp) / 't.json'
            tokens.write_text(json.dumps([{'symbol': 'SOL', 'mint': MINT}]))
            out = Path(tmp) / 'out'
            subprocess.run([sys.executable, str(here / 'lens_board.py'), str(tokens), str(out), '--tier', 'public',
                            '--replay', str(src)], check=True, capture_output=True, cwd=here)
            doc = (out / 'index.html').read_text(encoding='utf-8')
            self.assertIn('Replay of run', doc)
            self.assertIn('latest signature 2026-02-20', doc)


if __name__ == '__main__':
    unittest.main()
