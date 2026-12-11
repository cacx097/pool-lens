"""Rank several Solana tokens by how much their quoted USD price depends on the pool you cite.

Per run: one CoinGecko Top Pools by Token Address call per token, one Token Price call for all tokens,
and, for pools flagged idle, a read of the pool account on Solana (owner program and latest signature).
Writes one Pool Lens report per token and an index page. Read-only: nothing is signed or sent.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
import json
import os
from pathlib import Path
import time

from pool_lens import (ADDRESS, BASES, SOURCES, ago, comparison, discover, fetch, is_idle, number, onchain, parse,
                       render, token_prices)

MATERIAL = Decimal(10_000)  # pools below this USD reserve are listed but not used for the largest-gap column


def metrics(rows, cg_price=None):
    """Dispersion metrics for one token. Gaps are measured over active pools (reported 24h volume above 0)."""
    total, reference = comparison(rows)
    out = {'pools': len(rows), 'reserves': total, 'reference': reference, 'cg_price': cg_price, 'active_gap': None,
           'material_gap': None, 'top_share': None, 'idle': [], 'ref_vs_cg': None}
    if rows and total:
        out['top_share'] = rows[0][3] / total
    if reference is None or not total:
        return out
    gap = lambda r: abs(r[2] / reference - 1)
    active = [r for r in rows if r[4] is not None and r[4] > 0]
    weight = sum((r[3] for r in active), Decimal(0))
    if weight:
        out['active_gap'] = sum(gap(r) * r[3] for r in active) / weight
    material = [gap(r) for r in active if r[3] >= MATERIAL]
    out['material_gap'] = max(material) if material else None
    out['idle'] = [r for r in rows if r[3] >= MATERIAL and is_idle(r[4], r[2] / reference - 1)]
    if cg_price:
        out['ref_vs_cg'] = reference / cg_price - 1
    return out


def board(entries, source, captured, checks=None, now=None):
    checks, now = checks or {}, now or datetime.now(timezone.utc)
    pct = lambda x: '—' if x is None else f'{x * 100:.2f}%'
    bps = lambda x: '—' if x is None else f'{x * 10000:,.1f} bp'
    usd = lambda x: '—' if x is None else f'${x:,.0f}'
    price = lambda x: '—' if x is None else f'${x:,.6g}'
    ranked = sorted(entries, key=lambda e: (e['m']['active_gap'] is None, -(e['m']['active_gap'] or 0)))
    labels = ('#', 'Token', 'Spread across active pools', 'Largest gap, active ≥$10k', 'Reference vs CoinGecko price',
              'Idle pools off &gt;5%', 'Top pool share', 'Pools', 'Reported reserves')
    rows = []
    for i, e in enumerate(ranked, 1):
        m = e['m']
        cells = (str(i), f'<a href="{escape(e["file"])}">{escape(e["symbol"])}</a>', bps(m['active_gap']),
                 pct(m['material_gap']), pct(m['ref_vs_cg']), str(len(m['idle'])), pct(m['top_share']), str(m['pools']),
                 usd(m['reserves']))
        rows.append('<tr>' + ''.join(f'<td data-label="{l}">{c}</td>' for l, c in zip(labels, cells)) + '</tr>')
    finds = []
    for e in entries:
        for r in e['m']['idle']:
            c = checks.get(r[0])
            seen = ('' if c is None else ' Not found on Solana.' if not c['exists'] else
                    f' On Solana: {escape(c["program"] or "program " + (c["owner"] or "?")[:8] + "…")}, latest signature {escape(ago(c["last"], now))}.')
            finds.append(f'<li><b>{escape(e["symbol"])}</b>: <a href="https://www.geckoterminal.com/solana/pools/{r[0]}">{r[0][:8]}…</a> '
                         f'on {escape(r[1])} shows {price(r[2])}, {pct(r[2] / e["m"]["reference"] - 1)} from the reference '
                         f'and {pct(r[2] / e["m"]["cg_price"] - 1) if e["m"]["cg_price"] else "—"} from CoinGecko\'s price, '
                         f'with {usd(r[3])} reported reserves and $0 reported 24h volume.{seen}</li>')
    failed = ''.join(f'<li>{escape(e["symbol"])}: {escape(e["error"])}</li>' for e in entries if e.get('error'))
    n_flag = sum(1 for e in entries if e['m']['idle'])
    lead = (f'{n_flag} of {len(entries)} tokens {"has" if n_flag == 1 else "have"} a pool that still displays a price far '
            f'from the reference with no reported trading. A note that quotes such a pool would be far off the market.'
            if finds else f'No idle pool more than 5% from its reference among {len(entries)} tokens in this snapshot.')
    head = ''.join(f'<th scope="col">{h}</th>' for h in labels)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Pool Lens Board</title>
<style>body{{font:16px system-ui;background:#101d32;color:#edf6ff;max-width:80rem;margin:auto;padding:clamp(1rem,4vw,2rem)}}a{{color:#a5dcff}}h1{{font-size:clamp(2.1rem,5vw,4rem);margin:.2em 0}}h2{{margin-top:1.4em}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}th,td{{padding:.7em;text-align:left;border-bottom:1px solid #4e668a}}.summary{{background:#203a55;padding:1em;border-left:5px solid #85ead0}}.find{{background:#3a2f12;border-left:5px solid #ffd479;padding:.6em 1em}}.find li{{margin:.5em 0}}small{{color:#bfd3ee}}dt{{font-weight:600;margin-top:.6em}}dd{{margin:0;color:#bfd3ee}}@media(max-width:48rem){{table,tbody,tr,td{{display:block}}thead{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}tr{{border:1px solid #4e668a;border-radius:.4em;margin:.5em 0;padding:.5em}}td{{display:flex;justify-content:space-between;gap:.4em;padding:.35em;border:none;white-space:normal}}td::before{{content:attr(data-label);color:#bfd3ee}}}}</style></head>
<body><main><header><p>SOLANA · OBSERVED POOLS · {len(entries)} TOKENS</p><h1>Pool Lens Board</h1><p>Which Solana tokens have a USD price that depends on the pool you quote?</p></header>
<p class="summary">{escape(lead)}<br><small>Source: {escape(source)} · Snapshot: {escape(captured)}</small></p>
{f'<h2>Idle pools with a stale-looking price</h2><ul class="find">{"".join(finds)}</ul>' if finds else ''}
<h2>Ranking by spread across active pools</h2>
<section><table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></section>
{f'<p>Not ranked:</p><ul>{failed}</ul>' if failed else ''}
<dl><dt>Spread across active pools</dt><dd>Reserve-weighted average distance between each active pool's displayed USD price and the reference (the reserve-weighted median of all returned pools). Active = reported 24h volume above $0. 1 bp = 0.01%.</dd>
<dt>Largest gap, active ≥$10k</dt><dd>The biggest single distance among active pools with at least $10,000 in reported reserves.</dd>
<dt>Reference vs CoinGecko price</dt><dd>Distance between the pool reference and CoinGecko's onchain token price. CoinGecko's price draws on largely the same pools, so this is a consistency check, not an independent source.</dd>
<dt>Idle pools off &gt;5%</dt><dd>Pools with at least $10,000 in reported reserves, exactly $0 reported 24h volume, and a displayed price more than 5% from the reference. These are listed above with a direct read of the pool account on Solana.</dd></dl>
<p><small>Each token uses only the first page of pools returned by the API. Reserves are reported amounts, not executable depth, and pool prices are not trade quotes. Retrieval time is not a per-pool update time.</small></p>
<p>Data provided by <a href="https://www.coingecko.com/en/api">CoinGecko</a> · pool pages on <a href="https://www.geckoterminal.com/solana/pools">GeckoTerminal</a> · accounts on <a href="https://solscan.io">Solscan</a></p></main></body></html>'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tokens', help='JSON list of {"symbol", "mint"}, or discover:N to take N tokens from CoinGecko top Solana pools')
    p.add_argument('outdir', type=Path)
    p.add_argument('--tier', choices=BASES, default='demo')
    p.add_argument('--replay', type=Path, help='Rebuild from files saved by an earlier run; no network calls')
    p.add_argument('--no-onchain', action='store_true', help='Skip the Solana RPC check of idle pools')
    p.add_argument('--pause', type=float, default=None, help='Seconds between requests (default 6.5 for public, 0.2 otherwise)')
    args = p.parse_args()
    if not args.replay and BASES[args.tier][1] and not os.environ.get('COINGECKO_API_KEY'):
        p.error('Set COINGECKO_API_KEY for --tier demo/pro, or use --tier public (keyless, rate-limited).')
    if args.outdir.exists():
        p.error(f'{args.outdir} already exists; choose a new folder so earlier snapshots stay intact.')
    pause = args.pause if args.pause is not None else (6.5 if args.tier == 'public' else 0.2)
    if args.replay:
        tokens = json.loads((args.replay / 'tokens.json').read_text(encoding='utf-8'))
    elif args.tokens.startswith('discover:'):
        try:
            tokens = discover(int(args.tokens.split(':', 1)[1]), args.tier, pause)
        except (ValueError, OSError) as exc:
            p.error(f'Token discovery failed: {exc}')
    else:
        tokens = json.loads(Path(args.tokens).read_text(encoding='utf-8'))
    args.outdir.mkdir(parents=True)
    (args.outdir / 'tokens.json').write_text(json.dumps(tokens, indent=1), encoding='utf-8')
    captured, source = datetime.now(timezone.utc).isoformat(timespec='seconds'), SOURCES[args.tier]
    saved = lambda name: json.loads((args.replay / name).read_text(encoding='utf-8'))
    if args.replay:
        meta = saved('run.json')
        captured, source = meta['captured'], f'Replay of {args.replay.name}: {meta["source"]}'
    mints = [str(t['mint']) for t in tokens if ADDRESS.fullmatch(str(t['mint']))]
    try:
        prices = {m: number(v) for m, v in saved('prices.json').items()} if args.replay else token_prices(mints, args.tier)
    except (ValueError, OSError) as exc:
        print(f'CoinGecko token price unavailable: {exc}')
        prices = {}
    entries = []
    for i, t in enumerate(tokens):
        symbol, mint = str(t['symbol']), str(t['mint'])
        entry = {'symbol': symbol, 'mint': mint, 'file': f'token-{i + 1}.html', 'm': metrics([]), 'rows': [], 'excluded': {}}
        entries.append(entry)
        if not ADDRESS.fullmatch(mint):
            entry['error'] = 'not a Solana mint address'
            continue
        if i and not args.replay:
            time.sleep(pause)  # also after a failed request, so one 429 does not cascade
        try:
            raw = saved(f'token-{i + 1}.json') if args.replay else fetch(mint, args.tier)
            entry['rows'], entry['excluded'] = parse(raw, mint)
        except (ValueError, OSError) as exc:
            entry['error'] = str(exc)
            continue
        (args.outdir / f'token-{i + 1}.json').write_text(json.dumps(raw), encoding='utf-8')
        entry['m'] = metrics(entry['rows'], prices.get(mint))
    flagged = [r[0] for e in entries for r in e['m']['idle']]
    if args.replay:
        checks = {a: dict(c, last=datetime.fromisoformat(c['last']) if c['last'] else None)
                  for a, c in saved('checks.json').items()}
    else:
        checks = {}
        for address in ([] if args.no_onchain else flagged):
            try:
                checks[address] = onchain(address)
            except (ValueError, OSError) as exc:
                print(f'Solana check skipped for {address}: {exc}')
    now = datetime.fromisoformat(captured) if args.replay else datetime.now(timezone.utc)
    for e in entries:
        if not e.get('error'):
            own = {r[0]: checks[r[0]] for r in e['m']['idle'] if r[0] in checks}
            (args.outdir / e['file']).write_text(render(e['rows'], e['excluded'], e['mint'], f'{source} · {e["symbol"]}',
                                                        captured, cg_price=e['m']['cg_price'], checks=own, now=now),
                                                 encoding='utf-8')
    (args.outdir / 'prices.json').write_text(json.dumps({m: str(v) for m, v in prices.items() if v is not None}), encoding='utf-8')
    (args.outdir / 'checks.json').write_text(json.dumps({a: dict(c, last=c['last'].isoformat() if c['last'] else None)
                                                         for a, c in checks.items()}), encoding='utf-8')
    (args.outdir / 'run.json').write_text(json.dumps({'captured': captured, 'source': source}), encoding='utf-8')
    (args.outdir / 'index.html').write_text(board(entries, source, captured, checks, now), encoding='utf-8')
    ok = sum(1 for e in entries if not e.get('error'))
    print(f'{ok}/{len(entries)} tokens, {len(flagged)} idle pools, {len(checks)} checked on Solana -> {args.outdir / "index.html"}')


if __name__ == '__main__':
    main()
