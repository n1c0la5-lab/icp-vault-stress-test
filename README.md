# ICP vault stress test

A small, transparent simulation that asks one question: **which design keeps a
vehicle holding ICP stable under stress, and where does each design break?**

This is a study, not a product. No token, no on-chain deployment, no yield
promise, no investment advice.

**Why now:** DFINITY's founder has said that ICP holders might gain shares in
"something additional", with options in an end-of-year report and any change
subject to an NNS vote. 
If that asset is meant to track the token, it has to stay tied to it under selling pressure.
This repo compares four ways to do that. If it is instead a stake in a separate
business, no peg is needed and this study does not apply.

## Key findings

On 1,000 three-year paths built from ICP's real down-phase days (median path
ends at 7 % of its start price):

| Design | What happens under stress |
|---|---|
| **A** leveraged vault with liquidations | defaults on 99 % of paths |
| **B** senior yield from a cash reserve, no collateral loans | holds while the reserve lasts (730 days by construction); afterwards the senior notes are under-covered on 98 % of paths; paying on by selling ICP force-sells a median 82 % of the ICP |
| **C** buyback below NAV, using a price oracle | pushing the oracle alone does not pay; sandwiching the predictable buyback does. Exploitable with a thin-pool oracle, not with a median of deep exchanges at the default budget. Plain front-running needs no oracle at all |
| **D** shares redeemable in kind | discount stays at the fee (0.5 %) on every path; zero forced sales; no oracle. Cost: the vault shrinks under sustained selling (16.6 % of shares left after 90 days at 2 % per day) |

B is read at p = 0 (own purchases do not lift the marked price), see
Limitations. Full tables with every assumption next to the numbers:
[`RESULTS.md`](RESULTS.md).

## Limitations

- Pool depths are **assumed ranges**, not measured on ICPSwap or KongSwap.
  They drive A, B and C most. Depth is held constant in USD, which is mild for
  a crash.
- B marks the vault at a price its own purchases lifted (persistence p). With
  p > 0 this flatters B and can loop; the headline numbers use p = 0. The
  premium (mNAV) is an assumed path, not a model of demand.
- C is simulated for single days, not over a whole path.
- The real-path runs enter at the listing close (364.01 USD), which dominates
  A and B there; the bootstrap removes that entry effect.
- No interest, no taxes, no legal structure. Who may issue shares to token
  holders, and to which holders, is out of scope here and probably the
  hardest part.

## Designs covered

- **A — leveraged DeFi vault:** ICP as collateral, stablecoin debt, liquidation
  above a loan-to-value limit. Liquidation sales go through a constant-product
  pool and can trigger further liquidations on the same day.
- **D — shares redeemable in kind:** holders can redeem shares for their
  pro-rata ICP (and reserve) minus a fee. Arbitrage bounds the discount to NAV
  by the fee; the vault never sells ICP itself.
- **B — senior tranche with reserve:** junior shares plus perpetual senior
  notes with a fixed payout from a stablecoin reserve; no collateral loan. New
  junior shares are issued only while they trade above NAV (exogenous premium
  path). An empty reserve either suspends the payout or sells ICP.
- **C — buyback triggered by an oracle NAV:** the vault buys back its shares
  below NAV x (1 - threshold). Two attacks: pushing the oracle up and
  sandwiching the buyback, and plain front-running of a predictable buyback.
  Oracles: thin DEX spot, TWAP of the same pool, median of deep exchanges.

Scenarios: the real price path from the listing, a synthetic -70 % crash, and
"three bear years": a block bootstrap (30-day blocks, 1,095 days, 1,000 paths,
fixed seed) from days whose trailing 180-day return is negative, with the
history from day 366 as control.

Every assumption is a named parameter with a default and a comment
(`icp_vault/*.py`).
Where no measured value exists, the scenarios run a range.

## Requirements

Tested with Python 3.12. Standard library only; no third-party packages.

## Reproduce

```sh
# 1. Fetch ICPUSDT daily candles (Binance public market data, no API key).
#    Fixed range 2021-05-11 .. 2026-12-11; the script checks for missing days
#    and verifies the result against data/icpusdt_1d.sha256.
python3 -m scripts.fetch_prices

# 2. Run the tests.
python3 -m unittest discover -s tests -t .

# 3. Run the scenarios and regenerate RESULTS.md (about 30 s; deterministic).
python3 -m scripts.run_scenarios
```

The raw CSV is not part of the repository; only its checksum is.

## Layout

```
icp_vault/       model: pool and market price, designs A-D, price paths, bootstrap
scripts/         data fetch, scenario runner
tests/           unittest suite (one test per mechanism)
data/            checksum of the price data (CSV is git-ignored)
RESULTS.md       results, generated
```

## License

MIT, see `LICENSE`.
