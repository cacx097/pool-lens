# Pool Lens

**When someone quotes a Solana token's USD price, which pool is that number from, and would another pool say something else?**

Pool Lens reads CoinGecko's onchain pool data for a list of Solana tokens, ranks the tokens by how much their pools disagree, and finds *idle pools*: pools that report real reserves and zero trading but still display a price far from the market. For every idle pool it reads the pool account directly from Solana to show which program owns it and when anything last happened to it.

In our 11 Dec 2026 snapshot of 9 tokens, two NOS pools on Meteora reported about $31.7k and $21.0k in reserves, $0 of 24h volume, and prices of $3.609 and $0.647 against CoinGecko's NOS price of about $0.28 (+1,187% and +131%). Read from Solana, their latest signatures were on 2026-02-20 and 2025-05-08. A market note that happened to quote either pool would be wildly off. (Saved run: `sample/`, rebuild it offline with `--replay`.) A second run at 12:37 UTC the same day with the hackathon Pro (Analyst) key (`sample-pro/`) returned all 9 tokens; the $21.0k NOS pool was still idle at +132%, and the $31.7k pool no longer appeared in the first page of NOS pools.

![Pool Lens Board](docs/board.png)
![Single-token report with the Solana check](docs/report.png)

<img src="docs/mobile.png" alt="Board on a phone" width="260">

## Run it

Python 3.10 or newer. No packages to install.

```sh
# Your key stays in your shell; .env.example only names the variable and is never loaded.
export COINGECKO_API_KEY=your_key          # PowerShell: $env:COINGECKO_API_KEY="your_key"

python lens_board.py tokens.json board --tier pro     # Analyst/Pro key (pro-api.coingecko.com)
python lens_board.py tokens.json board --tier demo    # Demo key (api.coingecko.com)
python pool_lens.py JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN jup.html --tier pro   # one token

# No key? Same onchain data from CoinGecko's keyless GeckoTerminal API (low rate limit, slower):
python lens_board.py tokens.json board-public --tier public

# Rebuild the bundled snapshot with no network at all:
python lens_board.py tokens.json board-replay --tier public --replay sample

# Or let CoinGecko pick: the first N tokens from Top Pools by Network on Solana (SOL and USDC/USDT skipped)
python lens_board.py discover:30 board-wide --tier pro

python -m unittest -v      # 12 tests, no network
```

Open `board/index.html`; each token links to its report. The output folder must be new, so earlier snapshots are never overwritten. Each run saves the raw API responses, CoinGecko token prices and Solana checks next to the HTML (`tokens.json`, `token-N.json`, `prices.json`, `checks.json`, `run.json`), which is what `--replay` reads, in the saved token order. Edit `tokens.json` to use your own list (`{"symbol": "...", "mint": "..."}`, full case-sensitive mint).

Solana checks use `https://api.mainnet-beta.solana.com` by default; set `SOLANA_RPC_URL` to use your own node, or pass `--no-onchain` to skip them. On HTTP 429 the program waits (honouring `Retry-After`) and retries up to three times.

## How CoinGecko API is used

CoinGecko data is the core of the product. Per run:

1. [Top Pools by Token Address](https://docs.coingecko.com/reference/top-pools-contract-address), once per token: `/onchain/networks/solana/tokens/{mint}/pools`.
2. Token Price by Token Addresses, in batches of up to 30 mints: `/onchain/simple/networks/solana/token_price/{mints}`. CoinGecko's onchain price is derived largely from the same main pools, so it is a consistency check on the reference and the yardstick for each pool, not an independent source.
3. Optional: Top Pools by Network (`/onchain/networks/solana/pools?include=base_token`) to build the token list with `discover:N`.

| Field | Used for |
|---|---|
| `relationships.base_token` / `quote_token` | Is the token the pool's base or quote, so the right price is read |
| `base_token_price_usd` / `quote_token_price_usd` | The USD price this pool displays for the token |
| `reserve_in_usd` | Weight for the reference, reserve shares, $10k materiality filter |
| `volume_usd.h24` | Active (above $0) vs idle (exactly $0); a missing value is neither |
| `relationships.dex`, `address` | DEX label, GeckoTerminal and Solscan links |
| `token_prices` | CoinGecko price column and "reference vs CoinGecko" sanity check |

Records with a missing or non-positive price, a wrong mint or a duplicate address are excluded and counted on the page; no missing value is estimated. The key is sent only in the CoinGecko header and is never written to any output. Every page credits CoinGecko and links each pool to GeckoTerminal.

## How Solana is used

- All prices and reserves come from Solana DEX pools (Raydium, Orca, Meteora, PumpSwap and others as returned), matched by SPL mint on CoinGecko's `solana` network.
- Every idle pool is then read **directly from Solana** over JSON-RPC: `getAccountInfo` gives the account's owner program (labelled for Meteora, Raydium and Orca programs), and `getSignaturesForAddress` (limit 1) gives the time of the latest signature on the pool (any transaction that names the account). That turns "this price looks stale" into a checkable onchain fact, linked to Solscan.
- Read-only: no wallet, no signing, no transactions.

## What the numbers mean

- **Reference**: reserve-weighted median of the returned pools' prices (the lowest price at which cumulative reported reserves reach half the total). Shown only with at least two positive-reserve pools; the page says so when it is missing.
- **Spread across active pools** (ranking): reserve-weighted average distance of active pools from the reference, in basis points. Idle pools are excluded so one dead pool cannot top the ranking; they are reported separately.
- **Largest gap, active ≥$10k**: biggest single distance among active pools with at least $10,000 reported reserves.
- **Reference vs CoinGecko price**: how far the pool reference is from CoinGecko's own token price. In the sample it is within 0.07% for all 9 tokens.
- **Idle pool**: at least $10,000 reported reserves, exactly $0 reported 24h volume, price more than 5% from the reference. Pool Lens flags and checks these; it does not say why the price is off.

Limits, also stated on every page: only the first page of pools per token is used; reserves are reported amounts, not executable depth; pool prices are not trade quotes; the retrieval time is not a per-pool update time. Reported reserves can look very large for some pools (the sample's SOL total is about $5.8B); Pool Lens shows them as reported.

## Built during the hackathon

Everything here was written during the Long Tail hackathon (December 2026): board and report, active/idle metrics, CoinGecko price cross-check, Solana RPC verification, save-and-replay, rate-limit handling and tests. The sample snapshot was taken on 2026-12-11 06:05 UTC with the keyless tier.

## Files

| Path | Purpose |
|---|---|
| `pool_lens.py` | CoinGecko and Solana RPC calls, parsing, single-token report |
| `lens_board.py` | Multi-token board, metrics, save and replay |
| `tokens.json` | Sample token list |
| `sample/` | The saved 11 Dec snapshot (raw responses, prices, checks, generated HTML) |
| `make_media.py` | Rebuilds `docs/` screenshots and the demo video (needs Playwright and ffmpeg) |
| `test_pool_lens.py`, `test_lens_board.py` | Unit tests (mocked network) |
| `.env.example` | Names the one variable; contains no key |

Data provided by [CoinGecko](https://www.coingecko.com/en/api).
