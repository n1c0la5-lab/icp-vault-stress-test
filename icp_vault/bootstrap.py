"""Block bootstrap of daily ICP returns.

Daily log returns r[t] = ln(close[t] / close[t-1]) for t >= 1. A block is a run
of `block` consecutive returns r[s], ..., r[s + block - 1]. A block start s is
eligible if every return in the block belongs to the chosen source:

- "down": days t with t >= lookback and close[t] / close[t - lookback] - 1 < 0,
  i.e. the trailing `lookback`-day return on that day is negative
  ("down phases"; lookback 180 by default).
- "from_day": days t >= `from_day` (default 366: drops the first year after the
  listing, including the listing crash).

A path draws eligible blocks uniformly with replacement, concatenates them and
cuts the return series to `days`. Prices start at `start_price` and follow
exp(cumulative return). The first price is day 0, so a path has days + 1 prices.
"""

import math
import random

DEFAULT_SEED = 20261212


def log_returns(closes):
    """r[t] for t = 1..n-1, returned as a list indexed by t (r[0] is None)."""
    return [None] + [math.log(closes[t] / closes[t - 1]) for t in range(1, len(closes))]


def down_days(closes, lookback=180):
    """Set of day indices whose trailing `lookback`-day return is negative."""
    return {t for t in range(lookback, len(closes)) if closes[t] / closes[t - lookback] - 1.0 < 0.0}


def days_from(closes, from_day=366):
    return set(range(max(1, from_day), len(closes)))


def eligible_starts(days, n, block=30):
    """Block starts s (1 <= s, s + block - 1 <= n - 1) whose whole block lies in `days`."""
    return [s for s in range(1, n - block + 1) if all(t in days for t in range(s, s + block))]


def bootstrap_paths(closes, days, n_paths=1000, length=1095, block=30, seed=DEFAULT_SEED,
                    start_price=10.0):
    """Return (paths, starts): n_paths price lists of length + 1, and the eligible block starts."""
    r = log_returns(closes)
    starts = eligible_starts(days, len(closes), block)
    if not starts:
        raise ValueError("no eligible block")
    rng = random.Random(seed)
    n_blocks = -(-length // block)
    paths = []
    for _ in range(n_paths):
        rets = []
        for _ in range(n_blocks):
            s = starts[rng.randrange(len(starts))]
            rets.extend(r[s:s + block])
        rets = rets[:length]
        price = start_price
        path = [price]
        for x in rets:
            price *= math.exp(x)
            path.append(price)
        paths.append(path)
    return paths, starts


def quantile(values, q):
    """Linear-interpolation quantile (same convention as the common 'linear' method)."""
    xs = sorted(values)
    if not xs:
        raise ValueError("empty")
    pos = (len(xs) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)
