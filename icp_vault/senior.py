"""Design B: senior tranche with a fixed payout from a stablecoin reserve, no collateral loan.

Capital structure on day 0:
- Junior (common) shares: `junior_usd` buys ICP; one share per USD.
- Senior notes with face value N pay a fixed yearly rate y, accrued daily
  (N * y / 365 per day). Part of the senior proceeds goes into a stablecoin
  reserve (`reserve_days` of payouts), the rest buys ICP.
- Purchases go through the constant-product pool (switch `entry_via_pool`).

Every day:
1. The day's payout is taken from the reserve. If the reserve is short:
   - mode "suspend": the missing part is not paid (counted as missed payout);
   - mode "sell": ICP is sold through the pool to raise it (forced sale).
2. New junior shares are issued only if the junior share trades above NAV.
   The ratio market price / NAV (mNAV) is an exogenous path (`mnav_path`).
   Each issuing day sells `issue_rate` x outstanding junior shares at
   mNAV x NAV per share. A share `issue_to_reserve` of the proceeds refills
   the reserve, the rest buys ICP through the pool.

NAV per junior share = (ICP x market price + reserve - N) / junior shares.
Senior coverage = (ICP x market price + reserve) / N. The senior notes are
perpetual: N is never repaid inside the simulation.
"""

import math
from dataclasses import dataclass, field

from .market import Market, MarketParams

DAYS_PER_YEAR = 365
# Guard, not an assumption: stop when own purchases have lifted the marked ICP price by more
# than this factor. Issuance-funded buying marks up NAV, which raises the next issue; with a
# thin pool and persistent impact this loop has no bound and floats overflow.
RUNAWAY_FACTOR = 1e6


def mnav_never(t):
    """mNAV path (i): never a premium."""
    return 1.0


def mnav_first_year(t, premium=1.5, days=DAYS_PER_YEAR):
    """mNAV path (ii): `premium` during the first year, 1.0 afterwards."""
    return premium if t < days else 1.0


def mnav_fading(t, start=2.0, days=2 * DAYS_PER_YEAR):
    """mNAV path (iii): `start` on day 0, linearly down to 1.0 over `days`, then 1.0."""
    if t >= days:
        return 1.0
    return start + (1.0 - start) * t / days


MNAV_PATHS = {
    "none": mnav_never,
    "1.5 first year": mnav_first_year,
    "2.0 fading over 2y": mnav_fading,
}


@dataclass
class SeniorParams:
    junior_usd: float = 1_000_000.0
    # Senior face value N. No market for such notes exists yet: run a range.
    senior_face: float = 500_000.0
    # Fixed yearly payout rate y on N. Range 8-12 % (comparable listed preferreds).
    payout_rate: float = 0.10
    # Reserve funded from the senior proceeds, in days of payout (730 = 24 months).
    reserve_days: int = 730
    # "suspend": skip what the reserve cannot pay; "sell": sell ICP through the pool.
    empty_mode: str = "suspend"
    # mNAV path, function of the day index. Exogenous: market price / NAV of the junior share.
    mnav_path: object = mnav_never
    # Junior shares issued per premium day, as a share of outstanding junior shares. Unmeasured: range.
    issue_rate: float = 0.001
    # Share of issuance proceeds that refills the reserve; the rest buys ICP.
    issue_to_reserve: float = 0.5
    # True: the day-0 ICP purchase goes through the pool (price impact); False: at the day-0 price.
    entry_via_pool: bool = True


@dataclass
class SeniorResult:
    reserve: list = field(default_factory=list)        # USD, end of day
    vault_icp: list = field(default_factory=list)
    coverage: list = field(default_factory=list)       # (ICP value + reserve) / N
    nav_per_share: list = field(default_factory=list)  # junior NAV per share, USD
    shares: list = field(default_factory=list)         # junior shares outstanding
    issued: list = field(default_factory=list)         # junior shares issued per day
    forced_icp: list = field(default_factory=list)     # ICP sold to pay the senior per day
    missed_usd: list = field(default_factory=list)     # payout not paid per day
    market_price: list = field(default_factory=list)
    reserve_empty_day: int = None   # first day the reserve could not pay the full payout
    coverage_below_one_day: int = None
    entry_price_paid: float = None  # average ICP price of the day-0 purchase
    daily_payout: float = 0.0
    start_shares: float = 0.0
    runaway_day: int = None         # day the guard stopped the run (see RUNAWAY_FACTOR)

    @property
    def total_forced_icp(self):
        return sum(self.forced_icp)

    @property
    def total_missed_usd(self):
        return sum(self.missed_usd)

    @property
    def missed_days(self):
        return sum(1 for m in self.missed_usd if m > 0)

    @property
    def total_issued(self):
        return sum(self.issued)

    @property
    def reserve_runway(self):
        """Days the reserve paid in full; None if it never ran short within the path."""
        return self.reserve_empty_day

    @property
    def dilution(self):
        """Growth of the junior share count through issuance (0.25 = 25 % more shares)."""
        return self.shares[-1] / self.start_shares - 1.0


def issue_shares(equity, shares, n, mnav):
    """Issue n shares at mnav x NAV. Returns (new_equity, new_shares, proceeds)."""
    nav = equity / shares
    proceeds = n * mnav * nav
    return equity + proceeds, shares + n, proceeds


def simulate_senior(prices, params=None, market_params=None):
    sp = params or SeniorParams()
    mp = market_params or MarketParams()
    if sp.empty_mode not in ("suspend", "sell"):
        raise ValueError("empty_mode must be 'suspend' or 'sell'")
    market = Market(prices, mp)
    res = SeniorResult()

    p0 = market.open_day(0)
    daily = sp.senior_face * sp.payout_rate / DAYS_PER_YEAR
    reserve = min(sp.senior_face, daily * sp.reserve_days)
    buy_usd = sp.junior_usd + sp.senior_face - reserve
    if sp.entry_via_pool:
        icp = market.pool.buy_icp(buy_usd)
    else:
        icp = buy_usd / p0
    res.entry_price_paid = buy_usd / icp if icp > 0 else None
    shares = sp.junior_usd  # one junior share per USD of junior capital
    res.daily_payout = daily
    res.start_shares = shares

    for t in range(len(prices)):
        if t > 0:
            market.open_day(t)
        sold = 0.0
        missed = 0.0
        # 1. payout
        pay = min(reserve, daily)
        reserve -= pay
        short = daily - pay
        if short > daily * 1e-9:
            if res.reserve_empty_day is None:
                res.reserve_empty_day = t
            if sp.empty_mode == "sell":
                need = market.pool.icp_for_usd(short)
                if need is None or need > icp:
                    need = icp
                got = market.pool.sell_icp(need)
                icp -= need
                sold = need
                missed = max(0.0, short - got)
            else:
                missed = short
        # 2. issuance above NAV
        n_new = 0.0
        mnav = sp.mnav_path(t)
        equity = icp * market.pool.price + reserve - sp.senior_face
        if mnav > 1.0 and equity > 0 and sp.issue_rate > 0:
            n_new = shares * sp.issue_rate
            _, shares, proceeds = issue_shares(equity, shares, n_new, mnav)
            to_reserve = proceeds * sp.issue_to_reserve
            reserve += to_reserve
            icp += market.pool.buy_icp(proceeds - to_reserve)
        market.close_day()
        if market.log_impact > math.log(RUNAWAY_FACTOR):
            res.runaway_day = t
            break
        mark = market.market_price(t)
        assets = icp * mark + reserve
        cov = assets / sp.senior_face if sp.senior_face > 0 else float("inf")
        if cov < 1.0 and res.coverage_below_one_day is None:
            res.coverage_below_one_day = t
        res.reserve.append(reserve)
        res.vault_icp.append(icp)
        res.coverage.append(cov)
        res.nav_per_share.append((assets - sp.senior_face) / shares)
        res.shares.append(shares)
        res.issued.append(n_new)
        res.forced_icp.append(sold)
        res.missed_usd.append(missed)
        res.market_price.append(mark)
    return res
