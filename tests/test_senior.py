import unittest

from icp_vault.market import MarketParams
from icp_vault.paths import crash_path
from icp_vault.senior import (SeniorParams, issue_shares, mnav_fading, mnav_first_year, mnav_never,
                              simulate_senior)

PATHS = {
    "crash": crash_path(),
    "flat": [5.0] * 1200,
    "fall": [10.0 * 0.995 ** i for i in range(1200)],
    "rally": [1.0 + 0.01 * i for i in range(1200)],
}


class NoPremiumNoIssuanceTest(unittest.TestCase):
    def test_without_premium_no_share_is_ever_issued(self):
        for name, path in PATHS.items():
            for mode in ("suspend", "sell"):
                res = simulate_senior(path, SeniorParams(mnav_path=mnav_never, empty_mode=mode,
                                                         issue_rate=0.01))
                self.assertEqual(res.total_issued, 0.0, f"{name} {mode}")
                self.assertEqual(res.shares[-1], res.start_shares)

    def test_counter_sees_issuance_with_premium(self):
        # Control: the issuance counter must be able to report a non-zero value.
        res = simulate_senior(PATHS["flat"], SeniorParams(mnav_path=mnav_first_year))
        self.assertGreater(res.total_issued, 0.0)


class ReserveRunwayTest(unittest.TestCase):
    def test_runway_is_reserve_over_daily_payout_when_icp_does_not_matter(self):
        # No premium, no issuance: the reserve only pays out. The ICP price path cannot matter.
        for name, path in PATHS.items():
            for days in (100, 365, 730):
                for face, rate in ((250_000, 0.08), (500_000, 0.10), (1_000_000, 0.12)):
                    sp = SeniorParams(senior_face=face, payout_rate=rate, reserve_days=days,
                                      mnav_path=mnav_never)
                    res = simulate_senior(path, sp)
                    reserve0 = face * rate / 365 * days
                    if len(path) > days:
                        self.assertEqual(res.reserve_runway, round(reserve0 / res.daily_payout),
                                         f"{name} days={days} N={face} y={rate}")
                    else:
                        self.assertIsNone(res.reserve_runway, name)


class SuspendNeverSellsTest(unittest.TestCase):
    def test_suspend_mode_never_sells_icp(self):
        ran_short = 0
        for name, path in PATHS.items():
            for mnav in (mnav_never, mnav_first_year, mnav_fading):
                # A thin pool with persistent impact lets issuance-funded purchases run away
                # (see README); persistence 0 keeps the thin case finite.
                for depth, pers in ((50_000, 0.0), (1_000_000, 0.5), (1e9, 1.0)):
                    res = simulate_senior(path, SeniorParams(empty_mode="suspend", reserve_days=100,
                                                             mnav_path=mnav),
                                          MarketParams(depth_usd=depth, impact_persistence=pers))
                    self.assertEqual(res.total_forced_icp, 0.0, f"{name} {depth}")
                    ran_short += res.total_missed_usd > 0
        # Precondition: the reserve must actually run short in some runs, else nothing was tested.
        self.assertGreater(ran_short, 10)

    def test_sell_mode_sells_icp_once_reserve_is_empty(self):
        # Control: the forced-sale counter must be able to see sales.
        res = simulate_senior(PATHS["flat"], SeniorParams(empty_mode="sell", reserve_days=100))
        self.assertGreater(res.total_forced_icp, 0.0)
        self.assertEqual(res.forced_icp[:100], [0.0] * 100)


class IssuanceNavTest(unittest.TestCase):
    def test_issue_above_nav_raises_nav_per_old_share(self):
        for mnav in (1.01, 1.5, 2.0):
            for n in (1.0, 1_000.0, 500_000.0):
                eq, sh, _ = issue_shares(800_000.0, 1_000_000.0, n, mnav)
                self.assertGreater(eq / sh, 0.8, f"mnav={mnav} n={n}")

    def test_issue_at_nav_keeps_nav_per_share(self):
        for n in (1.0, 1_000.0, 500_000.0):
            eq, sh, _ = issue_shares(800_000.0, 1_000_000.0, n, 1.0)
            self.assertAlmostEqual(eq / sh, 0.8, places=12)

    def test_premium_issuance_raises_nav_per_share_in_simulation(self):
        # Deep pool without fee: ICP purchases cost nothing extra, so only the issue price matters.
        mp = MarketParams(depth_usd=1e15, pool_fee=0.0, impact_persistence=0.0)
        path = PATHS["flat"]
        with_issue = simulate_senior(path, SeniorParams(mnav_path=mnav_first_year), mp)
        control = simulate_senior(path, SeniorParams(mnav_path=mnav_never), mp)
        self.assertGreater(with_issue.total_issued, 0.0)
        self.assertGreater(with_issue.nav_per_share[-1], control.nav_per_share[-1] + 1e-6)


if __name__ == "__main__":
    unittest.main()
