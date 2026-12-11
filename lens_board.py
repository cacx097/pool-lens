"""Rank several Solana tokens by how much their quoted USD price depends on the pool you cite.

For each mint, one CoinGecko onchain request (Top Pools by Token Address) is made. The board
writes one Pool Lens report per token and an index page that ranks tokens by reserve-weighted
price dispersion. Nothing is signed or sent onchain; the program only reads.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
import json
import os
from pathlib import Path
import time

from pool_lens import ADDRESS, BASES, SOURCES, comparison, fetch, parse, render

MATERIAL = Decimal(10_000)  # pools below this USD reserve are listed but not used for the "material gap"
IDLE_GAP = Decimal('0.05')  # an idle pool (no reported 24h volume) this far from the reference is flagged


def metrics(rows):
    """Return dispersion metrics for one token's usable pools, or None values when unavailable."""
    total, reference = comparison(rows)
    out = {'pools': len(rows), 'reserves': total, 'reference': reference,
           'weighted_gap': None, 'material_gap': None, 'top_share': None, 'sensitivity': None, 'idle_off': 0}
    if rows and total:
        out['top_share'] = rows[0][3] / total
    if reference is None or not total:
        return out
    out['weighted_gap'] = sum(abs(r[2] / reference - 1) * r[3] for r in rows) / total
    material = [abs(r[2] / reference - 1) for r in rows if r[3] >= MATERIAL and r[4]]
    out['material_gap'] = max(material) if material else None
    out['idle_off'] = sum(1 for r in rows if r[3] >= MATERIAL and not r[4] and abs(r[2] / reference - 1) > IDLE_GAP)
    _, without_top = comparison(rows[1:])
    if without_top is not None:
        out['sensitivity'] = without_top / reference - 1
    return out


def board(entries, source, captured):
    pct = lambda x: '—' if x is None else f'{x * 100:.2f}%'
    bps = lambda x: '—' if x is None else f'{x * 10000:,.1f} bp'
    usd = lambda x: '—' if x is None else f'${x:,.0f}'
    ranked = sorted(entries, key=lambda e: (e['m']['weighted_gap'] is None, -(e['m']['weighted_gap'] or 0)))
    rows = []
    for i, e in enumerate(ranked, 1):
        m = e['m']
        cells = (str(i), f'<a href="{escape(e["file"])}">{escape(e["symbol"])}</a>', bps(m['weighted_gap']),
                 pct(m['material_gap']), str(m['idle_off']), pct(m['top_share']), pct(m['sensitivity']), str(m['pools']),
                 usd(m['reserves']))
        labels = ('Rank', 'Token', 'Weighted gap', 'Largest gap, active ≥$10k pools', 'Idle pools off &gt;5%',
                  'Top pool share', 'Reference move w/o top pool', 'Usable pools', 'Reported reserves')
        rows.append('<tr>' + ''.join(f'<td data-label="{l}">{c}</td>' for l, c in zip(labels, cells)) + '</tr>')
    failed = [e for e in entries if e.get('error')]
    fails = ''.join(f'<li>{escape(e["symbol"])}: {escape(e["error"])}</li>' for e in failed)
    head = ''.join(f'<th scope="col">{h}</th>' for h in ('#', 'Token', 'Weighted gap', 'Largest gap, active ≥$10k',
                                                         'Idle pools off &gt;5%', 'Top pool share', 'Ref. move w/o top',
                                                         'Pools', 'Reserves'))
    flagged = sum(1 for e in entries if e['m']['idle_off'])
    lead = (f'{flagged} of {len(entries)} tokens {"has" if flagged == 1 else "have"} at least one idle pool (≥$10k reported reserves, no reported 24h volume) '
            f'whose displayed price is more than 5% away from the reference. Quote such a pool and the number can be badly off.'
            if flagged else 'No token in this snapshot has an idle pool more than 5% away from its reference.')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Pool Lens Board</title>
<style>body{{font:16px system-ui;background:#101d32;color:#edf6ff;max-width:76rem;margin:auto;padding:clamp(1rem,4vw,2rem)}}a{{color:#a5dcff}}h1{{font-size:clamp(2.1rem,5vw,4rem);margin:.2em 0}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}th,td{{padding:.7em;text-align:left;border-bottom:1px solid #4e668a}}.summary{{background:#203a55;padding:1em;border-left:5px solid #85ead0}}small{{color:#bfd3ee}}dt{{font-weight:600;margin-top:.6em}}dd{{margin:0;color:#bfd3ee}}@media(max-width:48rem){{table,tbody,tr,td{{display:block}}thead{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}tr{{border:1px solid #4e668a;border-radius:.4em;margin:.5em 0;padding:.5em}}td{{display:flex;justify-content:space-between;gap:.4em;padding:.35em;border:none;white-space:normal}}td::before{{content:attr(data-label);color:#bfd3ee}}}}</style></head>
<body><main><header><p>SOLANA · OBSERVED POOLS · {len(entries)} TOKENS</p><h1>Pool Lens Board</h1><p>Which Solana tokens have a USD price that depends most on the pool you quote?</p></header>
<p class="summary">{escape(lead)}<br><small>Source: {escape(source)} · Snapshot: {escape(captured)}</small></p>
<section><table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></section>
{f'<p>Not ranked:</p><ul>{fails}</ul>' if fails else ''}
<dl><dt>Weighted gap</dt><dd>Reserve-weighted average distance between each pool's displayed USD price and the reserve-weighted median price of the returned pools. 1 bp = 0.01%.</dd>
<dt>Largest gap, active ≥$10k pools</dt><dd>The biggest single distance among pools with at least $10,000 in reported reserves and some reported 24h volume, so dust and idle pools do not dominate.</dd>
<dt>Idle pools off &gt;5%</dt><dd>Pools with at least $10,000 in reported reserves, no reported 24h volume, and a displayed price more than 5% from the reference. Their price may simply not have been traded recently; it is flagged, not corrected.</dd>
<dt>Reference move w/o top pool</dt><dd>How much the reference price changes if the largest returned pool is removed.</dd></dl>
<p><small>Each token uses only the first page of pools returned by the API. Reserves are reported amounts, not executable depth, and pool prices are not trade quotes. Retrieval time is not a per-pool update time.</small></p>
<p>Data: <a href="https://www.coingecko.com/en/api">CoinGecko API</a> · pool pages on <a href="https://www.geckoterminal.com/solana/pools">GeckoTerminal</a></p></main></body></html>'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tokens', type=Path, help='JSON list of {"symbol", "mint"}')
    p.add_argument('outdir', type=Path)
    p.add_argument('--tier', choices=BASES, default='demo')
    p.add_argument('--replay', type=Path, help='Rebuild from token-N.json files saved by an earlier run; no API calls')
    p.add_argument('--pause', type=float, default=None, help='Seconds between requests (default 6.5 for public, 0.2 otherwise)')
    args = p.parse_args()
    if not args.replay and BASES[args.tier][1] and not os.environ.get('COINGECKO_API_KEY'):
        p.error('Set COINGECKO_API_KEY for --tier demo/pro, or use --tier public (keyless, rate-limited).')
    tokens = json.loads(args.tokens.read_text(encoding='utf-8'))
    args.outdir.mkdir(parents=True, exist_ok=False)
    pause = args.pause if args.pause is not None else (6.5 if args.tier == 'public' else 0.2)
    captured = datetime.now(timezone.utc).isoformat(timespec='seconds')
    source = SOURCES[args.tier]
    if args.replay:
        stamp = args.replay / 'captured.txt'
        captured = stamp.read_text(encoding='utf-8').strip() if stamp.exists() else 'Original capture time not recorded'
        source = f'Replay of saved responses in {args.replay.name} ({source})'
    entries = []
    for i, t in enumerate(tokens):
        symbol, mint = str(t['symbol']), str(t['mint'])
        entry = {'symbol': symbol, 'mint': mint, 'file': f'token-{i + 1}.html', 'm': metrics([])}
        if not ADDRESS.fullmatch(mint):
            entry['error'] = 'not a Solana mint address'
            entries.append(entry)
            continue
        try:
            if args.replay:
                raw = json.loads((args.replay / f'token-{i + 1}.json').read_text(encoding='utf-8'))
            else:
                raw = fetch(mint, args.tier)
            (args.outdir / f'token-{i + 1}.json').write_text(json.dumps(raw), encoding='utf-8')  # raw response, for --snapshot
            rows, excluded = parse(raw, mint)
        except ValueError as exc:
            entry['error'] = str(exc)
            entries.append(entry)
            continue
        (args.outdir / entry['file']).write_text(
            render(rows, excluded, mint, source + f' · {symbol}', captured), encoding='utf-8')
        entry['m'] = metrics(rows)
        entries.append(entry)
        if i + 1 < len(tokens) and not args.replay:
            time.sleep(pause)
    (args.outdir / 'captured.txt').write_text(captured + '\n', encoding='utf-8')
    (args.outdir / 'index.html').write_text(board(entries, source, captured), encoding='utf-8')
    ok = sum(1 for e in entries if not e.get('error'))
    print(f'{ok}/{len(entries)} tokens written to {args.outdir / "index.html"}')


if __name__ == '__main__':
    main()
