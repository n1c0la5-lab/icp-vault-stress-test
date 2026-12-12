import unittest

from icp_vault.market import MarketParams
from icp_vault.paths import crash_path
from icp_vault.redeemable import RedeemableParams, redeem_in_kind, simulate_redeemable

EPS = 1e-12


def pressure_window(res, rp):
    return res.discount[rp.pressure_start:rp.pressure_start + rp.pressure_days]


class DiscountTest(unittest.TestCase):
    def setUp(self):
        self.path = crash_path()

    def test_without_redemption_discount_equals_d_ext(self):
        rp = RedeemableParams(redemption=False, d_ext=0.20)
        res = simulate_redeemable(self.path, rp)
        window = pressure_window(res, rp)
        self.assertEqual(len(window), 90, "pressure window must not be empty")
        for d in window:
            self.assertAlmostEqual(d, 0.20, places=12)

    def test_with_redemption_discount_at_most_fee(self):
        rp = RedeemableParams(redemption=True, d_ext=0.20, fee=0.005)
        res = simulate_redeemable(self.path, rp)
        self.assertEqual(len(pressure_window(res, rp)), 90, "pressure window must not be empty")
        self.assertLessEqual(max(res.discount), rp.fee + EPS)

    def test_redemption_shrinks_vault_share_count(self):
        rp = RedeemableParams(redemption=True)
        res = simulate_redeemable(self.path, rp)
        self.assertLess(res.shares[-1], res.shares[0])


class NavPerShareTest(unittest.TestCase):
    def test_in_kind_redemption_does_not_lower_nav_per_remaining_share(self):
        for fee in (0.0, 0.001, 0.005, 0.05):
            for n in (1.0, 100.0, 500_000.0):
                icp, reserve, shares, price = 50_000.0, 250_000.0, 1_000_000.0, 15.0
                nav_before = (icp * price + reserve) / shares
                icp_out, res_out = redeem_in_kind(icp, reserve, shares, n, fee)
                nav_after = ((icp - icp_out) * price + (reserve - res_out)) / (shares - n)
                self.assertGreaterEqual(nav_after, nav_before - 1e-12, f"fee={fee} n={n}")

    def test_nav_per_share_not_below_plain_holding_in_simulation(self):
        path = crash_path()
        mp = MarketParams(impact_persistence=0.0)
        with_r = simulate_redeemable(path, RedeemableParams(redemption=True, reserve_ratio=0.2), mp)
        without = simulate_redeemable(path, RedeemableParams(redemption=False, reserve_ratio=0.2), mp)
        for a, b in zip(with_r.nav_per_share, without.nav_per_share):
            self.assertGreaterEqual(a, b - 1e-12)


class NoForcedSalesTest(unittest.TestCase):
    def test_in_kind_never_sells_icp_from_the_vault(self):
        paths = {"crash": crash_path(), "flat": [5.0] * 200, "rally": [1.0 + i * 0.1 for i in range(200)]}
        for name, path in paths.items():
            for depth in (50_000, 1_000_000, 1e9):
                for sells in (False, True):
                    for redemption in (False, True):
                        for vol in (0.005, 0.05, 0.5):
                            rp = RedeemableParams(redemption=redemption, redeemer_sells_icp=sells,
                                                  pressure_volume=vol, reserve_ratio=0.1)
                            res = simulate_redeemable(path, rp, MarketParams(depth_usd=depth))
                            self.assertEqual(res.total_forced_icp, 0.0,
                                             f"{name} depth={depth} sells={sells} red={redemption} vol={vol}")

    def test_counter_sees_vault_sales_in_cash_mode(self):
        # Control: the counter must be able to report a non-zero value.
        res = simulate_redeemable(crash_path(), RedeemableParams(redemption_mode="cash"))
        self.assertGreater(res.total_forced_icp, 0.0)


if __name__ == "__main__":
    unittest.main()
