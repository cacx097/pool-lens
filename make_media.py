"""Make README screenshots and a captioned demo video from a finished board folder.

python make_media.py <board_dir> <token_file_for_detail>   e.g.  out/board-public token-2.html
Writes docs/board.png, docs/report.png, docs/mobile.png and video/pool-lens-demo.mp4 (needs ffmpeg).
Local only: nothing is uploaded.
"""
import base64
from pathlib import Path
import subprocess
import sys

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DOCS, VIDEO, TMP = HERE / 'docs', HERE / 'video', HERE / 'out' / 'media'
CARD = '''<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:1920px;height:1080px;background:#0b1526;color:#edf6ff;font-family:'Segoe UI',system-ui,sans-serif}}
.wrap{{display:flex;flex-direction:column;height:100%}}.shot{{flex:1;display:flex;align-items:center;justify-content:center;overflow:hidden;padding:28px 40px 0}}
.shot img{{max-width:100%;max-height:100%;border-radius:14px;box-shadow:0 10px 40px #0008}}
.cap{{padding:26px 60px 34px;font-size:40px;line-height:1.3;border-top:4px solid #85ead0;background:#132640}}.cap small{{display:block;font-size:26px;color:#bfd3ee;margin-top:6px}}
.title{{justify-content:center;padding:0 140px}}.title h1{{font-size:110px;margin:0 0 20px}}.title p{{font-size:46px;margin:0;color:#bfd3ee}}
code{{font-family:Consolas,monospace;background:#203a55;padding:4px 10px;border-radius:6px;font-size:30px}}</style></head><body>{body}</body></html>'''


def shoot(page, url, path, *, width, height, scroll=0, full=False):
    page.set_viewport_size({'width': width, 'height': height})
    page.goto(url)
    if scroll:
        page.evaluate(f'window.scrollTo(0,{scroll})')
    page.screenshot(path=str(path), full_page=full)


def card(page, body, path):
    page.set_viewport_size({'width': 1920, 'height': 1080})
    page.set_content(CARD.format(body=body))
    page.screenshot(path=str(path))


def img(path):
    return 'data:image/png;base64,' + base64.b64encode(Path(path).read_bytes()).decode()


def main():
    board, detail = Path(sys.argv[1]).resolve(), sys.argv[2]
    for d in (DOCS, VIDEO, TMP):
        d.mkdir(parents=True, exist_ok=True)
    index, report = (board / 'index.html').as_uri(), (board / detail).as_uri()
    scenes = []
    with sync_playwright() as pw:
        page = pw.chromium.launch().new_page()
        shoot(page, index, DOCS / 'board.png', width=1280, height=900)
        shoot(page, report, DOCS / 'report.png', width=1280, height=900)
        shoot(page, report, TMP / 'report-table.png', width=1280, height=900, scroll=430)
        shoot(page, index, TMP / 'board-defs.png', width=1280, height=900, scroll=600)
        shoot(page, index, DOCS / 'mobile.png', width=390, height=844)
        steps = [
            ('<div class="wrap title"><h1>Pool Lens</h1><p>Which pool is your Solana price from, and how much would it change if you cited another one?</p></div>', 4),
            ('<div class="wrap title"><p style="font-size:54px;color:#edf6ff">One token, many pools, many USD prices.</p><p style="margin-top:30px">A market note quotes one number. Pool Lens shows how much that number depends on the pool behind it, using CoinGecko onchain data for Solana.</p></div>', 7),
            (f'<div class="wrap"><div class="shot"><img src="{img(DOCS / "board.png")}"></div><div class="cap">The Board ranks Solana tokens by how far their pools disagree.<small>Weighted gap in basis points · largest gap among active pools · idle pools whose price drifted more than 5%</small></div></div>', 10),
            (f'<div class="wrap"><div class="shot"><img src="{img(TMP / "board-defs.png")}"></div><div class="cap">Every metric is defined on the page, with its limits.<small>First page of pools only · reserves are not executable depth · pool prices are not trade quotes</small></div></div>', 8),
            (f'<div class="wrap"><div class="shot"><img src="{img(DOCS / "report.png")}"></div><div class="cap">Click a token for its report: each pool’s price against a reserve-weighted reference.<small>And how much the reference moves if the largest pool is removed</small></div></div>', 10),
            (f'<div class="wrap"><div class="shot"><img src="{img(TMP / "report-table.png")}"></div><div class="cap">Idle pools stand out: reserves on paper, no reported trades in 24h, a price far from the rest.<small>Each row links to the Solana pool on GeckoTerminal · bad records are excluded and counted, never filled in</small></div></div>', 10),
            (f'<div class="wrap"><div class="shot"><img src="{img(DOCS / "mobile.png")}"></div><div class="cap">Plain HTML output: opens on a phone, easy to share.</div></div>', 6),
            ('<div class="wrap title"><p style="font-size:50px;color:#edf6ff">How it works</p><p style="margin-top:26px">One call per token to CoinGecko <b>Top Pools by Token Address</b> on the <b>solana</b> network → read the token\'s side of each pool → reserve-weighted reference → ranking.</p><p style="margin-top:34px"><code>python lens_board.py tokens.json board --tier pro</code></p></div>', 10),
            ('<div class="wrap title"><h1 style="font-size:90px">Pool Lens</h1><p>Python 3.10+, no packages, 9 unit tests. Bring your CoinGecko API key and your own token list.</p><p style="margin-top:30px;font-size:34px">Data provided by CoinGecko · Read-only: no wallet, no transactions</p></div>', 6),
        ]
        for i, (body, secs) in enumerate(steps):
            path = TMP / f'scene-{i:02d}.png'
            card(page, body, path)
            scenes.append((path, secs))
    listing = TMP / 'scenes.txt'
    lines = []
    for path, secs in scenes:
        lines += [f"file '{path.as_posix()}'", f'duration {secs}']
    lines.append(f"file '{scenes[-1][0].as_posix()}'")
    listing.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    out = VIDEO / 'pool-lens-demo.mp4'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(listing),
                    '-vf', 'fps=30,format=yuv420p', '-c:v', 'libx264', '-crf', '20', str(out)], check=True)
    print(out, sum(s for _, s in scenes), 'seconds')


if __name__ == '__main__':
    main()
