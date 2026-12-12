"""Run the scenarios for designs A, B, C and D and the bootstrap, and write ERGEBNISSE.md.

Usage (from the repository root, after scripts.fetch_prices):
    python3 -m scripts.run_scenarios            # writes ERGEBNISSE.md
    python3 -m scripts.run_scenarios --stdout   # print instead
"""

import argparse
import hashlib
import math
import os
import sys

from icp_vault.bootstrap import DEFAULT_SEED, bootstrap_paths, days_from, down_days, quantile
from icp_vault.buyback import BuybackParams, OracleParams, buyback_day, frontrun_attack, nav_after, oracle_attack
from icp_vault.leveraged import LeveragedParams, simulate_leveraged
from icp_vault.market import CPMMPool, MarketParams
from icp_vault.paths import DEFAULT_CSV, crash_path, load_closes
from icp_vault.redeemable import RedeemableParams, simulate_redeemable
from icp_vault.senior import MNAV_PATHS, SeniorParams, mnav_fading, mnav_never, simulate_senior

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(REPO_ROOT, "ERGEBNISSE.md")
SHA_PATH = os.path.join(REPO_ROOT, "data", "icpusdt_1d.sha256")

DEPTHS = (100_000, 1_000_000, 10_000_000)
PERSISTENCES = (0.0, 0.5, 1.0)
PRESSURE_VOLUMES = (0.005, 0.02, 0.05)
BASE_VOLUME = 0.02

# Design B
B_FACES = (250_000, 500_000, 1_000_000)
B_RATES = (0.08, 0.10, 0.12)
B_ISSUE_RATES = (0.0005, 0.001, 0.002)
B_MODES = (("suspend", "a: suspend"), ("sell", "b: sell ICP"))

# Design C
ORACLE_DEPTHS = (50_000, 100_000, 250_000, 500_000, 1_000_000, 2_500_000, 5_000_000, 10_000_000, 50_000_000)
TWAP_HOURS = (1, 2, 4, 8, 24)
REVERSIONS = (0.0, 0.5, 1.0)
SHARE_DEPTHS = (50_000, 250_000, 1_000_000, 5_000_000)
DAILY_BUDGETS = (1_000, 10_000, 50_000)
FRONTRUN_DISCOUNT = 0.10

# Bootstrap
BOOT_PATHS = 1000
BOOT_DAYS = 1095
BOOT_BLOCK = 30
BOOT_LOOKBACK = 180
BOOT_FROM_DAY = 366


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
        "## What the numbers mean (A, D)",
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
    ]


def opt_day(day, labels):
    return "never" if day is None else labels[day]


def runway_text(r, n_days):
    return f"> {n_days} (not empty)" if r.reserve_runway is None else str(r.reserve_runway)


def b_run(path, sp, mp):
    r = simulate_senior(path, sp, mp)
    ctrl = simulate_senior(path, SeniorParams(senior_face=sp.senior_face, payout_rate=sp.payout_rate,
                                              reserve_days=sp.reserve_days, empty_mode=sp.empty_mode,
                                              mnav_path=mnav_never, entry_via_pool=sp.entry_via_pool), mp)
    return r, ctrl


def b_cells(name, path, labels, r, ctrl):
    if r.runaway_day is not None:
        return (f"runaway: own purchases lifted the marked price > 10^6 x by {labels[r.runaway_day]} "
                f"| - | - | - | - | - | - | - | - |")
    impact = r.market_price[-1] / path[-1] - 1.0
    return (f"{runway_text(r, len(path))} | {usd(r.total_missed_usd)} ({r.missed_days} d) | "
            f"{r.total_forced_icp:,.0f} | {r.coverage[0]:.2f} | {opt_day(r.coverage_below_one_day, labels)} | "
            f"{r.coverage[-1]:.3f} | {r.nav_per_share[-1]:.4f} ({ctrl.nav_per_share[-1]:.4f}) | "
            f"{pct(r.dilution)} | {pct(impact)} |")


B_HEAD = ("| Reserve runway (days) | Payout missed (USD, days) | Forced ICP sold | Coverage day 0 "
          "| Coverage < 1 from | Coverage at end | NAV/share at end (no issuance) | New shares | "
          "Own impact on price |")
B_ALIGN = "|---:|---:|---:|---:|---|---:|---:|---:|---:|"


def section_b(out):
    sp = SeniorParams()
    daily = sp.senior_face * sp.payout_rate / 365
    out += [
        "## Design B: senior tranche with reserve, no collateral loan",
        "",
        "Assumptions next to the numbers:",
        "",
        f"- Junior capital 1,000,000 USD, one share per USD. Senior notes, face value N = {usd(sp.senior_face)} "
        f"USD (range {', '.join(usd(x) for x in B_FACES)}), fixed payout y = {pct(sp.payout_rate, 0)} a year "
        f"(range {', '.join(pct(x, 0) for x in B_RATES)}), accrued daily ({usd(daily)} USD/day at the default). "
        "The notes are perpetual; N is never repaid.",
        f"- Reserve from the senior proceeds: {sp.reserve_days} days of payout (24 months). The rest of the senior "
        "proceeds and all junior capital buy ICP on day 0 through the pool (unless stated otherwise).",
        "- Payouts come from the reserve. Empty reserve, two modes: (a) suspend, the missing payout is counted as "
        "missed and not owed later; (b) sell ICP through the pool to pay (forced sale).",
        f"- New junior shares only while the share trades above NAV. mNAV = price / NAV is an exogenous path: "
        "none (always 1.0), 1.5 in the first year then 1.0, 2.0 falling linearly to 1.0 over two years. "
        f"Issuance per premium day = {pct(sp.issue_rate)} of outstanding junior shares (range "
        f"{', '.join(pct(x, 2) for x in B_ISSUE_RATES)}), at mNAV x NAV. {pct(sp.issue_to_reserve, 0)} of the proceeds "
        "refill the reserve, the rest buys ICP through the pool. No issuance while junior NAV <= 0.",
        "- NAV per junior share = (ICP x market price + reserve - N) / junior shares. Coverage = (ICP x market "
        "price + reserve) / N. Market price includes the persistent part of the vault's own price impact, as in "
        "A and D, so own purchases mark the vault up.",
        "- Pool depth L and persistence p as in A and D. Default here L = 1,000,000, p = 0.5.",
        "",
        "Columns: days the reserve paid in full; payouts not paid (mode a, or mode b after ICP ran out); ICP sold "
        "to pay the senior; coverage after the day-0 purchase; first day coverage < 1; coverage at the end; NAV "
        "per junior share at the end (in brackets the same run without issuance); growth of the junior share "
        "count; own impact left in the market price at the end.",
        "",
        "| Scenario | mNAV path | Empty reserve " + B_HEAD,
        "|---|---|---" + B_ALIGN,
    ]
    mp = MarketParams()
    for name, path, labels in scenarios():
        for mname, f in MNAV_PATHS.items():
            for mode, mlabel in B_MODES:
                r, ctrl = b_run(path, SeniorParams(mnav_path=f, empty_mode=mode), mp)
                out.append(f"| {name} | {mname} | {mlabel} | " + b_cells(name, path, labels, r, ctrl))
    out += [
        "",
        "Entry and market sensitivity: mNAV 2.0 fading, mode (b). Row 'day-0 price' builds the position at the "
        "day-0 market price without pool cost, as A and D do.",
        "",
        "| Scenario | Entry | L (USD) | p " + B_HEAD,
        "|---|---|---:|---:" + B_ALIGN,
    ]
    for name, path, labels in scenarios():
        for depth in DEPTHS:
            for pers in PERSISTENCES:
                r, ctrl = b_run(path, SeniorParams(mnav_path=mnav_fading, empty_mode="sell"),
                                MarketParams(depth_usd=depth, impact_persistence=pers))
                out.append(f"| {name} | via pool | {usd(depth)} | {pers:.1f} | " + b_cells(name, path, labels, r, ctrl))
        r, ctrl = b_run(path, SeniorParams(mnav_path=mnav_fading, empty_mode="sell", entry_via_pool=False), mp)
        out.append(f"| {name} | day-0 price | {usd(mp.depth_usd)} | {mp.impact_persistence:.1f} | "
                   + b_cells(name, path, labels, r, ctrl))
    out += [
        "",
        "Senior size and payout rate: real path, mNAV 2.0 fading, mode (b), L = 1,000,000, p = 0.5.",
        "",
        "| N (USD) | y " + B_HEAD,
        "|---:|---:" + B_ALIGN,
    ]
    _, closes, dates = scenarios()[0]
    for face in B_FACES:
        for rate in B_RATES:
            r, ctrl = b_run(closes, SeniorParams(senior_face=face, payout_rate=rate, mnav_path=mnav_fading,
                                                 empty_mode="sell"), mp)
            out.append(f"| {usd(face)} | {pct(rate, 0)} | " + b_cells("real", closes, dates, r, ctrl))
    out += [
        "",
        "Issuance rate: crash path, mode (b), L = 1,000,000, p = 0.5.",
        "",
        "| mNAV path | Issue rate/day " + B_HEAD,
        "|---|---:" + B_ALIGN,
    ]
    crash = crash_path()
    labels = [f"day {i}" for i in range(len(crash))]
    for mname, f in MNAV_PATHS.items():
        if f is mnav_never:
            continue
        for rate in B_ISSUE_RATES:
            r, ctrl = b_run(crash, SeniorParams(mnav_path=f, issue_rate=rate, empty_mode="sell"), mp)
            out.append(f"| {mname} | {pct(rate, 2)} | " + b_cells("crash", crash, labels, r, ctrl))
    out.append("")


def money(x):
    return f"{x:,.0f}"


def section_c(out):
    bp = BuybackParams()
    out += [
        "## Design C: buyback triggered by an oracle NAV, two attacks",
        "",
        "Assumptions next to the numbers:",
        "",
        f"- Vault on the attack day: {usd(bp.icp_usd)} USD of ICP, {usd(bp.budget_usd)} USD buyback budget, "
        f"{usd(bp.shares)} shares, true NAV {bp.true_nav:.2f} USD. Daily buyback budget b = {usd(bp.daily_budget)} USD "
        f"(range {', '.join(usd(x) for x in DAILY_BUDGETS)}).",
        f"- The share trades in a share/USD constant-product pool of depth Lt = {usd(bp.share_depth)} USD per side "
        f"(range {', '.join(usd(x) for x in SHARE_DEPTHS)}); fee {pct(bp.fee)} on every pool.",
        f"- Rule: once a day at a public time, if the share pool price < NAV_oracle x (1 - {pct(bp.threshold, 0)}), the "
        "vault buys shares up to b, never above that limit price, and burns them. NAV_oracle = (ICP x oracle "
        "price + budget) / shares.",
        "- Oracles: (1) spot of a thin ICP/USD DEX pool, depth Lo; (2) TWAP of the same pool over k hourly "
        "readings, the attacker has to hold the price in each of the k hours; (3) median of deep exchanges via "
        "HTTPS outcalls, modelled as a spot reading of a 50,000,000 USD pool.",
        "- Reversion r: share of the attacker's push (log price) that arbitrage removes between two hourly steps "
        "and before he can sell his ICP back. r = 0: nobody arbitrages, his round trip costs only fees "
        "(flash-like); r = 1: the pool is back at the true price before his next step. Unmeasured: range.",
        "- Attack 1: push the oracle up by factor m, then sandwich the vault's buy (buy shares before it, sell "
        "them right after), then sell the ICP. Attack 2: no oracle push; the share already trades "
        f"{pct(FRONTRUN_DISCOUNT, 0)} below NAV, so the buyback triggers; same sandwich.",
        "- The attacker's m and front-run size are optimised on a fixed grid with local refinement: the profits "
        "below are lower bounds of what an optimal attacker gets. Profit is after all pool fees and slippage. "
        "Negative numbers are the best the attacker can do when the attack does not pay.",
        "- One attack day. With the default budget the vault can be hit on "
        f"{int(bp.budget_usd / bp.daily_budget)} consecutive days before the budget is gone.",
        "",
        "Control (no attacker, honest oracle, share 10 % below NAV): NAV per remaining share after one day of "
        "buyback.",
        "",
        "| Lt (USD) | b (USD) | Spent (USD) | Shares burned | NAV/share before | NAV/share after |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for lt in SHARE_DEPTHS:
        for b in DAILY_BUDGETS:
            cb = BuybackParams(share_depth=lt, daily_budget=b)
            sw = buyback_day(cb, 0.9 * cb.true_nav, cb.true_nav * (1 - cb.threshold))
            out.append(f"| {usd(lt)} | {usd(b)} | {money(sw.vault_spent)} | {money(sw.vault_shares)} | "
                       f"{cb.true_nav:.4f} | {nav_after(cb, sw):.6f} |")
    for rev in REVERSIONS:
        out += [
            "",
            f"Attack 1, attacker's best net profit in USD per attack day, r = {rev:.1f}, Lt = {usd(bp.share_depth)}, "
            f"b = {usd(bp.daily_budget)}. k = 1 is the spot oracle; the last row (50,000,000) stands for the "
            "median-of-exchanges oracle.",
            "",
            "| Lo (USD) | " + " | ".join(f"k = {k} h" for k in TWAP_HOURS) + " |",
            "|---:|" + "---:|" * len(TWAP_HOURS),
        ]
        for lo in ORACLE_DEPTHS:
            cells = []
            for k in TWAP_HOURS:
                a = oracle_attack(bp, OracleParams(depth=lo, twap_hours=k, reversion=rev))
                cells.append(money(a.profit if a.profit > 0 else a.best_net))
            out.append(f"| {usd(lo)} | " + " | ".join(cells) + " |")
    out += [
        "",
        "Attack 1 in detail, k = 1 (spot), default Lt and b: oracle factor chosen, cost of moving the oracle, "
        "what the vault spent, and the loss of true NAV per remaining share.",
        "",
        "| Oracle | Lo (USD) | r | Profit (USD) | m | Oracle cost (USD) | Vault spent (USD) | Loss per remaining share |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for oname, lo in (("(1) thin DEX spot", 50_000), ("(1) DEX spot", 1_000_000), ("(3) median, deep", 50_000_000)):
        for rev in REVERSIONS:
            a = oracle_attack(bp, OracleParams(depth=lo, twap_hours=1, reversion=rev))
            if a.profit > 0:
                out.append(f"| {oname} | {usd(lo)} | {rev:.1f} | {money(a.profit)} | {a.m:.2f} | "
                           f"{money(a.oracle_cost)} | {money(a.sandwich.vault_spent)} | {pct(a.loss_per_share, 2)} |")
            else:
                out.append(f"| {oname} | {usd(lo)} | {rev:.1f} | does not pay (best {money(a.best_net)}) | - | - | 0 "
                           f"| 0.00 % |")
    out += [
        "",
        "Attack 1, smallest oracle depth Lo on the grid "
        f"({', '.join(usd(x) for x in ORACLE_DEPTHS)}) from which the attack no longer pays, spot oracle (k = 1). "
        "'> 50,000,000' = pays on the whole grid.",
        "",
        "| Lt (USD) | b (USD) | " + " | ".join(f"r = {r:.1f}" for r in REVERSIONS) + " |",
        "|---:|---:|" + "---:|" * len(REVERSIONS),
    ]
    for lt in SHARE_DEPTHS:
        for b in DAILY_BUDGETS:
            cb = BuybackParams(share_depth=lt, daily_budget=b)
            cells = []
            for rev in REVERSIONS:
                safe = None
                for lo in ORACLE_DEPTHS:
                    if oracle_attack(cb, OracleParams(depth=lo, twap_hours=1, reversion=rev)).profit <= 0:
                        safe = lo
                        break
                cells.append("> 50,000,000" if safe is None else usd(safe))
            out.append(f"| {usd(lt)} | {usd(b)} | " + " | ".join(cells) + " |")
    out += [
        "",
        f"Attack 2 (front-running), share {pct(FRONTRUN_DISCOUNT, 0)} below NAV: attacker's profit per day, "
        "shares the vault burns with and without the attacker, and NAV per remaining share after the day.",
        "",
        "| Lt (USD) | b (USD) | Attacker profit/day (USD) | Shares burned (no attacker) | "
        "NAV/share after (no attacker) |",
        "|---:|---:|---:|---:|---:|",
    ]
    for lt in SHARE_DEPTHS:
        for b in DAILY_BUDGETS:
            cb = BuybackParams(share_depth=lt, daily_budget=b)
            sw, honest = frontrun_attack(cb, FRONTRUN_DISCOUNT)
            out.append(f"| {usd(lt)} | {usd(b)} | {money(sw.attacker_profit)} | {money(sw.vault_shares)} "
                       f"({money(honest.vault_shares)}) | {nav_after(cb, sw):.6f} ({nav_after(cb, honest):.6f}) |")
    out.append("")


def qtext(values, fmt, censor=None):
    """'median (10 % .. 90 %)'; values equal to `censor` are shown as '>= censor'."""
    def one(q):
        v = quantile(values, q)
        if censor is not None and v >= censor:
            return f">= {fmt(censor)}"
        return fmt(v)
    return f"{one(0.5)} ({one(0.1)} .. {one(0.9)})"


def section_bootstrap(out):
    dates, closes = load_closes()
    sources = (
        (f"down phases (trailing {BOOT_LOOKBACK}-day return < 0)", down_days(closes, BOOT_LOOKBACK)),
        (f"control: all days from day {BOOT_FROM_DAY} ({dates[BOOT_FROM_DAY]})", days_from(closes, BOOT_FROM_DAY)),
    )
    mp = MarketParams()
    out += [
        "## Scenario: three bear years (block bootstrap)",
        "",
        "Assumptions next to the numbers:",
        "",
        f"- Daily log returns of the real series. A path draws blocks of {BOOT_BLOCK} consecutive days uniformly "
        f"with replacement until {BOOT_DAYS} days are filled (day 0 + {BOOT_DAYS} days). {BOOT_PATHS} paths per "
        f"source, seed {DEFAULT_SEED}. Start price 10 USD (results do not depend on the level; pool depth is in USD).",
        f"- Source (i), down phases: day t belongs to it if close[t] / close[t - {BOOT_LOOKBACK}] - 1 < 0. A block "
        "is eligible only if all its days belong to the source, so blocks keep the order of real days. The "
        "definition is a choice: it includes rebounds inside a falling half-year and needs 180 days of history, "
        "so the listing crash in the first 180 days is not in it.",
        f"- Source (ii), control: every day from day {BOOT_FROM_DAY} on (the first year with the listing crash "
        "dropped), any direction.",
        "- All designs run on the same paths with their defaults; pool L = 1,000,000, p = 0.5. A, B and D start "
        "at the same price, so the listing entry plays no role here.",
        "- B: reserve runway is censored at the path length when the reserve never runs short; such values show "
        "as '>= 1096'. B also runs with p = 0, because with p > 0 issuance-funded purchases mark the vault up "
        "(see the B section). Runaway paths (guard hit) are counted and left out of the quantiles.",
        "",
        "| Source | Days in source | Eligible block starts | Path end / start price, median (10 % .. 90 %) |",
        "|---|---:|---:|---:|",
    ]
    runs = []
    for sname, days in sources:
        paths, starts = bootstrap_paths(closes, days, BOOT_PATHS, BOOT_DAYS, BOOT_BLOCK, DEFAULT_SEED)
        runs.append((sname, paths))
        out.append(f"| {sname} | {len(days)} | {len(starts)} | "
                   f"{qtext([p[-1] / p[0] for p in paths], lambda v: f'{v:.3f}')} |")
    n_prices = BOOT_DAYS + 1
    out += [
        "",
        "Design B on the bootstrap paths: median (10 % .. 90 %) over paths.",
        "",
        "| Source | p | mNAV path | Empty reserve | Reserve runway (days) | Forced ICP sold (% of day-0 ICP) | "
        "Payout missed (USD) | Coverage at end | Paths with coverage < 1 at end | Runaway paths |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for sname, paths in runs:
        for pers in (0.5, 0.0):
            bmp = MarketParams(impact_persistence=pers)
            for mname, f in (("none", mnav_never), ("2.0 fading over 2y", mnav_fading)):
                for mode, mlabel in B_MODES:
                    rw, forced, missed, cov, runaway = [], [], [], [], 0
                    for path in paths:
                        r = simulate_senior(path, SeniorParams(mnav_path=f, empty_mode=mode), bmp)
                        if r.runaway_day is not None:
                            runaway += 1
                            continue
                        rw.append(n_prices if r.reserve_runway is None else r.reserve_runway)
                        forced.append(r.total_forced_icp / r.vault_icp[0])
                        missed.append(r.total_missed_usd)
                        cov.append(r.coverage[-1])
                    below = sum(1 for c in cov if c < 1.0) / len(cov)
                    out.append(f"| {sname} | {pers:.1f} | {mname} | {mlabel} | "
                               f"{qtext(rw, lambda v: f'{v:.0f}', n_prices)} | "
                               f"{qtext(forced, lambda v: pct(v))} | {qtext(missed, usd)} | "
                               f"{qtext(cov, lambda v: f'{v:.3f}')} | {pct(below, 0)} | {runaway} |")
    out += [
        "",
        "Designs A and D on the same paths, core numbers: median (10 % .. 90 %) over paths. D: 90 pressure days "
        f"from day 0 at a 20 % discount, v = {pct(BASE_VOLUME)}, redeemer keeps the ICP. Control: plain holding.",
        "",
        "| Source | A: paths in default | A: forced ICP (% of collateral) | A: equity at end (USD) | "
        "D: max discount | D: NAV/share at end | D: shares left | Plain holding at end (USD) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sname, paths in runs:
        a_def, a_forced, a_eq, d_disc, d_nav, d_sh, hold = [], [], [], [], [], [], []
        for path in paths:
            a = simulate_leveraged(path, LeveragedParams(), mp)
            a_def.append(a.defaulted)
            a_forced.append(a.total_forced_icp / (2_000_000 / path[0]))
            a_eq.append(a.equity[-1])
            rp = RedeemableParams(pressure_volume=BASE_VOLUME)
            d = simulate_redeemable(path, rp, mp)
            d_disc.append(max(d.discount))
            d_nav.append(d.nav_per_share[-1])
            d_sh.append(d.shares[-1] / d.shares[0])
            hold.append(1_000_000 * path[-1] / path[0])
        out.append(f"| {sname} | {pct(sum(a_def) / len(a_def), 0)} | {qtext(a_forced, lambda v: pct(v, 0))} | "
                   f"{qtext(a_eq, usd)} | {qtext(d_disc, lambda v: pct(v))} | "
                   f"{qtext(d_nav, lambda v: f'{v:.4f}')} | {qtext(d_sh, lambda v: pct(v))} | {qtext(hold, usd)} |")
    out.append("")


def section_compare(out):
    _, closes, dates = scenarios()[0]
    mp = MarketParams()
    start_icp_a = 2_000_000 / closes[0]
    a = simulate_leveraged(closes, LeveragedParams(), mp)
    b_a = simulate_senior(closes, SeniorParams(mnav_path=mnav_fading, empty_mode="suspend"), mp)
    b_b = simulate_senior(closes, SeniorParams(mnav_path=mnav_fading, empty_mode="sell"), mp)
    d = simulate_redeemable(closes, RedeemableParams(pressure_volume=BASE_VOLUME), mp)
    bp = BuybackParams()
    c_day = buyback_day(bp, (1.0 - 0.20) * bp.true_nav, bp.true_nav * (1 - bp.threshold))
    c_disc = 0.20
    # share pool price after the vault's buy, relative to NAV
    pool = CPMMPool((1.0 - c_disc) * bp.true_nav, bp.share_depth, bp.fee)
    pool.buy_icp(c_day.vault_spent)
    c_after = 1.0 - pool.price / bp.true_nav
    pays = [lo for lo in ORACLE_DEPTHS
            if oracle_attack(bp, OracleParams(depth=lo, twap_hours=1, reversion=1.0)).profit > 0]
    pays_r0 = [lo for lo in ORACLE_DEPTHS
               if oracle_attack(bp, OracleParams(depth=lo, twap_hours=1, reversion=0.0)).profit > 0]
    fr, _ = frontrun_attack(bp, FRONTRUN_DISCOUNT)
    out += [
        "## Comparison A / B / C / D",
        "",
        "Real path from the listing, L = 1,000,000, p = 0.5, defaults of each design; C at its defaults "
        "(one day). Short-selling pressure: exogenous 20 % discount.",
        "",
        "| Design | Forced ICP sales by the vault | Discount to NAV under 20 % pressure | Oracle needed | Attack surface "
        "in this model |",
        "|---|---|---|---|---|",
        f"| A leveraged | {a.total_forced_icp:,.0f} ICP = {pct(a.total_forced_icp / start_icp_a, 0)} of the collateral, "
        f"default {dates[a.default_day] if a.defaulted else 'none'} | not bounded by the design (exogenous) | yes: "
        "the liquidation trigger | price oracle and thin pool: own liquidation sales trigger further "
        "liquidations on the same day |",
        f"| B senior + reserve | mode (a): {b_a.total_forced_icp:,.0f}, but {usd(b_a.total_missed_usd)} USD of "
        f"payouts missed; mode (b): {b_b.total_forced_icp:,.0f} ICP = "
        f"{pct(b_b.total_forced_icp / b_b.vault_icp[0], 0)} of the day-0 ICP | not bounded by the design (mNAV is "
        "an assumed path) | for the issuance check (price > NAV?) and for coverage | a low oracle would make the "
        "vault issue shares below true NAV (not simulated); results depend on the assumed premium |",
        f"| C buyback | 0 (buys with the stablecoin budget only) | {pct(c_disc, 0)} before, {pct(c_after, 1)} after "
        f"one buyback day (Lt = {usd(bp.share_depth)}, b = {usd(bp.daily_budget)}); bounded only while the budget "
        "lasts and outweighs the selling | yes: NAV for the trigger | oracle push + sandwich pays at oracle depth "
        f"<= {usd(max(pays)) if pays else '-'} (r = 1) and <= {usd(max(pays_r0)) if pays_r0 else '-'} (r = 0); "
        f"front-running takes {usd(fr.attacker_profit)} USD/day at {pct(FRONTRUN_DISCOUNT, 0)} discount |",
        f"| D redeemable in kind | {d.total_forced_icp:,.0f} | <= fee ({pct(RedeemableParams().fee)}) | no: "
        "redemption pays out the vault's own holdings | none found here; price: the vault shrinks with every "
        f"redemption wave ({pct(d.shares[-1] / d.shares[0])} of the shares left after 90 days at v = "
        f"{pct(BASE_VOLUME)}) |",
        "",
    ]


def section_reading_bc(out):
    out += [
        "## What the numbers mean (B, C, bootstrap)",
        "",
        "- B: the reserve itself is plain arithmetic. Without issuance it lasts exactly reserve / daily payout "
        "(730 days), whatever ICP does. Everything else depends on issuance, and issuance is only possible while "
        "junior NAV is positive, i.e. while coverage is above 1. On the real path from the listing coverage "
        "falls below 1 within four weeks; issuance stops, and the premium paths add only 46-61 days of runway.",
        "- B: with any premium and positive junior NAV the default issuance rate refills the reserve far faster "
        "than the payout drains it, so the runway is then open-ended. The weak point is not the reserve but "
        "the assumption that a premium exists in a falling market.",
        "- B: own purchases through the pool are marked into NAV via the persistent impact p. With p > 0 the "
        "vault looks richer the more it buys; with a thin pool and p = 1 this loops without bound (rows marked "
        "runaway). Read B results at p = 0 as the version without that effect.",
        "- B mode (a) never sells ICP but misses payouts; mode (b) keeps paying while there is ICP and then "
        "misses the rest. On the real path both end with coverage near 0: the senior notes are not covered by "
        "the design, only by the ICP price.",
        "- C: with an honest oracle a buyback below NAV raises NAV per remaining share (control table). The gain "
        "is small: the vault can only buy up to its limit price, and a thin share pool reaches it fast.",
        "- C attack 1: the attack needs both a movable oracle and a buy the attacker can sandwich. Without "
        "arbitrage between his steps (r = 0) a TWAP window does not help at all, because holding the price "
        "costs nothing extra; TWAP only helps when arbitrage pulls the pool back between hours. Against a "
        "50,000,000 USD oracle the attack does not pay at the default budget, but with b = 50,000 and r = 0 it "
        "still pays up to 5,000,000-10,000,000 USD of oracle depth, depending on Lt.",
        "- C attack 2 needs no oracle: every day with a discount, a front-runner takes part of the gain the "
        "buyback would give the remaining holders. The vault burns fewer shares for the same money.",
        "- Bootstrap: on down-phase paths the median ICP price ends at about 7 % of its start after three years. "
        "A defaults on nearly every such path; D keeps its discount at the fee; B without premium ends with "
        "coverage below 1 on most paths and has to either sell ICP or miss payouts once the 730-day reserve is "
        "gone.",
        "- Bootstrap B with premium: the coverage quantiles at p = 0.5 include the mark-up loop above; the p = 0 "
        "rows are the cleaner reading.",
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
    section_b(out)
    section_c(out)
    section_bootstrap(out)
    section_compare(out)
    section_reading_bc(out)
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
