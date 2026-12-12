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
