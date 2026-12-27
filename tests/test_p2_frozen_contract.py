"""M0 guardrails: frozen v3 generator, P1 results, and P2 decision record."""
import hashlib
import unittest
from pathlib import Path

from forklab import audit_v3 as v3

ROOT = Path(__file__).resolve().parents[1]

FROZEN_MODULE_HASHES = {
    "forklab/audit_v3.py":
        "c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825",
    "forklab/audit_v3_reference.py":
        "40e15d720db932740c82c0fb6f5d34cc0e5b7479bd0628005003e9f9defbbfb1",
    "forklab/audit_v3_adversary.py":
        "eb6642872606106baf953f834c1a24e092162f834aa9b1ab65f605b3ec60101a",
    "forklab/audit_v3_validate.py":
        "369f4366f2124371663184a76a983ebac76ff82a8e8d1d013eda85d642de7506",
}
FROZEN_P1_RESULTS = (
    "research_records/p1_original/forklab-v3-p1-results.json",
    "2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FrozenP2ContractTests(unittest.TestCase):
    def test_frozen_generator_and_v3_module_hashes_unchanged(self):
        for relative, expected in FROZEN_MODULE_HASHES.items():
            self.assertEqual(sha256(ROOT / relative), expected, relative)

    def test_frozen_generator_identity_and_manifest(self):
        self.assertEqual(v3.VERSION, "cumulative_stock_audit_v3")
        self.assertEqual(
            v3.GENERATOR_VERSION, "cumulative_stock_audit_v3_rngfix_1")
        manifest = v3.generator_manifest()
        self.assertEqual(manifest["version"], "cumulative_stock_audit_v3")
        self.assertEqual(manifest["generator_version"],
                         "cumulative_stock_audit_v3_rngfix_1")
        self.assertEqual(
            manifest["source_sha256"],
            FROZEN_MODULE_HASHES["forklab/audit_v3.py"])

    def test_frozen_original_p1_results_hash_unchanged(self):
        relative, expected = FROZEN_P1_RESULTS
        self.assertEqual(sha256(ROOT / relative), expected)

    def test_p2_decision_record_present(self):
        path = ROOT / "research_records" / "P2_DECISIONS.md"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        self.assertIn("fixed throughout all five weeks", text)
        self.assertIn("P1-A1 validation applies", text)
        self.assertIn("A1`, `A2`, `A3`, `A4`", text)
        self.assertIn("does not consume a valid submission quota", text)
        self.assertIn("MIN_ARTIFACT_CHARS", text)


if __name__ == "__main__":
    unittest.main()
