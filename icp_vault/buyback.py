"""Design C: buyback of the vault's own shares, triggered by an oracle NAV.

The vault holds ICP and a stablecoin buyback budget. Its share token trades in
a share/USD constant-product pool with depth Lt (USD per side). Once a day, at
a public time, the vault reads the ICP price from an oracle and computes

    NAV_oracle = (ICP x oracle price + budget) / shares.

If the share pool price is below NAV_oracle x (1 - threshold), the vault buys
shares from the pool with up to `daily_budget` USD, but never above the limit
price NAV_oracle x (1 - threshold), and burns them.

All prices are normalised: true ICP price 1.0, true NAV 1.0 per share on the
attack day. Depths and amounts are in USD, so the results do not depend on the
ICP price level.

Oracle model. The oracle reads a constant-product ICP/USD pool of depth Lo:
- spot:   one reading (k = 1);
- TWAP:   mean of k hourly readings; the attacker has to hold the price in
          each of the k hours;
- median of deep exchanges via HTTPS outcalls: modelled as a spot reading of a
  very deep pool (default 50M USD).
Between two hourly steps, and between the last reading and the attacker's
unwind, arbitrageurs remove a share `reversion` of the attacker's price push
(in log terms). reversion = 0: nobody arbitrages (flash-like, cost = fees);
reversion = 1: the pool is back at the true price before the next step.

Attack 1 (oracle up + sandwich): the attacker buys ICP in the oracle pool to
lift the reading by factor m. NAV_oracle rises, so the limit price rises above
the true NAV. The attacker then buys shares just before the vault (front-run),
the vault buys at the raised prices, and the attacker sells his shares right
after (back-run). Finally he sells the ICP he bought.

Attack 2 (front-running only): no oracle push. The share already trades at an
exogenous discount d0 below NAV x (1 - threshold), the buyback time and rule
are public. Same sandwich around the vault's buy.

The attacker's choices (m, front-run size) are optimised on a fixed grid with a
local refinement; the reported profit is therefore a lower bound on what an
optimal attacker gets.
"""

import functools
import math
from dataclasses import dataclass

from .market import CPMMPool


@dataclass(frozen=True)
class BuybackParams:
    # Vault on the attack day, in USD at the true ICP price.
    icp_usd: float = 900_000.0
    budget_usd: float = 100_000.0     # total stablecoin buyback budget
    # USD the vault may spend per day. Design choice: run a range.
    daily_budget: float = 10_000.0
    shares: float = 1_000_000.0       # NAV 1.00 USD per share
    # Buy only below NAV_oracle x (1 - threshold). Design choice.
    threshold: float = 0.02
    # Depth of the share/USD pool, USD per side. No such token exists: run a range.
    share_depth: float = 1_000_000.0
    # Fee of both pools (0.3 % is typical for constant-product pools).
    fee: float = 0.003

    @property
    def true_nav(self):
        return (self.icp_usd + self.budget_usd) / self.shares


@dataclass
class OracleParams:
    # Depth of the ICP/USD pool the oracle reads, USD per side. Range 50k-5M; 50M for the
    # median-of-exchanges oracle.
    depth: float = 1_000_000.0
    # Number of hourly readings averaged (1 = spot).
    twap_hours: int = 1
    # Share of the attacker's price push removed by arbitrage between steps (0..1). Unmeasured: range.
    reversion: float = 1.0
    fee: float = 0.003


def oracle_nav(bp, m):
    """NAV per share the vault computes when the oracle reads m x the true ICP price."""
    return (bp.icp_usd * m + bp.budget_usd) / bp.shares


def oracle_push_cost(op, m):
    """Net USD the attacker loses to make every one of k hourly readings equal m (true price 1).

    He buys ICP to lift the pool to m in each hour; arbitrage pulls the pool back by
    `reversion` between hours and once more before he sells all his ICP at the end.
    """
    if m <= 1.0:
        return 0.0
    pool = CPMMPool(1.0, op.depth, op.fee)
    spent, held = 0.0, 0.0
    for h in range(op.twap_hours):
        if h > 0:
            pool.move_to(pool.price ** (1.0 - op.reversion))
        u = pool.usd_to_reach_price(m)
        held += pool.buy_icp(u)
        spent += u
    pool.move_to(pool.price ** (1.0 - op.reversion))
    proceeds = pool.sell_icp(held)
    return spent - proceeds


@dataclass
class SandwichResult:
    attacker_profit: float   # USD, after both pool fees on his trades
    vault_spent: float       # USD the vault paid for shares
    vault_shares: float      # shares bought back and burned
    front_usd: float         # USD the attacker put in before the vault


def buyback_day(bp, share_price, limit, front_usd=0.0):
    """One buyback with an optional sandwich. The share pool starts at `share_price`."""
    pool = CPMMPool(share_price, bp.share_depth, bp.fee)
    got = pool.buy_icp(front_usd) if front_usd > 0 else 0.0
    spend = 0.0
    bought = 0.0
    if pool.price < limit and bp.daily_budget > 0:
        spend = min(bp.daily_budget, pool.usd_to_reach_price(limit))
        bought = pool.buy_icp(spend)
    back = pool.sell_icp(got) if got > 0 else 0.0
    return SandwichResult(back - front_usd, spend, bought, front_usd)


def best_sandwich(bp, share_price, limit, grid=120, refine=40):
    """Front-run size that maximises the attacker's profit (grid + golden-section refinement)."""
    def profit(x):
        return buyback_day(bp, share_price, limit, x).attacker_profit

    best = buyback_day(bp, share_price, limit, 0.0)
    lo_x, hi_x = bp.share_depth * 1e-5, bp.share_depth * 20.0
    xs = [lo_x * (hi_x / lo_x) ** (i / (grid - 1)) for i in range(grid)]
    vals = [profit(x) for x in xs]
    i = max(range(grid), key=lambda j: vals[j])
    if vals[i] > best.attacker_profit:
        a = xs[max(0, i - 1)]
        b = xs[min(grid - 1, i + 1)]
        g = (math.sqrt(5.0) - 1.0) / 2.0
        c, d = b - g * (b - a), a + g * (b - a)
        fc, fd = profit(c), profit(d)
        for _ in range(refine):
            if fc > fd:
                b, d, fd = d, c, fc
                c = b - g * (b - a)
                fc = profit(c)
            else:
                a, c, fc = c, d, fd
                d = a + g * (b - a)
                fd = profit(d)
        cand = [(vals[i], xs[i]), (fc, c), (fd, d)]
        x = max(cand)[1]
        best = buyback_day(bp, share_price, limit, x)
    return best


@dataclass
class AttackResult:
    profit: float            # attacker's net USD after all pool costs (<= 0: does not pay)
    m: float                 # oracle multiplier chosen (1.0 = no push)
    oracle_cost: float
    sandwich: SandwichResult
    loss_per_share: float    # drop of the true NAV per remaining share (0.01 = 1 %)
    best_net: float = 0.0    # best net result over all m > 1, also when negative


def nav_after(bp, sw):
    """True NAV per remaining share after the vault's buy."""
    return (bp.icp_usd + bp.budget_usd - sw.vault_spent) / (bp.shares - sw.vault_shares)


def _result(bp, profit, m, cost, sw):
    return AttackResult(profit, m, cost, sw, 1.0 - nav_after(bp, sw) / bp.true_nav)


def oracle_attack(bp, op, grid=160, m_max=20.0, share_discount=0.0):
    """Attack 1. The share trades at true NAV x (1 - share_discount) before the attack.

    Returns the attacker's best result over the oracle multiplier m. The no-attack
    option (profit 0) is always available, so profit >= 0 means 'does not lose';
    profit > 0 means the attack pays.
    """
    s0 = bp.true_nav * (1.0 - share_discount)
    none = buyback_day(bp, s0, bp.true_nav * (1.0 - bp.threshold), 0.0)
    best = _result(bp, 0.0, 1.0, 0.0, none)
    best_net = -math.inf
    for m, sw in _sandwich_curve(bp, s0, grid, m_max):
        cost = oracle_push_cost(op, m)
        p = sw.attacker_profit - cost
        best_net = max(best_net, p)
        if p > best.profit:
            best = _result(bp, p, m, cost, sw)
    best.best_net = best_net
    return best


@functools.lru_cache(maxsize=None)
def _sandwich_curve(bp, s0, grid, m_max):
    """Best sandwich for each oracle multiplier on the grid; independent of the oracle itself."""
    out = []
    for i in range(1, grid):
        m = m_max ** (i / (grid - 1))
        limit = oracle_nav(bp, m) * (1.0 - bp.threshold)
        out.append((m, best_sandwich(bp, s0, limit)))
    return tuple(out)


def frontrun_attack(bp, share_discount=0.10):
    """Attack 2: sandwich around a predictable buyback, no oracle push."""
    s0 = bp.true_nav * (1.0 - share_discount)
    limit = bp.true_nav * (1.0 - bp.threshold)
    sw = best_sandwich(bp, s0, limit)
    honest = buyback_day(bp, s0, limit, 0.0)
    return sw, honest
