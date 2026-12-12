import unittest

from icp_vault.leveraged import LeveragedParams, simulate_leveraged
from icp_vault.market import MarketParams
from icp_vault.paths import crash_path


class LiquidationSpiralTest(unittest.TestCase):
    """Own liquidation sales move the pool; a thin pool must cause several rounds on one day."""

    def setUp(self):
        self.path = crash_path()

    def test_thin_pool_gives_more_than_one_round_on_a_day(self):
        res = simulate_leveraged(self.path, market_params=MarketParams(depth_usd=100_000))
        self.assertGreater(res.max_rounds, 1)

    def test_very_deep_pool_gives_at_most_one_round_per_day(self):
        res = simulate_leveraged(self.path, market_params=MarketParams(depth_usd=1e13))
        self.assertGreater(res.liquidation_days, 0, "crash must trigger at least one liquidation")
        self.assertLessEqual(res.max_rounds, 1)

    def test_round_count_equals_sales_on_that_day(self):
        # A round is one sale of collateral. When a liquidation already takes all
        # collateral, the following default must not count as another round.
        # The gap path jumps to LTV ~0.98 in one day: restoring the start LTV would need
        # more collateral than exists, so the first liquidation takes everything.
        gap = [10.0, 5.1, 5.1]
        for path in (self.path, gap):
            for depth in (100_000, 1_000_000, 10_000_000, 1e13):
                for oracle_spot in (True, False):
                    res = simulate_leveraged(path, LeveragedParams(oracle_spot=oracle_spot),
                                             MarketParams(depth_usd=depth))
                    for t, r in enumerate(res.rounds):
                        if res.forced_icp[t] == 0.0:
                            self.assertEqual(r, 0, f"day {t}: rounds without a sale")
                    if path is gap and not oracle_spot:
                        self.assertTrue(res.defaulted)
                        self.assertEqual(res.max_rounds, 1, "default after a full seizure is not a new round")

    def test_thin_pool_second_round_sells_collateral(self):
        res = simulate_leveraged(self.path, market_params=MarketParams(depth_usd=100_000))
        day = res.rounds.index(res.max_rounds)
        start_icp = 2_000_000 / self.path[0]
        # more than one round, and the day's sales exceed a single target liquidation
        self.assertGreater(res.max_rounds, 1)
        self.assertAlmostEqual(res.forced_icp[day], start_icp, places=6)

    def test_forced_sales_are_counted(self):
        res = simulate_leveraged(self.path, market_params=MarketParams(depth_usd=1e13))
        self.assertGreater(res.total_forced_icp, 0)

    def test_no_liquidation_without_drawdown(self):
        res = simulate_leveraged([10.0] * 50, market_params=MarketParams(depth_usd=100_000))
        self.assertEqual(res.total_forced_icp, 0)
        self.assertFalse(res.defaulted)

    def test_deep_pool_without_persistence_survives_the_crash(self):
        lp = LeveragedParams()
        res = simulate_leveraged(self.path, lp, MarketParams(depth_usd=1e13, impact_persistence=0.0))
        self.assertFalse(res.defaulted)
        self.assertGreater(res.equity[-1], 0)


if __name__ == "__main__":
    unittest.main()
