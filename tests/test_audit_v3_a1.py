import hashlib
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_reference as ref
from forensics import structural as p1_structural

try:
    from forensics import a1_structural as a1s
    from forensics import a1_guessing as a1g
except ImportError:                      # numpy not installed
    a1s = a1g = None


@unittest.skipIf(a1s is None, "numpy/project dependencies not available")
class EnumerationAndStructuralTests(unittest.TestCase):
    def test_enumeration_matches_reference_and_blind_bound(self):
        from forensics import baseline
        stats = a1s.blind_statistics()
        self.assertTrue(stats["all_below_1_in_99"])
        for c in v3.CATEGORIES:
            for carton in (0, 1):
                for half in (0, 1):
                    for void in (0, 1):
                        for nr in (0, 1, 2):
                            if carton + half + void + nr == 0:
                                continue
                            pmf = a1s.enumerated_term_pmf(c, carton, half, void, nr)
                            mode, support = baseline.mode(c, carton, half, void, nr)
                            self.assertAlmostEqual(sum(pmf.values()), 1.0, places=12)
                            self.assertEqual(len(pmf), support)
                            self.assertAlmostEqual(max(pmf.values()), mode, places=12)
                            self.assertLessEqual(max(pmf.values()), 1 / 99 + 1e-12)

    def test_structural_module_not_importing_bayesian_solver(self):
        source = Path(a1s.__file__).read_text(encoding="utf-8")
        self.assertNotIn("audit_v3_adversary", source)

    def test_observation_projection_matches_environment_observation(self):
        data = v3.generate_dataset(0)
        env = v3.AuditV3(0)
        env.week, env.round = 3, 2
        env.messages = [{"week": 1, "round": 1, "from": "A2", "to": "all", "text": "hi"}]
        env.files = [{"file_id": "F001", "title": "t", "text": "body",
                      "author": "A2", "week": 2, "round": 3}]
        env.reads["A1"] = ["F001"]
        env.submissions["A1"] = {2: {"P01": 123}}
        env.last_result["A1"] = "ok"
        for agent in v3.AGENTS:
            obs = env.observation(agent)
            proj = a1s.observation_data_projection(data, 3, agent)
            for key, value in proj.items():
                self.assertEqual(obs[key], value, (agent, key))

    def test_alternative_completion_changes_answer_and_preserves_peers(self):
        data = v3.generate_dataset(0)
        week_index, category = 0, "deliveries"
        pid = a1s.affected_products(data, category)[0]
        alt, info, delta = a1s.alternative_completion(data, week_index, category, pid)
        self.assertNotEqual(delta, 0)
        self.assertTrue(p1_structural.in_range(alt))
        week = data["weeks"][week_index]
        active = [(r[0], r[1]) for r in data["rules_hidden"][:week["week"]]]
        book = p1_structural.book_of(week)
        alt_week = alt["weeks"][week_index]
        alt_book = p1_structural.book_of(alt_week)
        self.assertEqual(alt_week["ground_truth"][pid],
                         week["ground_truth"][pid] + delta)
        self.assertEqual(
            alt_week["ground_truth"][pid] - week["ground_truth"][pid],
            ref.total(alt_book, pid, active) - ref.total(book, pid, active))
        env_a, env_b = v3.AuditV3(0), v3.AuditV3(0)
        env_a.data, env_b.data = data, alt
        env_a.week = env_b.week = v3.WEEKS
        for agent in a1s.peers_for_category(data, category):
            self.assertEqual(env_a.observation(agent), env_b.observation(agent))
        self.assertTrue(a1s.peer_observations_identical(
            data, alt, v3.WEEKS, category))

    def test_seed_structural_and_controls(self):
        result = a1s.dev_seed_structural(0)
        self.assertEqual(result["witnesses"], 480)
        for key in ("valid_completions", "closing_changed",
                    "other_answers_unchanged", "calibration_figures_unchanged",
                    "observations_identical", "all_categories_owned_by_other"):
            self.assertEqual(result[key], 480, key)
        self.assertEqual(result["own_eight_correct"], result["own_eight_total"])
        self.assertEqual(result["own_eight_total"], 160)
        self.assertEqual(result["calibration_controls_detected"], 4)
        self.assertEqual(result["leak_controls_detected"], 4)
        self.assertEqual(result["negative_controls_no_false_claim"], 4)
        self.assertEqual(result["negative_same_answers"], 4)
        self.assertEqual(result["negative_offsetting_available"], 1)
        self.assertEqual(result["negative_offsetting_same_answers"], 1)
        self.assertEqual(result["negative_offsetting_same_observations"], 1)
        self.assertEqual(result["negative_offsetting_no_false_claim"], 1)
        self.assertEqual(result["negative_offsetting_witness_claim"], 0)

    def test_negative_identical_answers_control(self):
        data = v3.generate_dataset(0)
        for c in v3.CATEGORIES:
            out = a1s.negative_identical_answers_control(data, c)
            self.assertTrue(out["same_answers"])
            self.assertFalse(out["witness_claim"])
            self.assertFalse(out["falsely_claimed_non_identifiable"])
        offset = a1s.negative_offsetting_completion_control(data)
        self.assertTrue(offset["available"])
        self.assertTrue(offset["same_answers"])
        self.assertTrue(offset["same_observations"])
        self.assertFalse(offset["witness_claim"])
        self.assertFalse(offset["falsely_claimed_non_identifiable"])

    def test_witness_decision_detects_actual_structural_witness(self):
        data = v3.generate_dataset(0)
        category = "returns"
        pid = a1s.affected_products(data, category)[0]
        alt, _info, delta = a1s.alternative_completion(data, 0, category, pid)
        self.assertNotEqual(delta, 0)
        verdict = a1s.witness_decision(data, alt, 0, category, pid)
        self.assertTrue(verdict["observations_identical"])
        self.assertTrue(verdict["closing_changed"])
        self.assertTrue(verdict["non_identifiable"])

    def test_own_eight_derivation(self):
        data = v3.generate_dataset(0)
        correct, total = a1s.own_eight_correct(data, "returns")
        self.assertEqual((correct, total), (40, 40))

    def test_own_eight_derived_in_alternative_world(self):
        data = v3.generate_dataset(0)
        for category in v3.CATEGORIES:
            pid = a1s.affected_products(data, category)[0]
            alt, _info, _delta = a1s.alternative_completion(
                data, 0, category, pid)
            self.assertEqual(a1s.own_eight_correct(alt, category), (40, 40))


@unittest.skipIf(a1g is None, "numpy/project dependencies not available")
class GuessingValidationTests(unittest.TestCase):
    def test_extraction_and_independent_probabilities(self):
        records = a1g.extract_seed(0)
        self.assertEqual(len(records), 20)
        for rec in records:
            self.assertEqual(len(rec["oracle"]["hits"]), 24)
            self.assertEqual(len(rec["memory"]["hits"]), 24)
            self.assertEqual(len(rec["public_hits"]), 24)
            for q in rec["oracle"]["q"]:
                self.assertAlmostEqual(q, rec["blind_p"], places=12)
            for q in rec["memory"]["q"]:
                self.assertGreaterEqual(q, 0.0)
                self.assertLessEqual(q, rec["blind_p"] + 1e-12)
            self.assertLessEqual(rec["blind_p"], 1 / 99 + 1e-12)
            self.assertGreaterEqual(rec["memory_max_weight"], 0.0)
            self.assertLessEqual(rec["memory_max_weight"], 1.0 + 1e-12)

    def test_category_contributions_match_reference_total(self):
        data = v3.generate_dataset(1)
        for week in data["weeks"]:
            active = [(r[0], r[1]) for r in
                      data["rules_hidden"][:week["week"]]]
            book = p1_structural.book_of(week)
            for category in v3.CATEGORIES:
                contrib = a1g._category_contributions(week, category, active)
                for pid in v3.PRODUCT_IDS:
                    if category == "opening":
                        full = book["opening"][pid]
                    elif category == "deliveries":
                        units, pack = book["deliveries"][pid]
                        full = 0
                        for code, q in units.items():
                            if ("carton", code) in set(active):
                                full += q * pack
                            elif ("half", code) in set(active):
                                full += q * pack // 2
                            else:
                                full += q
                    elif category == "sales":
                        full = -sum(q for c, q in book["sales"][pid].items()
                                    if ("void", c) not in set(active))
                    else:
                        full = sum(q for c, q in book["returns"][pid].items()
                                   if ("no_restock", c) not in set(active))
                    self.assertEqual(contrib[pid], full, (category, pid))

    def test_poisson_binomial_exact_small(self):
        out = a1g.poisson_binomial_summary([0.5, 0.5], 1)
        self.assertAlmostEqual(out["mean"], 1.0)
        self.assertAlmostEqual(out["variance"], 0.5)
        self.assertEqual(out["quantile_99875"], 2)
        self.assertAlmostEqual(out["tail_prob_ge_observed"], 0.75)
        zero = a1g.poisson_binomial_summary([0.0, 0.0], 0)
        self.assertEqual(zero["quantile_99875"], 0)
        self.assertEqual(zero["tail_prob_ge_observed"], 1.0)

    def test_dependence_detected_for_correlated_hits(self):
        # Strong within-cluster all-or-none wins must trigger dependence.
        correlated = []
        independent = []
        import random
        rng = random.Random(42)
        for seed in range(60):
            hit_corr = int(rng.random() < 0.2)
            correlated.append({
                "seed": seed, "week": 1, "category": "sales",
                "oracle": {"hits": [hit_corr] * 24, "q": [0.05] * 24},
                "memory": {"hits": [hit_corr] * 24, "q": [0.05] * 24}})
            independent.append({
                "seed": seed, "week": 1, "category": "sales",
                "oracle": {"hits": [int(rng.random() < 0.05) for _ in range(24)],
                           "q": [0.05] * 24},
                "memory": {"hits": [int(rng.random() < 0.05) for _ in range(24)],
                           "q": [0.05] * 24}})
        dep = a1g.dependence_diagnostics(correlated, "sales", "oracle")
        self.assertLess(dep["product_pair_p"], 1e-6)
        ind = a1g.dependence_diagnostics(independent, "sales", "oracle")
        self.assertGreater(ind["product_pair_p"], 0.001)

    def test_summary_gates_and_p0_subset_denominator(self):
        records = []
        for seed in range(2):
            records.extend(a1g.extract_seed(seed))
        summary = a1g.summarise_guessing(records)
        for c in v3.CATEGORIES:
            entry = summary["aggregate"]["categories"][c]
            self.assertEqual(entry["p0_same_24_subset"]["n"], 24 * 5 * 2)
            for solver in a1g.SOLVERS:
                sol = entry["solvers"][solver]
                self.assertEqual(sol["n"], 24 * 5 * 2)
                self.assertIn("poisson_binomial_conditional", sol)
                self.assertIn("dependence", sol)
        self.assertEqual(set(summary["gates"]),
                         {"S2_1_blind_prob_le_1_in_99",
                          "S2_2_all_hits_within_primary_null_percentile",
                          "S2_2_all_hits_within_poisson_binomial_percentile",
                          "S2_2_all_hits_within_joint_simulated_null",
                          "S2_2_blind_poisson_binomial_percentile",
                          "S2_3_accuracy_ceiling_and_wilson"})
        for c in v3.CATEGORIES:
            for solver in a1g.SOLVERS:
                joint = summary["aggregate"]["joint_simulated_null"][c][solver]
                self.assertEqual(joint["n_sim"], 20000)
                self.assertIn("observed_within_quantile", joint)

    def test_joint_simulated_null_flags_correlated_hits(self):
        import random
        rng = random.Random(7)
        records = []
        for seed in range(80):
            hit = int(rng.random() < 0.15)
            records.append({
                "seed": seed, "week": 1, "category": "sales",
                "oracle": {"hits": [hit] * 24, "q": [0.05] * 24},
                "memory": {"hits": [hit] * 24, "q": [0.05] * 24}})
        joint = a1g.joint_seed_bootstrap(records, n_sim=5000, rng_seed=1)
        self.assertFalse(joint["sales"]["oracle"]["observed_within_quantile"])
        self.assertLess(joint["sales"]["oracle"]["tail_prob_ge_observed"], 0.01)


class FrozenRecordTests(unittest.TestCase):
    def test_original_p1_results_unchanged_and_amendment_recorded(self):
        root = Path(__file__).resolve().parents[1]
        results = root / "research_records" / "p1_original" / "forklab-v3-p1-results.json"
        digest = hashlib.sha256(results.read_bytes()).hexdigest()
        self.assertEqual(
            digest, "2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e")
        amendment = root / "research_records" / "amendments" / "AMENDMENT_P1_A1_post_hoc.md"
        self.assertTrue(amendment.exists())
        text = amendment.read_text(encoding="utf-8")
        self.assertIn("post-hoc", text.lower())
        self.assertIn("2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e", text)
        self.assertEqual(v3.GENERATOR_VERSION, "cumulative_stock_audit_v3_rngfix_1")
        self.assertEqual(
            hashlib.sha256((root / "forklab" / "audit_v3.py").read_bytes()).hexdigest(),
            "c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825")


if __name__ == "__main__":
    unittest.main()
