import unittest

from icp_vault.market import CPMMPool


class PoolTest(unittest.TestCase):
    def test_usd_to_reach_price_hits_the_target(self):
        for fee in (0.0, 0.003, 0.01):
            for target in (1.01, 1.5, 4.0):
                pool = CPMMPool(1.0, 1_000_000, fee)
                pool.buy_icp(pool.usd_to_reach_price(target))
                self.assertAlmostEqual(pool.price, target, places=9)

    def test_icp_for_usd_returns_that_usd(self):
        pool = CPMMPool(2.0, 500_000, 0.003)
        q = pool.icp_for_usd(10_000)
        self.assertAlmostEqual(pool.sell_icp(q), 10_000, places=6)

    def test_round_trip_loses_only_fees_without_arbitrage(self):
        pool = CPMMPool(1.0, 1_000_000, 0.003)
        got = pool.buy_icp(100_000)
        back = pool.sell_icp(got)
        self.assertLess(back, 100_000)
        self.assertGreater(back, 100_000 * 0.99)


if __name__ == "__main__":
    unittest.main()
