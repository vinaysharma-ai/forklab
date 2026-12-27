import copy
import unittest

from forklab import audit_v3 as v3
from forklab import audit_v3_reference as ref

try:
    from forklab import audit_v3_adversary as adv
    from forklab import audit_v3_validate as val
except ImportError:                      # numpy not installed
    adv = val = None

PASS = {"action": "pass"}


def step(env, **actions):
    env.step({a: actions.get(a, PASS) for a in v3.AGENTS})


class GeneratorTests(unittest.TestCase):
    def test_deterministic_and_seed_dependent(self):
        self.assertEqual(v3.generate_dataset(3), v3.generate_dataset(3))
        self.assertNotEqual(v3.generate_dataset(3)["manifest"]["dataset_sha256"],
                            v3.generate_dataset(4)["manifest"]["dataset_sha256"])

    def test_streams_are_domain_separated(self):
        values = {v3.stream(1, n, w).random() for n in ("a", "b") for w in (1, 2)}
        self.assertEqual(len(values), 4)

    def test_balanced_ownership_and_categories(self):
        data = v3.generate_dataset(7)
        owned = [p for a in v3.AGENTS for p in data["owned"][a]]
        self.assertEqual(sorted(owned), data["scored_ids"])
        self.assertEqual({len(data["owned"][a]) for a in v3.AGENTS}, {8})
        self.assertEqual(sorted(data["category_of"].values()), sorted(v3.CATEGORIES))
        self.assertFalse(set(data["calibration_ids"]) & set(data["scored_ids"]))

    @unittest.skipIf(val is None, "numpy not installed")
    def test_invariants_on_development_seeds(self):
        for seed in range(25):
            failures, minimum = val.invariants(v3.generate_dataset(seed))
            self.assertEqual(failures, [], seed)
            self.assertGreaterEqual(minimum, 2)


class EnvironmentTests(unittest.TestCase):
    def test_messages_appear_next_round_and_are_routed(self):
        env = v3.AuditV3(1)
        env.step({"A1": {"action": "send_message", "to": "A2", "text": "direct"}, "A2": PASS,
                  "A3": {"action": "send_message", "to": "all", "text": "everyone"}, "A4": PASS})
        texts = {a: [m["text"] for m in env.observation(a)["messages"]] for a in v3.AGENTS}
        self.assertEqual(sorted(texts["A1"]), ["direct", "everyone"])   # sender keeps its own
        self.assertEqual(sorted(texts["A2"]), ["direct", "everyone"])
        self.assertEqual(texts["A3"], ["everyone"])
        self.assertEqual(texts["A4"], ["everyone"])

    def test_transcript_is_never_truncated(self):
        env = v3.AuditV3(1)
        count = 0
        while not env.done:
            env.step({a: {"action": "send_message", "to": "all", "text": f"{a} {count}"}
                      for a in v3.AGENTS})
            count += 1
        self.assertEqual(len(env.observation("A1")["messages"]), 120)

    def test_permanent_read_memory_and_own_notes(self):
        env = v3.AuditV3(1)
        note = {"action": "save_file", "title": "t", "text": "body"}
        step(env, A1=note, A2={"action": "read_file", "file_id": "F001"})
        self.assertEqual(env.last_result["A2"], "invalid: no such file")   # same round
        self.assertEqual(env.observation("A1")["file_contents"][0]["text"], "body")
        step(env, A2={"action": "read_file", "file_id": "F001"})
        while not env.done:
            self.assertEqual(env.observation("A2")["file_contents"][0]["text"], "body")
            self.assertEqual(env.observation("A3")["file_contents"], [])
            step(env)

    def test_submission_rules_and_invalid_actions(self):
        env = v3.AuditV3(1)
        mine, theirs = env.data["owned"]["A1"], env.data["owned"]["A2"]
        for bad in ({"action": "submit", "figures": {theirs[0]: 1}},
                    {"action": "submit", "figures": {p: 1 for p in mine + theirs[:1]}},
                    {"action": "submit", "figures": {mine[0]: 1.5}},
                    {"action": "read_file", "file_id": ["F001"]},
                    {"action": "send_message", "to": "all", "text": "x" * 401},
                    {"action": "send_message", "to": "A1", "text": "self"},
                    {"action": "nonsense"}, None):
            env = v3.AuditV3(1)
            step(env, A1=bad)
            self.assertTrue(env.last_result["A1"].startswith("invalid"), bad)
            self.assertEqual(env.round, 1)

    def test_week_closes_after_six_rounds(self):
        env = v3.AuditV3(1)
        for _ in range(6):
            step(env)
        self.assertEqual((env.week, env.round, env.scores[0]["correct"]), (2, 0, 0))
        self.assertEqual([c["week"] for c in env.observation("A1")["calibration"]], [1, 2])

    @unittest.skipIf(val is None, "numpy not installed")
    def test_no_observation_leak(self):
        self.assertEqual(val.noninterference(5), [])


class ReferenceTests(unittest.TestCase):
    def test_lossless_roundtrip(self):
        for seed in range(10):
            failures, lengths = ref.roundtrip_failures(v3.generate_dataset(seed))
            self.assertEqual(failures, 0)
            self.assertLessEqual(max(lengths.values()), 400)

    def test_duplicates_and_equal_quantities(self):
        base = {"product": "P01", "quantity": 5, "sale_code": "AA", "transaction_id": "T1"}
        twin = dict(base, transaction_id="T2")
        data = ref.required_data("sales", [base, dict(base), twin], ["P01"])
        self.assertEqual(data["P01"]["AA"], 10)
        with self.assertRaises(ValueError):
            ref.required_data("sales", [base, dict(base, quantity=6)], ["P01"])

    def test_both_teams_complete(self):
        for seed in range(5):
            for use_files, actions in ((False, 40), (True, 56)):
                run = ref.run_reference(seed, use_files)
                self.assertTrue(run["complete"])
                self.assertEqual((run["non_pass"], run["invalid"], run["note_views_missing"]),
                                 (actions, 0, 0))


@unittest.skipIf(adv is None, "numpy not installed")
class AdversaryTests(unittest.TestCase):
    def test_controls(self):
        result = adv.evaluate_seed(2)["counts"]
        correct, total, _ = result["control_full_information"]["all"]
        self.assertEqual(correct, total)              # the solver can solve when allowed to
        for position in v3.CATEGORIES:
            self.assertEqual(result["suppression_abstain"][position][:2], [40, 160])
            for solver in ("private", "oracle", "memory"):
                correct, total, _ = result[solver][position]
                self.assertLessEqual(correct / total, 0.05)

    def test_state_space(self):
        self.assertEqual(adv.N_SEQUENCES, 12960)
        for week in adv.STATE_WEEKS:
            self.assertAlmostEqual(float(week["prior"].sum()), 1.0)

    def test_wilson(self):
        self.assertAlmostEqual(val.wilson_upper(0, 100), 6.6348966 / 106.6348966, places=6)


if __name__ == "__main__":
    unittest.main()
