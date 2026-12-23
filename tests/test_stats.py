"""Tests for the statistical core, checked against known values."""

import math
import unittest

from abtest import stats


class TestNormalDistribution(unittest.TestCase):
    def test_cdf_known_values(self):
        self.assertAlmostEqual(stats.norm_cdf(0.0), 0.5, places=10)
        self.assertAlmostEqual(stats.norm_cdf(1.959964), 0.975, places=5)
        self.assertAlmostEqual(stats.norm_cdf(-1.644854), 0.05, places=5)

    def test_ppf_known_values(self):
        self.assertAlmostEqual(stats.norm_ppf(0.975), 1.959964, places=5)
        self.assertAlmostEqual(stats.norm_ppf(0.80), 0.841621, places=5)
        self.assertAlmostEqual(stats.norm_ppf(0.5), 0.0, places=8)
        self.assertAlmostEqual(stats.norm_ppf(0.001), -3.090232, places=5)

    def test_ppf_cdf_round_trip(self):
        for p in (0.01, 0.1, 0.3, 0.7, 0.9, 0.99):
            self.assertAlmostEqual(stats.norm_cdf(stats.norm_ppf(p)), p, places=9)

    def test_ppf_rejects_out_of_range(self):
        with self.assertRaises(ValueError):
            stats.norm_ppf(0.0)
        with self.assertRaises(ValueError):
            stats.norm_ppf(1.0)


class TestZTest(unittest.TestCase):
    def test_known_example(self):
        # Control 100/1000 (10%) vs variant 130/1000 (13%).
        # Pooled p = 0.115, SE = 0.014267, z = 2.1027, p = 0.0355.
        r = stats.two_proportion_ztest(100, 1000, 130, 1000)
        self.assertAlmostEqual(r.z, 2.1027, places=3)
        self.assertAlmostEqual(r.p_value, 0.0355, places=3)
        self.assertAlmostEqual(r.absolute_lift, 0.03, places=10)
        self.assertAlmostEqual(r.relative_lift, 0.30, places=10)

    def test_identical_rates_give_p_one(self):
        r = stats.two_proportion_ztest(50, 1000, 50, 1000)
        self.assertAlmostEqual(r.z, 0.0, places=10)
        self.assertAlmostEqual(r.p_value, 1.0, places=10)

    def test_losing_variant_negative_z(self):
        r = stats.two_proportion_ztest(130, 1000, 100, 1000)
        self.assertLess(r.z, 0)
        self.assertAlmostEqual(r.p_value, 0.0355, places=3)

    def test_zero_visitors_is_neutral(self):
        r = stats.two_proportion_ztest(0, 0, 0, 0)
        self.assertEqual(r.p_value, 1.0)

    def test_difference_ci_contains_true_diff(self):
        low, high = stats.difference_ci(100, 1000, 130, 1000, 0.95)
        # Unpooled SE = sqrt(.09/1000 + .1131/1000) = 0.01425
        # CI = 0.03 +/- 1.96*0.01425 = (0.00207, 0.05793)
        self.assertAlmostEqual(low, 0.00207, places=4)
        self.assertAlmostEqual(high, 0.05793, places=4)


class TestSampleSize(unittest.TestCase):
    def test_known_value(self):
        # Baseline 10%, +20% relative MDE (10% -> 12%), 95% conf, 80% power.
        # Standard formula gives ~3,841 per variant.
        n = stats.sample_size_per_variant(0.10, 0.20)
        self.assertTrue(3800 <= n <= 3900, n)

    def test_smaller_mde_needs_more_sample(self):
        big = stats.sample_size_per_variant(0.05, 0.20)
        small = stats.sample_size_per_variant(0.05, 0.10)
        self.assertGreater(small, big * 3)  # roughly inverse-square

    def test_higher_power_needs_more_sample(self):
        self.assertGreater(stats.sample_size_per_variant(0.05, 0.10, power=0.90),
                           stats.sample_size_per_variant(0.05, 0.10, power=0.80))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            stats.sample_size_per_variant(0.0, 0.10)
        with self.assertRaises(ValueError):
            stats.sample_size_per_variant(0.05, 0.0)
        with self.assertRaises(ValueError):
            stats.sample_size_per_variant(0.95, 0.20)  # p2 would exceed 1

    def test_achieved_power_at_planned_n(self):
        n = stats.sample_size_per_variant(0.10, 0.20, power=0.80)
        self.assertAlmostEqual(stats.achieved_power(0.10, 0.20, n), 0.80,
                               delta=0.01)

    def test_achieved_power_grows_with_n(self):
        self.assertLess(stats.achieved_power(0.05, 0.10, 1000),
                        stats.achieved_power(0.05, 0.10, 20000))


class TestBayesian(unittest.TestCase):
    def test_identical_data_is_fifty_fifty(self):
        p = stats.bayesian_probability_better(100, 1000, 100, 1000)
        self.assertAlmostEqual(p, 0.5, delta=0.01)

    def test_clear_winner(self):
        p = stats.bayesian_probability_better(100, 2000, 200, 2000)
        self.assertGreater(p, 0.999)

    def test_clear_loser(self):
        p = stats.bayesian_probability_better(200, 2000, 100, 2000)
        self.assertLess(p, 0.001)

    def test_moderate_evidence(self):
        # 10% vs 13% on n=1000: z-test p=0.036, so P(better) ~ 0.982.
        p = stats.bayesian_probability_better(100, 1000, 130, 1000)
        self.assertTrue(0.97 < p < 0.99, p)

    def test_deterministic(self):
        a = stats.bayesian_probability_better(646, 13948, 782, 13624)
        b = stats.bayesian_probability_better(646, 13948, 782, 13624)
        self.assertEqual(a, b)
        self.assertGreater(a, 0.9999)

    def test_beta_cdf_known_values(self):
        # Beta(1,1) is uniform; Beta(2,2) is symmetric around 0.5.
        self.assertAlmostEqual(stats.beta_cdf(0.3, 1, 1), 0.3, places=9)
        self.assertAlmostEqual(stats.beta_cdf(0.5, 2, 2), 0.5, places=9)
        self.assertEqual(stats.beta_cdf(0.0, 2, 2), 0.0)
        self.assertEqual(stats.beta_cdf(1.0, 2, 2), 1.0)


class TestSrm(unittest.TestCase):
    def test_perfect_split(self):
        r = stats.srm_chi_square([500, 500], [50, 50])
        self.assertAlmostEqual(r.chi_square, 0.0, places=10)
        self.assertAlmostEqual(r.p_value, 1.0, places=10)
        self.assertFalse(r.mismatch)

    def test_broken_split(self):
        # 600/400 on a 50/50 split: chi2 = 40, p ~ 2.5e-10.
        r = stats.srm_chi_square([600, 400], [50, 50])
        self.assertAlmostEqual(r.chi_square, 40.0, places=8)
        self.assertLess(r.p_value, 1e-9)
        self.assertTrue(r.mismatch)

    def test_uneven_intended_split(self):
        r = stats.srm_chi_square([900, 100], [90, 10])
        self.assertAlmostEqual(r.chi_square, 0.0, places=8)
        self.assertFalse(r.mismatch)

    def test_three_variants(self):
        r = stats.srm_chi_square([340, 330, 330], [34, 33, 33])
        self.assertEqual(r.df, 2)
        self.assertFalse(r.mismatch)

    def test_chi_square_sf_known_values(self):
        # 95th percentiles: df=1 -> 3.841, df=2 -> 5.991, df=3 -> 7.815.
        self.assertAlmostEqual(stats.chi_square_sf(3.841, 1), 0.05, places=3)
        self.assertAlmostEqual(stats.chi_square_sf(5.991, 2), 0.05, places=3)
        self.assertAlmostEqual(stats.chi_square_sf(7.815, 3), 0.05, places=3)
        self.assertEqual(stats.chi_square_sf(0, 2), 1.0)


if __name__ == "__main__":
    unittest.main()
