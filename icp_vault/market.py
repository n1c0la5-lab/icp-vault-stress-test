"""Constant-product pool and market price model.

Assumptions (each is a parameter, see MarketParams):
- One ICP/USD constant-product pool (x * y = k). Its depth is given as USD per
  side at the current price and is the same every day, independent of the ICP
  price. Real pool depth tends to shrink when the price falls; this model does
  not do that.
- At the start of each day arbitrage sets the pool to the market price of that
  day. Sales during the day move only the pool price.
- At the end of the day a fraction `impact_persistence` of the day's own price
  impact (log of pool-end / market price) stays in the market price for all
  following days. 0 = fully reverts overnight, 1 = permanent.
"""

import math
from dataclasses import dataclass


@dataclass
class MarketParams:
    # Pool depth in USD per side. No measured value for ICP pools yet: run a range.
    depth_usd: float = 1_000_000.0
    # Swap fee of the pool (typical constant-product pools charge 0.3 %).
    pool_fee: float = 0.003
    # Share of own price impact that stays in later market prices (0..1). Unmeasured: run a range.
    impact_persistence: float = 0.5


class CPMMPool:
    """Constant-product pool holding `icp` ICP and `usd` USD."""

    def __init__(self, price, depth_usd, fee=0.003):
        if price <= 0 or depth_usd <= 0:
            raise ValueError("price and depth must be positive")
        self.usd = float(depth_usd)
        self.icp = self.usd / price
        self.fee = fee

    @property
    def price(self):
        return self.usd / self.icp

    def sell_icp(self, qty):
        """Sell `qty` ICP into the pool. Returns USD received."""
        if qty <= 0:
            return 0.0
        k = self.usd * self.icp
        new_icp = self.icp + qty * (1.0 - self.fee)
        new_usd = k / new_icp
        out = self.usd - new_usd
        self.icp += qty            # the fee stays in the pool
        self.usd = new_usd
        return out

    # The methods below are also used for a pool of the vault's own share token
    # (design C). The asset side is then the share, still stored in `icp`.

    def buy_icp(self, usd_in):
        """Pay `usd_in` USD into the pool. Returns the asset quantity received."""
        if usd_in <= 0:
            return 0.0
        k = self.usd * self.icp
        new_usd_eff = self.usd + usd_in * (1.0 - self.fee)
        new_icp = k / new_usd_eff
        out = self.icp - new_icp
        self.usd += usd_in         # the fee stays in the pool
        self.icp = new_icp
        return out

    def usd_to_reach_price(self, target):
        """USD that buy_icp needs to lift the pool price to `target` (0 if already there)."""
        if target <= self.price:
            return 0.0
        # Price after paying u: (Y + u) * (Y + u (1 - f)) / k. Solve for u.
        k = self.usd * self.icp
        y, f = self.usd, self.fee
        a = 1.0 - f
        b = y * (2.0 - f)
        c = y * y - target * k
        return (-b + math.sqrt(b * b - 4.0 * a * c)) / (2.0 * a)

    def icp_for_usd(self, usd_out):
        """Asset quantity that sell_icp needs to return `usd_out` USD. None if the pool cannot pay it."""
        if usd_out <= 0:
            return 0.0
        if usd_out >= self.usd:
            return None
        k = self.usd * self.icp
        return (k / (self.usd - usd_out) - self.icp) / (1.0 - self.fee)

    def move_to(self, price):
        """Arbitrage trade along the current invariant to `price` (arbitrageur's fee ignored)."""
        k = self.usd * self.icp
        self.usd = math.sqrt(k * price)
        self.icp = math.sqrt(k / price)


class Market:
    """Exogenous price path plus accumulated persistent own impact."""

    def __init__(self, prices, params):
        self.prices = [float(p) for p in prices]
        self.p = params
        self.log_impact = 0.0      # accumulated persistent impact (log)
        self.pool = None
        self.day_price = None

    def market_price(self, t):
        """Exogenous price of day t times the persistent own impact so far."""
        return self.prices[t] * math.exp(self.log_impact)

    def open_day(self, t):
        """Return the market price for day t and reset the pool to it."""
        self.day_price = self.market_price(t)
        self.pool = CPMMPool(self.day_price, self.p.depth_usd, self.p.pool_fee)
        return self.day_price

    def close_day(self):
        """Carry the persistent part of today's own impact into later days."""
        own = math.log(self.pool.price / self.day_price)
        self.log_impact += self.p.impact_persistence * own
        return own
