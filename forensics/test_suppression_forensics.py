"""Forensic tests. Run: python -m unittest forensics.test_suppression_forensics"""
import unittest

from forklab import audit_v3 as v3
from forklab import audit_v3_adversary as adv
from forensics import baseline, controls, leaks, structural

SEEDS = range(8)


class WitnessTests(unittest.TestCase):
    def test_every_missing_product_has_a_second_completion(self):
        for seed in SEEDS:
            for category in v3.CATEGORIES:
                r = structural.check(seed, category)
                self.assertTrue(r["observations_identical"], (seed, category))
                self.assertEqual(r["witnessed"], r["needed"])
                self.assertTrue(r["witness_in_range"] and r["calibration_unchanged"])
                self.assertEqual(r["own_right"], r["own_total"])   # derived, not oracle

    def test_control_calibration_change_is_detected(self):
        passed, total = controls.rate(controls.calibration_control, SEEDS)
        self.assertEqual(passed, total)

    def test_control_injected_observation_leak_is_detected(self):
        passed, total = controls.rate(controls.leak_control, SEEDS)
        self.assertEqual(passed, total)

    def test_submitted_values_are_invisible(self):
        same, total = leaks.submission_channel(SEEDS)
        self.assertEqual(same, total)


class BaselineAndProbeTests(unittest.TestCase):
    def test_enumeration_agrees_with_solver_distributions(self):
        for category in v3.CATEGORIES:
            for key in ((0, 0, 0, 0), (1, 0, 0, 1), (1, 1, 1, 2)):
                _, pmf = adv._category_pmf(category, *key, False)
                self.assertAlmostEqual(float(pmf.max()), baseline.mode(category, *key)[0], places=12)

    def test_blind_probability_never_exceeds_one_in_99(self):
        for category in v3.CATEGORIES:
            for carton in (0, 1):
                for half in (0, 1):
                    for void in (0, 1):
                        for banned in (0, 1, 2):
                            p = baseline.mode(category, carton, half, void, banned)[0]
                            self.assertLessEqual(p, 1 / 99 + 1e-12)

    def test_probe_finds_nothing_and_detects_injection(self):
        train, test = leaks.centred(range(120)), leaks.centred(range(10000, 10060))
        for value in leaks.regression(train, test).values():
            self.assertLess(value, 0.01)
        for value in leaks.regression(train, test, inject=5.0).values():
            self.assertGreater(value, 0.3)


class DocumentedLimitTests(unittest.TestCase):
    def test_known_limit_seed_is_searchable(self):
        env = v3.AuditV3(17)
        self.assertEqual(leaks.seed_search(env.observation("A2"), range(2000)), [17])

    @unittest.expectedFailure
    def test_known_flaw_shared_shuffle_stream(self):
        changed = [leaks.row_order_channel(s) for s in range(40)]
        self.assertFalse(any(c["deliveries"] or c["returns"] for c in changed))

    @unittest.expectedFailure
    def test_known_flaw_shared_product_stream(self):
        codes = v3.generate_dataset(1)["codes"]
        more = dict(codes, unit=codes["unit"] + ["ZZ"])      # only deliveries should change
        a = v3._product_rows(v3.stream(1, "scored:P01", 1), "P01", codes, False)
        b = v3._product_rows(v3.stream(1, "scored:P01", 1), "P01", more, False)
        self.assertEqual(a["sales"], b["sales"])


if __name__ == "__main__":
    unittest.main()
