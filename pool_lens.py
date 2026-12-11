"""Generate a local, read-only report of price dispersion across Solana pools."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html import escape
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ADDRESS = re.compile(r'[1-9A-HJ-NP-Za-km-z]{32,44}')
BASES = {
    'demo': ('https://api.coingecko.com/api/v3/onchain', 'x-cg-demo-api-key'),
    'pro': ('https://pro-api.coingecko.com/api/v3/onchain', 'x-cg-pro-api-key'),
    'public': ('https://api.geckoterminal.com/api/v2', None),
}
SOURCES = {
    'demo': 'CoinGecko API (Demo) · onchain pools on Solana',
    'pro': 'CoinGecko API (Pro/Analyst) · onchain pools on Solana',
    'public': 'GeckoTerminal public API by CoinGecko (keyless, rate-limited) · onchain pools on Solana',
}
RPC_DEFAULT = 'https://api.mainnet-beta.solana.com'
IDLE_GAP = Decimal('0.05')
PROGRAMS = {  # owner program of a pool account -> label (unknown owners are shown by address)
    'Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB': 'Meteora Dynamic AMM',
    'LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo': 'Meteora DLMM',
    '675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8': 'Raydium AMM v4',
    'CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK': 'Raydium CLMM',
    'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C': 'Raydium CPMM',
    'whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc': 'Orca Whirlpools',
}


def _open(request, what):
    for attempt in range(4):
        try:
            with urlopen(request, timeout=20) as result:
                body = result.read(4_000_001)
            break
        except HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                wait = exc.headers.get('Retry-After', '') if exc.headers else ''
                time.sleep(min(int(wait), 90) if wait.isdigit() else 20 * (attempt + 1))
                continue
            raise ValueError(f'{what} returned HTTP {exc.code}. Check access or rate limit.') from None
        except URLError:
            raise ValueError(f'Could not reach {what}. No replacement values were generated.') from None
    if len(body) > 4_000_000:
        raise ValueError('Unexpected response size.')
    return json.loads(body)


def get(path, tier):
    """GET a CoinGecko onchain path (e.g. /networks/solana/...) for the chosen tier."""
    base, header = BASES[tier]
    key = os.environ.get('COINGECKO_API_KEY')
    if header and not key:
        raise ValueError('Set COINGECKO_API_KEY locally, or use --tier public. The key is never stored in reports.')
    request = Request(base + path, headers={'Accept': 'application/json', 'User-Agent': 'pool-lens/1.0'})
    if header:
        request.add_unredirected_header(header, key)
    return _open(request, 'CoinGecko')


def fetch(mint, tier):
    return get(f'/networks/solana/tokens/{mint}/pools?page=1', tier)


def token_prices(mints, tier):
    """CoinGecko's aggregated onchain USD price per mint, from one Token Price by Token Addresses call."""
    prices = {}
    for i in range(0, len(mints), 30):  # the endpoint takes a bounded list of addresses per call
        payload = get(f'/simple/networks/solana/token_price/{",".join(mints[i:i + 30])}', tier)
        prices.update(((payload.get('data') or {}).get('attributes') or {}).get('token_prices') or {})
    return {m: number(prices.get(m)) for m in mints}


def discover(count, tier, pause=0.0):
    """Token mints from CoinGecko's Top Pools by Network on Solana, skipping SOL and major stablecoins."""
    skip = {'So11111111111111111111111111111111111111112', 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v',
            'Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB'}
    found = []
    for page in range(1, 11):
        if page > 1:
            time.sleep(pause)
        payload = get(f'/networks/solana/pools?page={page}&include=base_token', tier)
        names = {t.get('id'): (t.get('attributes') or {}).get('symbol') for t in payload.get('included') or []}
        for row in payload.get('data') or []:
            tid = (((row.get('relationships') or {}).get('base_token') or {}).get('data') or {}).get('id', '')
            mint = tid.removeprefix('solana_')
            if ADDRESS.fullmatch(mint) and mint not in skip and mint not in {m for _, m in found}:
                found.append((str(names.get(tid) or mint[:6]), mint))
            if len(found) >= count:
                return [{'symbol': s, 'mint': m} for s, m in found]
        if not payload.get('data'):
            break
    return [{'symbol': s, 'mint': m} for s, m in found]


def rpc(method, params, url):
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
    request = Request(url, data=body, headers={'Content-Type': 'application/json', 'User-Agent': 'pool-lens/1.0'})
    reply = _open(request, 'Solana RPC')
    if 'error' in reply:
        raise ValueError(f'Solana RPC error: {reply["error"].get("message", "unknown")}')
    return reply.get('result')


def onchain(address, url=None):
    """Read a pool account straight from Solana: owner program and time of its latest signature."""
    url = url or os.environ.get('SOLANA_RPC_URL') or RPC_DEFAULT
    info = rpc('getAccountInfo', [address, {'encoding': 'base64', 'dataSlice': {'offset': 0, 'length': 0}}], url)
    value = (info or {}).get('value')
    if not value:
        return {'exists': False, 'owner': None, 'program': None, 'last': None}
    sigs = rpc('getSignaturesForAddress', [address, {'limit': 1}], url) or []  # latest signature, failed or not
    stamp = sigs[0].get('blockTime') if sigs else None
    owner = value.get('owner')
    return {'exists': True, 'owner': owner, 'program': PROGRAMS.get(owner),
            'last': datetime.fromtimestamp(stamp, timezone.utc) if stamp else None}


def number(value, *, allow_zero=False):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return n if n.is_finite() and (n > 0 or allow_zero and n == 0) else None


def parse(payload, mint):
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        raise ValueError('Expected a CoinGecko-style pool response with a data array.')
    excluded = Counter()
    rows = []
    seen = set()
    key = 'solana_' + mint
    for row in payload['data']:
        try:
            attrs, rel = row['attributes'], row['relationships']
            address = attrs['address']
            base, quote = (rel[field]['data']['id'] for field in ('base_token', 'quote_token'))
            if (base == key) == (quote == key) or not ADDRESS.fullmatch(address):
                excluded['wrong mint or pool identifier'] += 1
                continue
            side = 'base' if base == key else 'quote'
            price = number(attrs.get(f'{side}_token_price_usd'))
            reserves = number(attrs.get('reserve_in_usd'), allow_zero=True)
            volumes = attrs.get('volume_usd') or {}
            volume = number(volumes.get('h24'), allow_zero=True)
            dex = rel['dex']['data']['id']
        except (KeyError, TypeError, AttributeError):
            excluded['incomplete pool record'] += 1
            continue
        if address in seen:
            excluded['duplicate pool'] += 1
            continue
        if price is None or reserves is None:
            excluded['missing USD price or reserves'] += 1
            continue
        seen.add(address)
        rows.append((address, str(dex), price, reserves, volume, str(attrs.get('name') or '')))
    return sorted(rows, key=lambda r: (-r[3], r[0])), excluded


def comparison(rows):
    total = sum((row[3] for row in rows), Decimal(0))
    positive = sorted((row for row in rows if row[3] > 0), key=lambda row: row[2])
    running = Decimal(0)
    reference = None
    for row in positive:
        running += row[3]
        if running * 2 >= total:
            reference = row[2]
            break
    return total, reference if len(positive) >= 2 else None


def is_idle(volume, diff):
    """Reported 24h volume is exactly zero (not missing) and the price is more than 5% from the reference."""
    return volume is not None and volume == 0 and diff is not None and abs(diff) > IDLE_GAP


def ago(when, now):
    if when is None:
        return 'no transaction found'
    days = (now - when).days
    return f'{when:%Y-%m-%d} ({days} days ago)' if days >= 1 else f'{when:%Y-%m-%d %H:%M} UTC (today)'


def render(rows, excluded, mint, source, captured, *, cg_price=None, checks=None, now=None):
    checks, now = checks or {}, now or datetime.now(timezone.utc)
    total, reference = comparison(rows)
    pct = lambda x: 'Unavailable' if x is None else f'{x * 100:.2f}%'
    fmt = lambda x: 'Unavailable' if x is None else f'${x:,.7g}'
    usd = lambda x: 'Unavailable' if x is None else f'${x:,.2f}'
    columns = ('DEX', 'USD price', 'vs. reference', 'vs. CoinGecko price', 'USD reserves', 'Sample reserve share',
               '24h volume', 'Pool')
    stats, notes = [], []
    for address, dex, price, reserves, volume, *_ in rows:
        share = reserves / total if total else None
        diff = price / reference - 1 if reference is not None else None
        cg_diff = price / cg_price - 1 if cg_price else None
        flag = ' <mark>idle</mark>' if is_idle(volume, diff) else ''
        share_bar = '' if share is None else f'<meter min="0" max="1" value="{share:.7f}"></meter> '
        cells = (escape(dex), fmt(price), pct(diff) + flag, pct(cg_diff), usd(reserves), share_bar + pct(share),
                 usd(volume), f'<a href="https://www.geckoterminal.com/solana/pools/{address}">{address[:8]}…</a>')
        stats.append('<tr>' + ''.join(f'<td data-label="{column}">{cell}</td>' for column, cell in zip(columns, cells)) + '</tr>')
        if address in checks:
            c = checks[address]
            where = escape(c['program'] or (c['owner'] or 'unknown program'))
            text = ('account not found on Solana' if not c['exists']
                    else f'owner program {where}; latest transaction signature on the pool: {escape(ago(c["last"], now))}')
            notes.append(f'<li><a href="https://solscan.io/account/{address}">{address[:8]}…</a> ({escape(dex)}, '
                         f'{fmt(price)}, {pct(diff)} vs. reference): {text}</li>')
    counts = '; '.join(f'{k}: {v}' for k, v in sorted(excluded.items())) or 'none'
    top = pct(rows[0][3] / total) if rows and total else 'Unavailable'
    summary = f'{len(rows)} usable pools · top reserve share {top} · reference {fmt(reference)} · CoinGecko token price {fmt(cg_price)}'
    _, without_top = comparison(rows[1:])
    sensitivity = (without_top / reference - 1) if reference is not None and without_top is not None else None
    heading = ''.join(f'<th scope="col">{col}</th>' for col in columns)
    if not rows:
        stats.append('<tr><td colspan="8">No usable pools. No price inferred.</td></tr>')
    elif reference is None:
        notes.append('<li>Fewer than two pools report positive reserves, so no reference price is shown.</li>')
    checked = (f'<h2>Checked on Solana</h2><p>Flagged pools were read directly from a Solana RPC node '
               f'(<code>getAccountInfo</code> for the owner program, <code>getSignaturesForAddress</code> for the latest signature).</p><ul>{"".join(notes)}</ul>') if notes else ''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Pool Lens</title>
<style>body{{font:16px system-ui;background:#101d32;color:#edf6ff;max-width:80rem;margin:auto;padding:clamp(1rem,4vw,2rem)}}a{{color:#a5dcff}}h1{{font-size:clamp(2.1rem,5vw,4rem);margin:.2em 0}}h2{{margin-top:1.5em}}code{{overflow-wrap:anywhere}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}th,td{{padding:.7em;text-align:left;border-bottom:1px solid #4e668a}}caption{{text-align:left;padding:.7em 0;white-space:normal}}meter{{width:3em;accent-color:#85ead0}}mark{{background:#ffd479;color:#101d32;border-radius:.3em;padding:0 .3em;font-size:.8em}}li{{margin:.4em 0}}.summary{{background:#203a55;padding:1em;border-left:5px solid #85ead0}}small,.secondary{{color:#bfd3ee}}@media(max-width:48rem){{table,tbody,tr,td,caption{{display:block}}thead{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}tr{{border:1px solid #4e668a;border-radius:.4em;margin:.5em 0;padding:.5em}}td{{display:flex;justify-content:space-between;gap:.4em;padding:.35em;border:none;white-space:normal}}td::before{{content:attr(data-label);color:#bfd3ee}}}}</style></head>
<body><main><header><p>SOLANA · OBSERVED POOLS</p><h1>Pool Lens</h1><p>How much does one token's displayed USD price depend on which pool you cite?</p></header>
<p class="summary">{summary}<br><span class="secondary">Reference change without the largest pool: {pct(sensitivity)}</span></p><p>Mint <code>{escape(mint)}</code><br>Source: {escape(source)}<br>Snapshot: {escape(captured)}</p>
<section><table role="table"><caption>First-page results, sorted by reported USD reserves</caption><thead><tr>{heading}</tr></thead><tbody>{''.join(stats)}</tbody></table></section>
{checked}
<p>Excluded records: {escape(counts)}.</p><p><mark>idle</mark> marks a pool reporting exactly $0 of 24h volume whose price is more than 5% from the reference.</p><p><small>Reference = reserve-weighted median of the returned pools, shown only with at least two positive-reserve pools. "CoinGecko price" is CoinGecko's onchain token price at retrieval; it is largely derived from the same main pools, so it is a consistency check, not an independent source. Solana checks are run for idle pools with at least $10,000 in reported reserves. Reserve share covers only this returned page and does not measure executable depth. Reported pool prices are not trade quotes. The API retrieval time is not a per-pool update time.</small></p><p>Data provided by <a href="https://www.coingecko.com/en/api">CoinGecko</a>.</p></main></body></html>'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mint')
    p.add_argument('output', type=Path)
    p.add_argument('--tier', choices=BASES, default='demo')
    p.add_argument('--snapshot', type=Path, help='Read an existing JSON file; no API request')
    p.add_argument('--snapshot-label', default='Local JSON input (not verified as live data)')
    p.add_argument('--captured-at', help='Known ISO-8601 capture time with timezone for a local snapshot')
    p.add_argument('--no-onchain', action='store_true', help='Skip the Solana RPC check of flagged pools')
    args = p.parse_args()
    if not ADDRESS.fullmatch(args.mint):
        p.error('Expected a case-sensitive Solana mint address.')
    try:
        cg_price = None
        if args.snapshot:
            raw = json.loads(args.snapshot.read_text(encoding='utf-8-sig'))
            source, snapshot_time = args.snapshot_label, 'Original capture time not supplied'
            if args.captured_at:
                instant = datetime.fromisoformat(args.captured_at)
                if instant.tzinfo is None:
                    raise ValueError('Capture time requires a UTC offset.')
                snapshot_time = instant.astimezone(timezone.utc).isoformat(timespec='seconds')
        else:
            raw = fetch(args.mint, args.tier)
            source = SOURCES[args.tier]
            snapshot_time = datetime.now(timezone.utc).isoformat(timespec='seconds')
            cg_price = token_prices([args.mint], args.tier).get(args.mint)
        rows, excluded = parse(raw, args.mint)
        _, reference = comparison(rows)
        checks = {}
        if not args.no_onchain and not args.snapshot:
            for r in rows:
                if r[3] >= Decimal(10_000) and is_idle(r[4], r[2] / reference - 1 if reference else None):
                    checks[r[0]] = onchain(r[0])
        with args.output.open('x', encoding='utf-8') as file:
            file.write(render(rows, excluded, args.mint, source, snapshot_time, cg_price=cg_price, checks=checks))
    except (ValueError, OSError) as exc:
        p.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
