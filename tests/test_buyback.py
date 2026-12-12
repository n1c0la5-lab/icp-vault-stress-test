import unittest

from icp_vault.buyback import (BuybackParams, OracleParams, buyback_day, frontrun_attack, nav_after,
                               oracle_attack, oracle_push_cost)


class ControlBuybackTest(unittest.TestCase):
    def test_buyback_below_true_nav_raises_nav_per_remaining_share(self):
        # No attacker, honest oracle: the share trades 10 % below NAV.
        for depth in (50_000, 1_000_000, 5_000_000):
            for budget in (1_000.0, 10_000.0, 50_000.0):
                bp = BuybackParams(share_depth=depth, daily_budget=budget)
                sw = buyback_day(bp, 0.90 * bp.true_nav, bp.true_nav * (1 - bp.threshold))
                self.assertGreater(nav_after(bp, sw), bp.true_nav + 1e-9, f"L={depth} b={budget}")

    def test_no_buyback_when_share_trades_at_nav(self):
        bp = BuybackParams()
        sw = buyback_day(bp, bp.true_nav, bp.true_nav * (1 - bp.threshold))
        self.assertEqual(sw.vault_spent, 0.0)


class OracleAttackTest(unittest.TestCase):
    def test_does_not_pay_against_median_of_deep_exchanges(self):
        bp = BuybackParams()
        for rev in (0.0, 0.5, 1.0):
            res = oracle_attack(bp, OracleParams(depth=50_000_000, twap_hours=1, reversion=rev))
            self.assertLessEqual(res.profit, 0.0, f"reversion={rev}")
            self.assertLess(res.best_net, 0.0, f"reversion={rev}")

    def test_pays_against_thin_spot_pool(self):
        bp = BuybackParams()
        for rev in (0.0, 0.5, 1.0):
            res = oracle_attack(bp, OracleParams(depth=50_000, twap_hours=1, reversion=rev))
            self.assertGreater(res.profit, 0.0, f"reversion={rev}")
            self.assertGreater(res.loss_per_share, 0.0, "remaining holders must lose")

    def test_no_budget_no_gain(self):
        bp = BuybackParams(daily_budget=0.0)
        for depth in (50_000, 1_000_000, 50_000_000):
            for rev in (0.0, 1.0):
                res = oracle_attack(bp, OracleParams(depth=depth, reversion=rev))
                self.assertLessEqual(res.profit, 0.0)
                self.assertLess(res.best_net, 0.0)

    def test_twap_costs_more_than_spot_when_arbitrage_reverts(self):
        for m in (1.05, 1.5, 3.0):
            spot = oracle_push_cost(OracleParams(depth=1_000_000, twap_hours=1, reversion=1.0), m)
            twap = oracle_push_cost(OracleParams(depth=1_000_000, twap_hours=8, reversion=1.0), m)
            self.assertGreater(twap, 4 * spot, f"m={m}")


class FrontRunTest(unittest.TestCase):
    def test_frontrun_pays_and_takes_shares_from_the_vault(self):
        bp = BuybackParams(share_depth=1_000_000, daily_budget=10_000)
        sw, honest = frontrun_attack(bp)
        self.assertGreater(sw.attacker_profit, 0.0)
        self.assertLess(sw.vault_shares, honest.vault_shares)

    def test_frontrun_without_budget_gains_nothing(self):
        sw, _ = frontrun_attack(BuybackParams(daily_budget=0.0))
        self.assertLessEqual(sw.attacker_profit, 0.0)


if __name__ == "__main__":
    unittest.main()
