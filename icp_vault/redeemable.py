"""Design D: shares redeemable against the vault.

The vault holds ICP and optionally a stablecoin reserve (share `reserve_ratio`
of the starting capital). Shares are issued at NAV on day 0.

Selling pressure on the shares is exogenous: on pressure days the shares would
trade at a discount `d_ext` to NAV. With redemption enabled and d_ext > fee,
arbitrageurs buy the discounted shares and redeem them. The share price then
cannot fall below NAV * (1 - fee), so the effective discount is min(d_ext, fee).

Redemption modes:
- "in_kind": the redeemer receives the pro-rata share of ICP and reserve, minus
  the fee (which stays in the vault). The vault sells nothing.
- "cash": the vault sells the ICP part through the pool and pays out USD. This
  is a contrast case only; it creates forced ICP sales by the vault.

How many shares are dumped per pressure day is not known. It is the parameter
`pressure_volume` (fraction of outstanding shares per day); run a range.
Whether the redeemer then sells the ICP it received is a separate parameter
(`redeemer_sells_icp`). Those sales are counted as third-party sales, not as
vault sales.
"""

from dataclasses import dataclass, field

from .market import Market, MarketParams


@dataclass
class RedeemableParams:
    capital_usd: float = 1_000_000.0
    reserve_ratio: float = 0.0       # share of capital held as stablecoin reserve
    redemption: bool = True          # False = control case without redemption
    redemption_mode: str = "in_kind"  # "in_kind" or "cash"
    fee: float = 0.005               # redemption fee, stays in the vault
    d_ext: float = 0.20              # exogenous discount on pressure days
    pressure_start: int = 0          # first pressure day (index into the path)
    pressure_days: int = 90
    # Fraction of outstanding shares sold under pressure per day. Unmeasured: run a range.
    pressure_volume: float = 0.02
    # Does the redeemer sell the received ICP through the pool? Unknown: run both.
    redeemer_sells_icp: bool = False


@dataclass
class RedeemableResult:
    discount: list = field(default_factory=list)          # effective discount of share price to NAV
    nav_per_share: list = field(default_factory=list)     # USD
    shares: list = field(default_factory=list)
    vault_usd: list = field(default_factory=list)         # total vault value in USD
    vault_icp: list = field(default_factory=list)
    forced_icp: list = field(default_factory=list)        # ICP sold by the vault itself
    third_party_icp: list = field(default_factory=list)   # ICP sold by redeemers
    market_price: list = field(default_factory=list)

    @property
    def total_forced_icp(self):
        return sum(self.forced_icp)

    @property
    def total_third_party_icp(self):
        return sum(self.third_party_icp)


def redeem_in_kind(icp, reserve, shares, n, fee):
    """Redeem n shares in kind. Returns (icp_out, reserve_out); fee stays in the vault."""
    part = (n / shares) * (1.0 - fee)
    return icp * part, reserve * part


def simulate_redeemable(prices, params=None, market_params=None):
    rp = params or RedeemableParams()
    mp = market_params or MarketParams()
    if rp.redemption_mode not in ("in_kind", "cash"):
        raise ValueError("redemption_mode must be 'in_kind' or 'cash'")
    market = Market(prices, mp)
    res = RedeemableResult()

    p0 = market.open_day(0)
    reserve = rp.capital_usd * rp.reserve_ratio
    icp = (rp.capital_usd - reserve) / p0
    shares = rp.capital_usd  # NAV 1.0 USD per share on day 0

    for t in range(len(prices)):
        if t > 0:
            market.open_day(t)
        pressure = rp.pressure_start <= t < rp.pressure_start + rp.pressure_days
        d_ext = rp.d_ext if pressure else 0.0
        sold_vault = 0.0
        sold_third = 0.0
        discount = d_ext
        if rp.redemption and d_ext > rp.fee and shares > 0:
            discount = rp.fee
            n = shares * rp.pressure_volume
            icp_out, res_out = redeem_in_kind(icp, reserve, shares, n, rp.fee)
            icp -= icp_out
            reserve -= res_out
            shares -= n
            if rp.redemption_mode == "cash":
                market.pool.sell_icp(icp_out)   # vault converts the ICP part to USD itself
                sold_vault += icp_out
            elif rp.redeemer_sells_icp:
                market.pool.sell_icp(icp_out)
                sold_third += icp_out
        market.close_day()
        mark = market.market_price(t)
        vault = icp * mark + reserve
        res.discount.append(discount)
        res.nav_per_share.append(vault / shares if shares > 0 else 0.0)
        res.shares.append(shares)
        res.vault_usd.append(vault)
        res.vault_icp.append(icp)
        res.forced_icp.append(sold_vault)
        res.third_party_icp.append(sold_third)
        res.market_price.append(mark)
    return res
