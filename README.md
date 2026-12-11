# Pool Lens

**When someone quotes a Solana token's USD price, which pool is that number from, and how much would it change if they had cited another one?**

Pool Lens reads CoinGecko's onchain pool data for Solana tokens and shows how much each token's displayed USD price depends on the pool behind it. It has two views:

- **Pool Lens Board** (`lens_board.py`): ranks several tokens by how far their pools disagree and flags idle pools whose displayed price drifted away, so you can see at a glance which tokens need a pool citation.
- **Pool Lens report** (`pool_lens.py`): one token, every returned pool, each pool's price against a reserve-weighted reference, and how much the reference moves when the largest pool is removed.

Both write plain HTML files that open in any browser, including on a phone.

![Pool Lens Board](docs/board.png)
![Single-token report](docs/report.png)

<img src="docs/mobile.png" alt="Board on a phone" width="260">

## Run it in two minutes

Python 3.10 or newer. No packages to install.

```sh
# 1. Your key stays in your shell. Copy .env.example only as a reminder; nothing loads it automatically.
export COINGECKO_API_KEY=your_key          # PowerShell: $env:COINGECKO_API_KEY="your_key"

# 2. Board for the sample token list (one API call per token)
python lens_board.py tokens.json board --tier demo      # Demo key
python lens_board.py tokens.json board --tier pro       # Analyst / Pro key

# 3. One token in detail
python pool_lens.py JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN jup.html --tier pro

# No key yet? The keyless GeckoTerminal endpoint (same onchain data family, low rate limit) works too:
python lens_board.py tokens.json board-public --tier public

# Tests
python -m unittest -v
```

Open `board/index.html`. Each token name links to its detailed report, and the raw API response for each token is saved next to it as `token-N.json` so any report can be rebuilt offline with `--snapshot`. Output folders and files must not already exist, so earlier snapshots are never overwritten. To build a report from saved JSON without any API call, use `pool_lens.py <mint> out.html --snapshot file.json`; the page then labels the data as local input.

Edit `tokens.json` to rank your own list. Each entry is `{"symbol": "...", "mint": "..."}` with the full, case-sensitive mint address.

## How CoinGecko API is used

CoinGecko data is the whole product. For each token the program calls [Top Pools by Token Address](https://docs.coingecko.com/reference/top-pools-contract-address) once (`/onchain/networks/solana/tokens/{mint}/pools`). From each pool it uses:

| Field | Used for |
|---|---|
| `relationships.base_token` / `quote_token` | Decide whether the token is the pool's base or quote, so the right price is read |
| `base_token_price_usd` / `quote_token_price_usd` | The USD price this pool displays for the token |
| `reserve_in_usd` | Weight for the reference price, reserve shares, dust filter |
| `volume_usd.h24` | Separates active pools from idle ones (no reported 24h volume) |
| `relationships.dex`, `address` | DEX name and a link to the pool on GeckoTerminal |

Records with a missing, non-numeric or non-positive price, a wrong mint, or a duplicate address are excluded and counted on the page. No missing value is replaced with an estimate. Every page links back to CoinGecko and to each pool's GeckoTerminal page. `--tier demo` and `--tier pro` send the key in the CoinGecko header; the key is never written into any output. HTTP 429 responses are retried with backoff, honouring `Retry-After`.

## How Solana is used

Every number comes from Solana onchain liquidity pools: the program queries CoinGecko's `solana` network and matches tokens by their SPL mint address (Raydium, Orca, Meteora and other Solana DEX pools appear as returned). Pool Lens only reads; it does not need a wallet, and it never signs or sends a transaction.

## What the numbers mean

- **Reference price**: the reserve-weighted median of the returned pools' prices, the lowest price at which cumulative reported reserves reach half of all positive reserves. It is not shown when fewer than two pools have positive reserves.
- **Weighted gap**: reserve-weighted average distance between each pool's price and the reference, in basis points (1 bp = 0.01%).
- **Largest gap, active ≥$10k pools**: the biggest single distance among pools with at least $10,000 in reported reserves and some reported 24h volume, so dust and idle pools cannot dominate.
- **Idle pools off >5%**: pools with at least $10,000 in reported reserves, no reported 24h volume, and a displayed price more than 5% from the reference. They are marked `idle` in the token report. Their price may simply not have been traded recently, so Pool Lens flags them rather than correcting them. In our first snapshot, one NOS pool on Meteora with about $31.7k in reported reserves and no reported 24h volume displayed a price about 12.8 times the reference.
- **Top pool share** and **reference move without the top pool**: how much the reference rests on one pool.

Limits, stated on every page: only the first page of pools returned by the API is used; reserves are reported amounts, not executable depth; pool prices are not trade quotes; retrieval time is not a per-pool update time.

## Built during the hackathon

All code in this repository was written for the Long Tail hackathon (December 2026): the single-token report, the multi-token board, the dispersion and idle-pool metrics, raw-response saving for offline replay, rate-limit handling and the tests.

## Files

| File | Purpose |
|---|---|
| `pool_lens.py` | Fetch, parse, single-token HTML report |
| `lens_board.py` | Multi-token ranking board |
| `tokens.json` | Sample token list (edit freely) |
| `test_pool_lens.py`, `test_lens_board.py` | Unit tests (no network) |
| `.env.example` | Names the one variable; contains no key |
| `docs/` | Screenshots used above |

Data provided by [CoinGecko](https://www.coingecko.com/en/api).
