# ICP vault stress test

A small, transparent simulation that asks one question: **which design keeps a
vehicle holding ICP stable under stress, and where does each design break?**

This is a study, not a product. No token, no on-chain deployment, no yield
promise, no investment advice.

## Designs covered so far

- **A — leveraged DeFi vault:** ICP as collateral, stablecoin debt, liquidation
  above a loan-to-value limit. Liquidation sales go through a constant-product
  pool and can trigger further liquidations on the same day.
- **D — shares redeemable in kind:** holders can redeem shares for their
  pro-rata ICP (and reserve) minus a fee. Arbitrage bounds the discount to NAV
  by the fee; the vault never sells ICP itself.

Every assumption is a named parameter with a default and a comment
(`icp_vault/market.py`, `icp_vault/leveraged.py`, `icp_vault/redeemable.py`).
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

# 3. Run the scenarios and regenerate ERGEBNISSE.md.
python3 -m scripts.run_scenarios
```

The raw CSV is not part of the repository; only its checksum is.

## Layout

```
icp_vault/       model: pool and market price, design A, design D, price paths
scripts/         data fetch, scenario runner
tests/           unittest suite (one test per mechanism)
data/            checksum of the price data (CSV is git-ignored)
ERGEBNISSE.md    results draft, generated
```

## License

MIT, see `LICENSE`.
