"""Run the scenarios for designs A and D and write ERGEBNISSE.md.

Usage (from the repository root, after scripts.fetch_prices):
    python3 -m scripts.run_scenarios            # writes ERGEBNISSE.md
    python3 -m scripts.run_scenarios --stdout   # print instead
"""

import argparse
import hashlib
import math
import os
import sys

from icp_vault.leveraged import LeveragedParams, simulate_leveraged
from icp_vault.market import MarketParams
from icp_vault.paths import DEFAULT_CSV, crash_path, load_closes
from icp_vault.redeemable import RedeemableParams, simulate_redeemable

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(REPO_ROOT, "ERGEBNISSE.md")
SHA_PATH = os.path.join(REPO_ROOT, "data", "icpusdt_1d.sha256")

DEPTHS = (100_000, 1_000_000, 10_000_000)
PERSISTENCES = (0.0, 0.5, 1.0)
PRESSURE_VOLUMES = (0.005, 0.02, 0.05)
BASE_VOLUME = 0.02


def usd(x):
    return f"{x:,.0f}"


def equity(x):
    """Equity in USD; tiny positive remainders are shown as dust instead of a misleading 0."""
    if 0 < x < 1:
        return "< 1 (dust)"
    return usd(x)


def pct(x, digits=1):
    return f"{100 * x:.{digits}f} %"


def scenarios():
    dates, closes = load_closes()
    crash = crash_path()
    return [
        ("real", closes, dates),
        ("crash", crash, [f"day {i}" for i in range(len(crash))]),
    ]


def verify_data():
    with open(DEFAULT_CSV, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    with open(SHA_PATH) as fh:
        expected = fh.read().split()[0]
    if digest != expected:
        sys.exit(f"data checksum mismatch: {digest} != {expected}; run python3 -m scripts.fetch_prices")
    return digest


def section_inputs(out, digest):
    _, closes, dates = scenarios()[0]
    crash = crash_path()
    out += [
        "## Inputs",
        "",
        f"- **real**: ICPUSDT daily closes, Binance public market data, {dates[0]} .. {dates[-1]}, "
        f"{len(closes)} days, no gaps. Entry at the first close ({closes[0]:.2f} USD), last close "
        f"{closes[-1]:.3f} USD. Data SHA-256 `{digest}`.",
        f"- **crash**: synthetic, start {crash[0]:.0f} USD, -70 % geometric over 30 days, then flat at "
        f"{crash[-1]:.2f} USD for 335 days ({len(crash)} days in total).",
        "- Starting capital 1,000,000 USD for every run.",
        "- Control (plain holding, no leverage, no own sales): end value = 1,000,000 x last price / first price.",
        "",
        "| Scenario | First price | Last price | Plain holding at end (USD) |",
        "|---|---:|---:|---:|",
    ]
    for name, path, _ in scenarios():
        out.append(f"| {name} | {path[0]:.2f} | {path[-1]:.3f} | {usd(1_000_000 * path[-1] / path[0])} |")
    out.append("")


def section_a(out):
    lp = LeveragedParams()
    out += [
        "## Design A: leveraged DeFi vault",
        "",
        "Assumptions next to the numbers:",
        "",
        f"- Start LTV {pct(lp.start_ltv, 0)} (1,000,000 USD equity, 2,000,000 USD of ICP, 1,000,000 USD debt), "
        f"position built at the day-0 price without pool cost.",
        f"- Liquidation above LTV {pct(lp.liquidation_ltv, 0)}: liquidator repays debt and seizes collateral "
        f"worth repayment x (1 + {pct(lp.penalty, 0)}), back to the start LTV. Seized ICP is sold through the pool.",
        "- LTV is re-checked on the same day after every sale (oracle = pool spot price). At equity <= 0 all "
        "collateral is seized and sold; uncovered debt is bad debt.",
        "- Pool: constant product, depth L = USD per side, reset to the market price every morning, 0.3 % fee.",
        "- Persistence p = share of the day's own price impact that stays in the market price afterwards.",
        "- No interest on the debt.",
        "- A round is one sale of collateral. If restoring the start LTV would need more collateral than "
        "exists, the first round takes all of it.",
        "",
        "Columns: liquidation days; most rounds on one day; ICP sold by liquidation (and as share of the "
        "starting collateral); day of default; bad debt; equity at the end; own impact left in the market "
        "price at the end.",
        "",
        "| Scenario | L (USD) | p | Liq. days | Max rounds/day | Forced ICP sold | Default | Bad debt (USD) "
        "| Equity at end (USD) | Own impact on price |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for name, path, labels in scenarios():
        start_icp = 2_000_000 / path[0]
        for depth in DEPTHS:
            for pers in PERSISTENCES:
                r = simulate_leveraged(path, lp, MarketParams(depth_usd=depth, impact_persistence=pers))
                impact = r.market_price[-1] / path[-1] - 1.0
                default = labels[r.default_day] if r.defaulted else "no"
                cap = " (round cap hit)" if r.hit_round_cap else ""
                out.append(
                    f"| {name} | {usd(depth)} | {pers:.1f} | {r.liquidation_days} | {r.max_rounds}{cap} | "
                    f"{r.total_forced_icp:,.0f} ({pct(r.total_forced_icp / start_icp, 0)}) | {default} | "
                    f"{usd(r.bad_debt_usd)} | {equity(r.equity[-1])} | {pct(impact)} |")
    out += [
        "",
        "Sensitivity: oracle that does not see the vault's own sales within the day (day's market price "
        "instead of pool spot), p = 0.5.",
        "",
        "| Scenario | L (USD) | Liq. days | Max rounds/day | Forced ICP sold | Default | Equity at end (USD) |",
        "|---|---:|---:|---:|---:|---|---:|",
    ]
    for name, path, labels in scenarios():
        for depth in DEPTHS:
            r = simulate_leveraged(path, LeveragedParams(oracle_spot=False),
                                   MarketParams(depth_usd=depth, impact_persistence=0.5))
            default = labels[r.default_day] if r.defaulted else "no"
            out.append(f"| {name} | {usd(depth)} | {r.liquidation_days} | {r.max_rounds} | "
                       f"{r.total_forced_icp:,.0f} | {default} | {equity(r.equity[-1])} |")
    out.append("")


def d_row(name, label, depth, pers, rp):
    # depth/persistence None: nobody sells into the pool, so they cannot matter; defaults are used.
    mp = MarketParams() if depth is None else MarketParams(depth_usd=depth, impact_persistence=pers)
    r = simulate_redeemable(scenarios_by_name()[name], rp, mp)
    window = r.discount[rp.pressure_start:rp.pressure_start + rp.pressure_days]
    return (f"| {name} | {label} | {'-' if depth is None else usd(depth)} | {'-' if pers is None else f'{pers:.1f}'} | "
            f"{pct(max(window))} | {r.nav_per_share[-1]:.4f} | {pct(r.shares[-1] / r.shares[0])} | "
            f"{usd(r.vault_usd[-1])} | {r.total_forced_icp:,.0f} | {r.total_third_party_icp:,.0f} |")


_CACHE = {}


def scenarios_by_name():
    if not _CACHE:
        _CACHE.update({n: p for n, p, _ in scenarios()})
    return _CACHE


def section_d(out):
    rp = RedeemableParams()
    out += [
        "## Design D: shares redeemable in kind",
        "",
        "Assumptions next to the numbers:",
        "",
        f"- Shares issued at NAV 1.00 USD on day 0; vault holds only ICP (reserve ratio {pct(rp.reserve_ratio, 0)}).",
        f"- Exogenous selling pressure: shares would trade at a {pct(rp.d_ext, 0)} discount to NAV on days "
        f"{rp.pressure_start}..{rp.pressure_start + rp.pressure_days - 1} ({rp.pressure_days} days).",
        f"- Redemption fee f = {pct(rp.fee)}; it stays in the vault. If the discount exceeds f, arbitrageurs buy "
        "the shares and redeem them in kind (pro-rata ICP + reserve). The vault sells nothing.",
        "- Pressure volume v = share of outstanding shares dumped per pressure day. No measured value: range.",
        "- Whether the redeemer keeps or sells the ICP it received is unknown: both cases. Sales by "
        "redeemers are third-party sales, not vault sales.",
        "- Control: redemption switched off. The discount then stays at the exogenous value.",
        "- NAV is marked at the market price incl. persistent impact. Pool depth L and persistence p "
        "only matter when someone sells ICP into the pool.",
        "",
        "Columns: largest share-price discount to NAV during the pressure window; NAV per share at the end; "
        "shares outstanding at the end vs. start; vault value at the end; ICP sold by the vault; ICP sold by "
        "redeemers.",
        "",
        "| Scenario | Case | L (USD) | p | Max discount | NAV/share at end | Shares left | Vault at end (USD) "
        "| ICP sold by vault | ICP sold by redeemers |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in ("real", "crash"):
        out.append(d_row(name, "control: no redemption", None, None, RedeemableParams(redemption=False)))
        for v in PRESSURE_VOLUMES:
            out.append(d_row(name, f"in kind, redeemer keeps ICP, v = {pct(v)}", None, None,
                             RedeemableParams(pressure_volume=v)))
        for depth in DEPTHS:
            for pers in PERSISTENCES:
                out.append(d_row(name, f"in kind, redeemer sells ICP, v = {pct(BASE_VOLUME)}", depth, pers,
                                 RedeemableParams(pressure_volume=BASE_VOLUME, redeemer_sells_icp=True)))
        for depth in DEPTHS:
            out.append(d_row(name, f"contrast: cash redemption (vault sells), v = {pct(BASE_VOLUME)}", depth, 0.5,
                             RedeemableParams(pressure_volume=BASE_VOLUME, redemption_mode="cash")))
    out.append("")


def section_reading(out):
    out += [
        "## What the numbers mean",
        "",
        "- A: whether a liquidation turns into a same-day spiral depends on pool depth relative to the "
        "position (here 2,000,000 USD of collateral) and on the oracle. With an oracle that sees the pool, "
        "a thin pool turns the first liquidation into a default on the same day.",
        "- A: results are not monotone in p. Real path, L = 10,000,000: p = 0 liquidates again on "
        "2021-05-19 (close -25 %) at a price without carried-over own impact and survives; p = 0.5 meets "
        "the same day at a lower price and loses all collateral (default); p = 1 has its second liquidation "
        "one day earlier and survives. The two surviving runs are then liquidated down to dust over the "
        "following months. Timing relative to single large down days matters as much as the parameters.",
        "- A: in both scenarios the leveraged vault ends below plain holding (control table above); the "
        "difference is the cost of leverage plus liquidation penalty plus own price impact.",
        "- D: with redemption the discount is bounded by the fee; without it, it stays at the exogenous "
        "value. The vault itself never sells ICP. The price of that bound is a smaller vault: the share "
        "count shrinks by the pressure volume every pressure day.",
        "- D: NAV per remaining share is not reduced by redemption (the fee stays in). It falls only through "
        "the ICP price, including the persistent impact of redeemers who sell into the pool.",
        "- Not covered yet: designs B and C, bootstrapped bear paths, measured pool depths.",
        "",
    ]


def build():
    digest = verify_data()
    out = [
        "# Results (draft)",
        "",
        "Generated by `python3 -m scripts.run_scenarios`. Numbers only; every assumption is a parameter in "
        "`icp_vault/`. This is a model, not a forecast.",
        "",
    ]
    section_inputs(out, digest)
    section_a(out)
    section_d(out)
    section_reading(out)
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args(argv)
    text = build()
    if args.stdout:
        print(text)
    else:
        with open(OUT_PATH, "w") as fh:
            fh.write(text)
        print(f"wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
