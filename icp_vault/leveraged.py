"""Design A: classic leveraged DeFi vault.

The vehicle holds ICP as collateral and owes stablecoin debt. Liquidation
follows the usual lending-protocol pattern: if LTV exceeds the threshold, a
liquidator repays debt R and seizes collateral worth R * (1 + penalty) at the
oracle price, enough to bring LTV back to the start LTV. The seized ICP is sold
through the pool, which lowers the pool price. LTV is then checked again on the
same day; this repeats (the spiral) until LTV is below the threshold or equity
is <= 0. At equity <= 0 all remaining collateral is seized and sold (default);
debt not covered is bad debt.

Assumptions:
- The position (start LTV) is already built at the day-0 market price; the cost
  of building it through the pool is not modelled.
- Liquidators always act, even when their sale is unprofitable for them.
- No interest on the debt.
"""

from dataclasses import dataclass, field

from .market import Market, MarketParams


@dataclass
class LeveragedParams:
    capital_usd: float = 1_000_000.0
    start_ltv: float = 0.50            # debt / collateral value after building the position
    liquidation_ltv: float = 0.80      # liquidation starts above this LTV
    penalty: float = 0.05              # liquidation bonus to the liquidator
    # Oracle used for the LTV check. True: the pool spot price (sees its own
    # liquidation sales within the day, worst case). False: the day's market
    # price (blind to intraday own impact, like a slow external oracle).
    oracle_spot: bool = True
    max_rounds_per_day: int = 1000     # safety cap; reported if hit


@dataclass
class LeveragedResult:
    equity: list = field(default_factory=list)        # end-of-day equity in USD (marked at market price)
    rounds: list = field(default_factory=list)        # liquidation rounds per day
    forced_icp: list = field(default_factory=list)    # ICP sold by liquidation per day
    market_price: list = field(default_factory=list)  # end-of-day market price incl. persistent impact
    defaulted: bool = False
    default_day: int = None
    bad_debt_usd: float = 0.0
    hit_round_cap: bool = False

    @property
    def total_forced_icp(self):
        return sum(self.forced_icp)

    @property
    def max_rounds(self):
        return max(self.rounds) if self.rounds else 0

    @property
    def liquidation_days(self):
        return sum(1 for r in self.rounds if r > 0)


def simulate_leveraged(prices, params=None, market_params=None):
    lp = params or LeveragedParams()
    mp = market_params or MarketParams()
    market = Market(prices, mp)
    res = LeveragedResult()

    p0 = market.open_day(0)
    collateral_value = lp.capital_usd / (1.0 - lp.start_ltv)
    collateral = collateral_value / p0       # ICP
    debt = collateral_value - lp.capital_usd  # USD

    for t in range(len(prices)):
        if t > 0:
            market.open_day(t)
        rounds = 0
        sold = 0.0
        if not res.defaulted:
            while True:
                oracle = market.pool.price if lp.oracle_spot else market.day_price
                value = collateral * oracle
                if value - debt <= 0:
                    # default: everything seized and sold
                    cover = value / (1.0 + lp.penalty)
                    res.bad_debt_usd = max(0.0, debt - cover)
                    if collateral > 0:  # a round is a sale; nothing left means no extra round
                        market.pool.sell_icp(collateral)
                        sold += collateral
                        rounds += 1
                    collateral, debt = 0.0, 0.0
                    res.defaulted, res.default_day = True, t
                    break
                if debt / value <= lp.liquidation_ltv:
                    break
                if rounds >= lp.max_rounds_per_day:
                    res.hit_round_cap = True
                    break
                # repay R so that (debt - R) / (value - R*(1+pen)) = start_ltv
                repay = (debt - lp.start_ltv * value) / (1.0 - lp.start_ltv * (1.0 + lp.penalty))
                seize = repay * (1.0 + lp.penalty) / oracle
                if seize >= collateral:
                    seize = collateral
                    repay = collateral * oracle / (1.0 + lp.penalty)
                collateral -= seize
                debt -= repay
                market.pool.sell_icp(seize)
                sold += seize
                rounds += 1
        market.close_day()
        mark = market.market_price(t)
        res.rounds.append(rounds)
        res.forced_icp.append(sold)
        res.market_price.append(mark)
        res.equity.append(collateral * mark - debt)
    return res
