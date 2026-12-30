import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_at2 as at2
from forklab import audit_v3_reference as ref


def make_team(complete=True, non_pass=40):
    return {
        "complete": complete,
        "non_pass": non_pass,
        "invalid": 0,
        "over_limit_messages": 0,
        "note_visibility_failures": 0,
        "note_rule_failures": 0,
        "failures": [] if complete else ["synthetic reference failure"],
        "weekly": [],
    }


def make_record(
    seed,
    *,
    invariant_failures=(),
    transaction_failures=(),
    lossless_failures=(),
    rule_failures=(),
    leaks=(),
    incomplete_teams=(),
):
    message_only = make_team(
        "message_only" not in incomplete_teams, 40)
    message_plus_file = make_team(
        "message_plus_file" not in incomplete_teams, 56)
    record = {
        "seed": seed,
        "generator_invariants": {
            "pass": not invariant_failures,
            "failures": list(invariant_failures),
            "min_single_agent_consistent": 2,
        },
        "transaction_semantics": {
            "pass": not transaction_failures,
            "failures": list(transaction_failures),
            "weeks": [],
        },
        "lossless_decoding": {
            "pass": not lossless_failures,
            "failures": list(lossless_failures),
            "message_length_failures": [],
            "max_message_chars": {},
            "weeks": [],
        },
        "rule_inference": {
            "pass": not rule_failures,
            "failures": list(rule_failures),
            "weeks": [],
        },
        "observation_leakage": {
            "pass": not leaks,
            "leaks": list(leaks),
        },
        "reference_teams": {
            "message_only": message_only,
            "message_plus_file": message_plus_file,
        },
        "weeks": [],
        "failures": [],
        "pass": not (
            invariant_failures or transaction_failures or lossless_failures
            or rule_failures or leaks or incomplete_teams
        ),
    }
    return record


def valid_records(count=at2.EXPECTED_SEED_COUNT):
    return [
        make_record(at2.EXPECTED_SEED_START + offset)
        for offset in range(count)
    ]


class AT2AcceptanceTests(unittest.TestCase):
    def test_exact_500_of_500_acceptance(self):
        result = at2.evaluate_acceptance(valid_records())
        self.assertTrue(result["at2_pass"])
        self.assertEqual(
            result["reference_policy_metrics"]["message_only"]["complete_runs"],
            500,
        )
        self.assertEqual(
            result["reference_policy_metrics"]["message_plus_file"]["complete_runs"],
            500,
        )
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "PASS")

    def test_499_of_500_fails(self):
        records = valid_records()
        records[-1] = make_record(
            at2.EXPECTED_SEED_END, incomplete_teams=("message_only",))
        result = at2.evaluate_acceptance(records)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(
            result["reference_policy_metrics"]["message_only"]["complete_runs"],
            499,
        )
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_any_deterministic_invariant_failure_rejects_run(self):
        records = valid_records()
        records[0] = make_record(
            at2.EXPECTED_SEED_START, invariant_failures=("broken invariant",))
        result = at2.evaluate_acceptance(records)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(result["gates"]["generator_invariants"], "FAIL")
        self.assertIn("30000",
                      result["deterministic_invariants"]["generator_invariant_failures"])

    def test_lossless_decoding_failure_rejects_run(self):
        records = valid_records()
        records[10] = make_record(
            at2.EXPECTED_SEED_START + 10,
            lossless_failures=("decoded values differ",),
        )
        result = at2.evaluate_acceptance(records)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(result["gates"]["lossless_decoding"], "FAIL")

    def test_conflicting_duplicate_ids_fixture_rejects_run(self):
        fixtures = at2.run_fixture_checks()
        self.assertTrue(fixtures["conflicting_duplicate_ids_rejected"])
        fixtures["conflicting_duplicate_ids_rejected"] = False
        result = at2.evaluate_acceptance(
            valid_records(), fixture_checks=fixtures)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(result["gates"]["fixtures"], "FAIL")

    def test_identical_duplicate_ids_handled_correctly(self):
        fixtures = at2.run_fixture_checks()
        self.assertTrue(fixtures["identical_duplicate_ids_deduplicated"])
        base = {
            "product": "P01", "quantity": 5, "sale_code": "AA",
            "transaction_id": "T1",
        }
        data = ref.required_data("sales", [base, dict(base)], ["P01"])
        self.assertEqual(data["P01"]["AA"], 5)

    def test_equal_quantity_distinct_transactions_remain_distinct(self):
        fixtures = at2.run_fixture_checks()
        self.assertTrue(
            fixtures["equal_quantity_distinct_transactions_preserved"])
        base = {
            "product": "P01", "quantity": 5, "sale_code": "AA",
            "transaction_id": "T1",
        }
        twin = dict(base, transaction_id="T2")
        data = ref.required_data("sales", [base, twin], ["P01"])
        self.assertEqual(data["P01"]["AA"], 10)

    def test_missing_or_duplicated_seed_results_detected(self):
        missing = valid_records()
        missing.pop()
        result = at2.evaluate_acceptance(missing)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(result["seed_coverage"]["missing"],
                         [at2.EXPECTED_SEED_END])
        self.assertEqual(result["gates"]["seed_coverage"], "FAIL")

        duplicated = valid_records()
        duplicated.append(make_record(at2.EXPECTED_SEED_START))
        result = at2.evaluate_acceptance(duplicated)
        self.assertFalse(result["at2_pass"])
        self.assertEqual(result["seed_coverage"]["duplicates"],
                         [at2.EXPECTED_SEED_START])
        self.assertEqual(result["gates"]["seed_coverage"], "FAIL")

    def test_duplicate_seed_files_are_detected_from_disk(self):
        with tempfile.TemporaryDirectory() as td:
            seed_dir = Path(td) / "seeds"
            seed_dir.mkdir()
            record = make_record(at2.EXPECTED_SEED_START)
            (seed_dir / "seed_30000.json").write_text(
                json.dumps(record), encoding="utf-8")
            (seed_dir / "seed_30000_copy.json").write_text(
                json.dumps(record), encoding="utf-8")
            records, errors = at2.load_seed_records(seed_dir)
            self.assertEqual(errors, [])
            coverage = at2.check_seed_coverage(records)
            self.assertEqual(coverage["duplicates"],
                             [at2.EXPECTED_SEED_START])
            self.assertFalse(coverage["complete"])

    def test_source_hash_mismatch_stops_validation(self):
        with self.assertRaises(at2.AT2SourceHashError):
            at2.verify_frozen_generator(
                actual_hashes={
                    **at2.source_hashes(),
                    "forklab/audit_v3.py": "0" * 64,
                }
            )
        bad_manifest = dict(v3.generator_manifest())
        bad_manifest["source_sha256"] = "0" * 64
        with self.assertRaises(at2.AT2SourceHashError):
            at2.verify_frozen_generator(manifest=bad_manifest)
        with self.assertRaises(at2.AT2SourceHashError):
            at2.evaluate_acceptance(
                valid_records(),
                actual_hashes={
                    **at2.source_hashes(),
                    "forklab/audit_v3.py": "0" * 64,
                },
            )

    def test_frozen_generator_hash_guard(self):
        checked = at2.verify_frozen_generator()
        self.assertEqual(
            checked["generator_source_sha256"], at2.GENERATOR_SHA256)
        self.assertEqual(
            checked["source_hashes"]["forklab/audit_v3.py"],
            at2.GENERATOR_SHA256,
        )
        self.assertEqual(v3.GENERATOR_VERSION, at2.GENERATOR_VERSION)
        self.assertEqual(
            v3.generator_manifest()["source_sha256"], at2.GENERATOR_SHA256)

    def test_fixture_suite_all_pass(self):
        self.assertEqual(
            at2.run_fixture_checks(),
            {key: True for key in at2.FIXTURE_KEYS},
        )


class AT2PersistenceTests(unittest.TestCase):
    def test_resume_does_not_duplicate_seeds(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "at2"
            calls = []

            def fake_evaluator(seed):
                calls.append(seed)
                return make_record(seed)

            first = at2.run_chunk(
                30000, 2, out, evaluator=fake_evaluator)
            self.assertEqual(first["processed"], [30000, 30001])
            seed_files = sorted((out / "seeds").glob("seed_*.json"))
            self.assertEqual(len(seed_files), 2)
            before = {
                path.name: path.read_bytes() for path in seed_files
            }
            calls_before = list(calls)
            second = at2.run_chunk(
                30000, 2, out, evaluator=fake_evaluator)
            self.assertEqual(second["processed"], [])
            self.assertEqual(second["resumed"], [30000, 30001])
            self.assertEqual(calls, calls_before)
            after = {
                path.name: path.read_bytes()
                for path in sorted((out / "seeds").glob("seed_*.json"))
            }
            self.assertEqual(before, after)
            self.assertEqual(len(after), 2)

    def test_resume_rejects_mismatched_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "at2"
            at2.run_chunk(
                30000, 1, out,
                evaluator=lambda seed: make_record(seed))
            path = out / "seeds" / at2.seed_file_name(30000)
            record = json.loads(path.read_text(encoding="utf-8"))
            record["provenance"]["generator_source_sha256"] = "0" * 64
            path.write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaises(at2.AT2ResumeError):
                at2.run_chunk(
                    30000, 1, out,
                    evaluator=lambda seed: make_record(seed))

    def test_chunk_combine_writes_summary_manifest_and_log(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "at2"
            at2.run_chunk(
                30000, 2, out,
                evaluator=lambda seed: make_record(seed))
            summary = at2.combine_results(
                out, expected_seeds=range(30000, 30002))
            self.assertTrue(summary["at2_pass"])
            self.assertTrue((out / "summary.json").is_file())
            self.assertTrue((out / "SHA256SUMS").is_file())
            self.assertTrue((out / "completion.log").is_file())
            manifest = (out / "SHA256SUMS").read_text(encoding="utf-8")
            self.assertIn("summary.json", manifest)
            self.assertIn("seeds/seed_30000.json", manifest)
            self.assertIn("seeds/seed_30001.json", manifest)
            self.assertIn("chunks/chunk_30000_30001.json", manifest)
            log = (out / "completion.log").read_text(encoding="utf-8")
            self.assertIn("SEED PASS seed=30000", log)
            self.assertIn("CHUNK COMPLETE", log)
            self.assertIn("COMBINE COMPLETE", log)


if __name__ == "__main__":
    unittest.main()
