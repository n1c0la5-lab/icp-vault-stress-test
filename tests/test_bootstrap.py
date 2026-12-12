import math
import unittest

from icp_vault.bootstrap import bootstrap_paths, days_from, down_days, eligible_starts, log_returns, quantile


def synthetic_closes():
    # Up 200 days, down 200 days, up 200 days. Every daily return is distinct (tiny per-day
    # offset), so a drawn return identifies the day it came from.
    closes, p = [], 10.0
    for i in range(600):
        p *= (1.01 if (i < 200 or i >= 400) else 0.99) + i * 1e-7
        closes.append(p)
    return closes


class BootstrapTest(unittest.TestCase):
    def test_down_source_draws_only_down_phase_returns(self):
        closes = synthetic_closes()
        days = down_days(closes, lookback=180)
        self.assertTrue(days, "precondition: some down days")
        allowed = {round(r, 12) for t, r in enumerate(log_returns(closes)) if t in days}
        paths, starts = bootstrap_paths(closes, days, n_paths=50, length=300, block=30, seed=1)
        self.assertTrue(starts)
        for path in paths:
            self.assertEqual(len(path), 301)
            for a, b in zip(path, path[1:]):
                self.assertIn(round(math.log(b / a), 12), allowed)
        # Precondition for the check above to mean something: the source excludes most days.
        self.assertLess(len(days), len(closes) / 2)

    def test_blocks_lie_wholly_inside_the_source(self):
        closes = synthetic_closes()
        days = down_days(closes)
        for s in eligible_starts(days, len(closes), 30):
            self.assertTrue(all(t in days for t in range(s, s + 30)))

    def test_from_day_drops_early_days(self):
        closes = synthetic_closes()
        starts = eligible_starts(days_from(closes, 366), len(closes), 30)
        self.assertEqual(min(starts), 366)

    def test_same_seed_same_paths(self):
        closes = synthetic_closes()
        days = days_from(closes, 1)
        a, _ = bootstrap_paths(closes, days, n_paths=5, length=100, seed=7)
        b, _ = bootstrap_paths(closes, days, n_paths=5, length=100, seed=7)
        self.assertEqual(a, b)

    def test_quantile(self):
        self.assertEqual(quantile([3, 1, 2], 0.5), 2)
        self.assertAlmostEqual(quantile([0, 10], 0.1), 1.0)


if __name__ == "__main__":
    unittest.main()
