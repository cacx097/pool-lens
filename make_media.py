"""Make README screenshots and a captioned demo video from a finished board folder.

python make_media.py <board_dir> <token_file_with_finding>   e.g.  out/board-live token-9.html
Writes docs/board.png, docs/report.png, docs/mobile.png and video/pool-lens-demo.mp4.
Needs Playwright (pip install playwright; playwright install chromium) and ffmpeg. Local only: nothing is uploaded.
"""
import base64
from pathlib import Path
import shutil
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DOCS, VIDEO, TMP = HERE / 'docs', HERE / 'video', HERE / 'out' / 'media'
W, H = 1920, 1080
CARD = '''<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:1920px;height:1080px;background:#0b1526;color:#edf6ff;font-family:'Segoe UI',system-ui,sans-serif}}
.wrap{{display:flex;flex-direction:column;height:100%}}.shot{{flex:1;display:flex;align-items:center;justify-content:center;overflow:hidden;padding:28px 40px 0}}
.shot img{{max-width:100%;max-height:100%;border-radius:14px;box-shadow:0 10px 40px #0008}}
.cap{{padding:26px 60px 34px;font-size:40px;line-height:1.3;border-top:4px solid #85ead0;background:#132640}}.cap small{{display:block;font-size:26px;color:#bfd3ee;margin-top:6px}}
.title{{justify-content:center;padding:0 140px}}.title h1{{font-size:110px;margin:0 0 20px}}.title p{{font-size:46px;margin:0;color:#bfd3ee}}
code{{font-family:Consolas,monospace;background:#203a55;padding:4px 10px;border-radius:6px;font-size:30px}}</style></head><body>{body}</body></html>'''
CAPTION_JS = '''(t) => { let d = document.getElementById('__cap'); if (!d) { d = document.createElement('div'); d.id = '__cap';
 d.style.cssText = 'position:fixed;left:0;right:0;bottom:0;padding:22px 48px;font:34px Segoe UI,system-ui;color:#edf6ff;background:#132640ee;border-top:4px solid #85ead0;z-index:9';
 document.body.appendChild(d); document.body.style.paddingBottom = '160px'; } d.textContent = t; }'''


def img(path):
    return 'data:image/png;base64,' + base64.b64encode(Path(path).read_bytes()).decode()


def encode(args, out):
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', *args, '-vf', f'scale={W}:{H},fps=30,format=yuv420p',
                    '-c:v', 'libx264', '-crf', '20', '-an', str(out)], check=True)


def card_clip(page, body, secs, out):
    page.set_viewport_size({'width': W, 'height': H})
    page.set_content(CARD.format(body=body))
    still = out.with_suffix('.png')
    page.screenshot(path=str(still))
    encode(['-loop', '1', '-t', str(secs), '-i', str(still)], out)


def recorded_clip(browser, index_url, detail_name, out):
    """A real browser session: the board, its finding, then the token report and the Solana check."""
    rec = TMP / 'rec'
    shutil.rmtree(rec, ignore_errors=True)
    ctx = browser.new_context(viewport={'width': W, 'height': H}, record_video_dir=str(rec),
                              record_video_size={'width': W, 'height': H})
    start = time.monotonic()
    page = ctx.new_page()
    page.goto(index_url)
    page.evaluate('document.body.style.zoom = 1.2')
    page.wait_for_timeout(300)
    ready = time.monotonic() - start  # trim the blank frames recorded before the first paint
    page.evaluate(CAPTION_JS, 'The Board: 9 Solana tokens, one CoinGecko call each.')
    page.wait_for_timeout(4500)
    page.evaluate(CAPTION_JS, 'Idle pools: reserves on paper, $0 traded in 24h, a price far from the market.')
    page.mouse.wheel(0, 380)
    page.wait_for_timeout(6000)
    page.evaluate(CAPTION_JS, 'Ranking by spread across active pools, checked against CoinGecko’s own token price.')
    page.mouse.wheel(0, 520)
    page.wait_for_timeout(6000)
    page.click(f'a[href="{detail_name}"]')
    page.wait_for_load_state()
    page.evaluate('document.body.style.zoom = 1.2')
    page.evaluate(CAPTION_JS, 'The token report: every returned pool against the reference and CoinGecko’s price.')
    page.wait_for_timeout(4500)
    page.mouse.wheel(0, 420)
    page.wait_for_timeout(5500)
    page.evaluate(CAPTION_JS, 'Flagged pools are read straight from Solana: owner program and latest signature.')
    page.evaluate("document.querySelector('h2') && document.querySelector('h2').scrollIntoView({block:'center'})")
    page.wait_for_timeout(7000)
    video = page.video.path()
    ctx.close()
    encode(['-ss', f'{ready + 0.2:.2f}', '-i', str(video)], out)


def main():
    board, detail = Path(sys.argv[1]).resolve(), sys.argv[2]
    for d in (DOCS, VIDEO, TMP):
        d.mkdir(parents=True, exist_ok=True)
    index, report = (board / 'index.html').as_uri(), (board / detail).as_uri()
    clips = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        for url, name, w, h in ((index, 'board.png', 1280, 900), (report, 'report.png', 1280, 900), (index, 'mobile.png', 390, 844)):
            page.set_viewport_size({'width': w, 'height': h})
            page.goto(url)
            page.screenshot(path=str(DOCS / name))
        cards = [
            ('<div class="wrap title"><h1>Pool Lens</h1><p>When someone quotes a Solana token’s USD price, which pool is it from, and would another pool say something else?</p></div>', 5),
            ('<div class="wrap title"><p style="font-size:54px;color:#edf6ff">One token, many pools, many USD prices.</p><p style="margin-top:30px">Pool Lens ranks Solana tokens by how much their price depends on the pool, using CoinGecko onchain data, and checks suspicious pools directly on Solana.</p></div>', 7),
        ]
        for i, (body, secs) in enumerate(cards):
            clips.append(TMP / f'clip-{i}.mp4')
            card_clip(page, body, secs, clips[-1])
        clips.append(TMP / 'clip-rec.mp4')
        recorded_clip(browser, index, detail, clips[-1])
        tail = [
            ('<div class="wrap title"><p style="font-size:50px;color:#edf6ff">How it works</p><p style="margin-top:26px">CoinGecko <b>Top Pools by Token Address</b> (one call per token) + <b>Token Price</b> (one call for all) → reserve-weighted reference → ranking. Idle pools → Solana RPC <code>getAccountInfo</code> and <code>getSignaturesForAddress</code>.</p><p style="margin-top:34px"><code>python lens_board.py tokens.json board --tier pro</code></p></div>', 10),
            ('<div class="wrap title"><h1 style="font-size:90px">Pool Lens</h1><p>Python 3.10+, no packages, 12 unit tests, offline replay of every run. Bring your CoinGecko API key and your own token list.</p><p style="margin-top:30px;font-size:34px">Data provided by CoinGecko · Read-only: no wallet, no transactions</p></div>', 6),
        ]
        for i, (body, secs) in enumerate(tail, len(cards)):
            clips.append(TMP / f'clip-{i}.mp4')
            card_clip(page, body, secs, clips[-1])
        browser.close()
    listing = TMP / 'clips.txt'
    listing.write_text(''.join(f"file '{c.as_posix()}'\n" for c in clips), encoding='utf-8')
    out = VIDEO / 'pool-lens-demo.mp4'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(listing), '-c', 'copy', str(out)], check=True)
    length = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(out)],
                            capture_output=True, text=True).stdout.strip()
    print(out, length, 'seconds')


if __name__ == '__main__':
    main()
