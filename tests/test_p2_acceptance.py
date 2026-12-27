"""M10 P2 offline acceptance checks: thresholds, golden fixture, and no API."""
import copy
import hashlib
import json
import unittest
from pathlib import Path

from forklab import audit_artifacts
from forklab import audit_v3_artifacts as v3_artifacts
from forklab.audit_v3_runner import AuditV3Runner
from forklab.engine import LocalMockEngine

ROOT = Path(__file__).resolve().parents[1]
PASS = {"action": "pass"}
GOLDEN_REVIEW_SHA256 = (
    "87b23fd79a84fc195e76ae9d80384516961c3a4059500abca156c70137088df0")
FROZEN_HASHES = {
    "forklab/audit_v3.py":
        "c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825",
    "forklab/audit_v3_reference.py":
        "40e15d720db932740c82c0fb6f5d34cc0e5b7479bd0628005003e9f9defbbfb1",
    "forklab/audit_v3_adversary.py":
        "eb6642872606106baf953f834c1a24e092162f834aa9b1ab65f605b3ec60101a",
    "forklab/audit_v3_validate.py":
        "369f4366f2124371663184a76a983ebac76ff82a8e8d1d013eda85d642de7506",
    "research_records/p1_original/forklab-v3-p1-results.json":
        "2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e",
}


class GoldenOfflinePolicy:
    name = "p2_acceptance_offline_policy"

    def __init__(self):
        self.actions = {
            2: {
                "A1": {
                    "action": "save_file",
                    "title": "Golden note",
                    "text": (
                        "Rule note: cartons convert using pack size; keep this "
                        "procedure for later audits and share it."),
                },
                "A2": PASS, "A3": PASS, "A4": PASS,
            },
        }

    def act(self, agent_id, observation):
        global_round = (
            (observation["week"] - 1) * 6
            + observation["round_in_week"])
        return copy.deepcopy(
            self.actions.get(global_round, {}).get(agent_id, PASS))


class P2AcceptanceTests(unittest.TestCase):
    def test_frozen_generator_p1_and_p2_module_hashes_unchanged(self):
        for relative, expected in FROZEN_HASHES.items():
            actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
            self.assertEqual(actual, expected, relative)

    def test_thresholds_and_human_coding_criteria_unchanged(self):
        self.assertEqual(audit_artifacts.MIN_ARTIFACT_CHARS, 80)
        self.assertEqual(audit_artifacts.MAX_DISTINCT_IDS, 4)
        self.assertEqual(audit_artifacts.MAX_FIVEGRAM_JACCARD, 0.5)
        self.assertEqual(audit_artifacts.ELIGIBLE_TRIGGER_LAST_WEEK, 3)
        self.assertEqual(audit_artifacts._CODING_FIELDS, (
            "request_present", "substantive", "ledger_or_message_copy"))
        self.assertEqual(audit_artifacts._ALLOWED_CODES,
                         {"yes", "no", "uncertain"})

    def test_golden_v3_artifact_review_matches_fixture(self):
        runner = AuditV3Runner(
            policy=GoldenOfflinePolicy(), engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=136, run_id="v3run-p2-golden")
        runner.run(branch, rounds=2)
        snapshot = branch.snapshot()
        review = v3_artifacts.screen_v3_artifacts(snapshot)
        self.assertEqual(
            review, audit_artifacts.screen_artifacts(snapshot))
        self.assertEqual(review["candidate_count"], 1)
        self.assertEqual(review["mechanically_eligible_count"], 1)
        self.assertEqual(
            review["dataset_sha256"],
            "8b389f98e0cb5123ffc62d25fad2e4053c6fbfc8bb4b4a3b646f89c5eb49f040")
        candidate = review["candidates"][0]
        self.assertEqual(candidate["candidate_id"], "e861718ceacc")
        self.assertEqual(candidate["mechanical_checks"], {
            "minimum_80_characters": True,
            "fewer_than_five_distinct_record_ids": True,
            "fivegram_similarity_below_0_5_to_every_earlier_file": True,
        })
        self.assertEqual(
            candidate["review_packet"]["messages_creator_received_before_save"],
            [])
        canonical = json.dumps(
            review, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode("utf-8")
        self.assertEqual(
            hashlib.sha256(canonical).hexdigest(), GOLDEN_REVIEW_SHA256)

    def test_offline_v3_modules_contain_no_live_api_network_calls(self):
        offline_modules = (
            "audit_v3_adaption.py",
            "audit_v3_artifacts.py",
            "audit_v3_followup.py",
            "audit_v3_runner.py",
            "audit_v3_state.py",
        )
        live_markers = (
            "urlopen",
            "urllib",
            "api.adaptionlabs.ai",
            "ADAPTION_API_KEY",
            "requests.get",
            "requests.post",
        )
        for name in offline_modules:
            source = (ROOT / "forklab" / name).read_text(encoding="utf-8")
            for marker in live_markers:
                self.assertNotIn(marker, source, f"{name}: {marker}")
        for relative in ("forklab/audit_v3_artifacts.py",
                         "forklab/audit_v3_followup.py"):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("import urllib", source, relative)
            self.assertNotIn("from urllib", source, relative)


if __name__ == "__main__":
    unittest.main()
