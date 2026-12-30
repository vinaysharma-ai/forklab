import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_at2 as at2
from forklab import audit_v3_reference as ref

PROVENANCE = at2.provenance()


def _weekly_non_pass(team_name):
    if team_name == "message_only":
        return [8, 8, 8, 8, 8]
    return [12, 12, 12, 12, 8]


def make_team(
    team_name,
    complete=True,
    *,
    non_pass=None,
    invalid=0,
    over_limit=0,
    note_visibility=0,
    note_rule=0,
    failures=None,
    weekly=None,
):
    expected = 40 if team_name == "message_only" else 56
    if non_pass is None:
        non_pass = expected
    if failures is None:
        failures = [] if complete else ["synthetic reference failure"]
    if weekly is None:
        weekly = [
            {
                "week": index,
                "submitted": 32,
                "correct": 32,
                "complete": True,
                "non_pass": per_week,
                "invalid": 0,
            }
            for index, per_week in enumerate(
                _weekly_non_pass(team_name), start=1
            )
        ]
    return {
        "name": team_name,
        "use_files": team_name == "message_plus_file",
        "required_non_pass": expected,
        "non_pass": non_pass,
        "invalid": invalid,
        "over_limit_messages": over_limit,
        "note_views_checked": 0,
        "note_visibility_failures": note_visibility,
        "note_rule_failures": note_rule,
        "max_message_chars": {
            "opening": 146,
            "deliveries": 291,
            "sales": 256,
            "returns": 256,
        },
        "weekly": weekly,
        "failures": failures,
        "complete": complete,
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
    pass_value=None,
):
    message_only = make_team(
        "message_only", "message_only" not in incomplete_teams)
    message_plus_file = make_team(
        "message_plus_file",
        "message_plus_file" not in incomplete_teams,
    )
    transaction_weeks = [
        {
            "week": index,
            "conflicting_ids": [],
            "identical_duplicate_ids": ["T1"],
            "identical_duplicates_present": True,
            "equal_quantity_distinct_present": True,
            "pass": True,
        }
        for index in range(1, v3.WEEKS + 1)
    ]
    lossless_weeks = [
        {
            "week": index,
            "categories": {
                category: {
                    "pass": True,
                    "encoded_chars": 100,
                    "encoded_within_limit": True,
                    "decoded_exactly": True,
                    "zero_values": 0,
                    "multiple_row_products": 1,
                }
                for category in v3.CATEGORIES
            },
        }
        for index in range(1, v3.WEEKS + 1)
    ]
    rule_weeks = [
        {
            "week": index,
            "inferred": ["carton", "AA"],
            "expected": ["carton", "AA"],
            "match": True,
            "error": None,
            "pass": True,
        }
        for index in range(1, v3.WEEKS + 1)
    ]
    record = {
        "seed": seed,
        "dataset_sha256": "a" * 64,
        "generator_invariants": {
            "pass": not invariant_failures,
            "failures": list(invariant_failures),
            "min_single_agent_consistent": 2,
        },
        "transaction_semantics": {
            "pass": not transaction_failures,
            "failures": list(transaction_failures),
            "weeks": transaction_weeks,
        },
        "lossless_decoding": {
            "pass": not lossless_failures,
            "failures": list(lossless_failures),
            "message_length_failures": [],
            "max_message_chars": {
                "opening": 146,
                "deliveries": 291,
                "sales": 256,
                "returns": 256,
            },
            "weeks": lossless_weeks,
        },
        "rule_inference": {
            "pass": not rule_failures,
            "failures": list(rule_failures),
            "weeks": rule_weeks,
        },
        "observation_leakage": {
            "pass": not leaks,
            "leaks": list(leaks),
        },
        "reference_teams": {
            "message_only": message_only,
            "message_plus_file": message_plus_file,
        },
        "weeks": [{"week": index} for index in range(1, v3.WEEKS + 1)],
        "provenance": copy.deepcopy(PROVENANCE),
        "failures": [],
        "pass": not (
            invariant_failures or transaction_failures or lossless_failures
            or rule_failures or leaks or incomplete_teams
        ),
    }
    if pass_value is not None:
        record["pass"] = pass_value
    return record


def valid_records(count=at2.EXPECTED_SEED_COUNT):
    return [
        make_record(at2.EXPECTED_SEED_START + offset)
        for offset in range(count)
    ]


class AT2AcceptanceTests(unittest.TestCase):
    def test_exact_500_of_500_acceptance(self):
        result = at2.evaluate_acceptance(valid_records())
        self.assertTrue(result["at2_pass"], result["gates"])
        self.assertEqual(
            result["reference_policy_metrics"]["message_only"]["complete_runs"],
            500,
        )
        self.assertEqual(
            result["reference_policy_metrics"]["message_plus_file"]["complete_runs"],
            500,
        )
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "PASS")
        self.assertEqual(result["gates"]["record_provenance"], "PASS")
        self.assertEqual(result["gates"]["record_schema"], "PASS")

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
        self.assertIn(
            "30000",
            result["deterministic_invariants"]["generator_invariant_failures"],
        )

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
            at2.verify_frozen_generator(
                expected_hashes={"forklab/audit_v3.py": "0" * 64})
        with self.assertRaises(at2.AT2SourceHashError):
            at2.evaluate_acceptance(
                valid_records(),
                actual_hashes={
                    **at2.source_hashes(),
                    "forklab/audit_v3.py": "0" * 64,
                },
            )

    def test_verify_sources_false_is_rejected(self):
        with self.assertRaises(at2.AT2SourceHashError):
            at2.evaluate_acceptance(valid_records(), verify_sources=False)
        with self.assertRaises(at2.AT2SourceHashError):
            at2.evaluate_acceptance(
                valid_records(),
                verify_sources=0,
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

    # ---- critical acceptance-layer regression tests ----

    def _assert_rejected(self, records):
        result = at2.evaluate_acceptance(records)
        self.assertFalse(result["at2_pass"], result["gates"])
        return result

    def test_rejects_complete_true_with_wrong_non_pass_total(self):
        records = valid_records()
        records[0]["reference_teams"]["message_only"]["non_pass"] = 39
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")
        self.assertIn("non_pass", " ".join(
            result["gates"] and result["reference_policy_metrics"]
            ["message_only"]["failures"]["30000"]
        ))

    def test_rejects_nonzero_invalid_actions(self):
        records = valid_records()
        records[0]["reference_teams"]["message_only"]["invalid"] = 1
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")
        self.assertIn("invalid", " ".join(
            result["reference_policy_metrics"]["message_only"]
            ["failures"]["30000"]
        ))

    def test_rejects_nonzero_over_limit_messages(self):
        records = valid_records()
        records[0]["reference_teams"]["message_only"][
            "over_limit_messages"] = 1
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_note_visibility_failures(self):
        records = valid_records()
        records[0]["reference_teams"]["message_plus_file"][
            "note_visibility_failures"] = 1
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_note_rule_failures(self):
        records = valid_records()
        records[0]["reference_teams"]["message_plus_file"][
            "note_rule_failures"] = 1
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_weekly_scores_not_32_of_32(self):
        records = valid_records()
        records[0]["reference_teams"]["message_only"]["weekly"][0][
            "correct"] = 31
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_top_level_pass_false_with_section_flags_true(self):
        records = valid_records()
        records[0] = make_record(at2.EXPECTED_SEED_START, pass_value=False)
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["record_schema"], "FAIL")
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_malformed_non_boolean_flags(self):
        records = valid_records()
        records[0]["generator_invariants"]["pass"] = "yes"
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["generator_invariants"], "FAIL")

        records = valid_records()
        records[0]["reference_teams"]["message_only"]["complete"] = "yes"
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_rejects_missing_provenance(self):
        records = valid_records()
        del records[0]["provenance"]
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["record_provenance"], "FAIL")
        self.assertEqual(result["gates"]["record_schema"], "FAIL")

    def test_rejects_wrong_generator_version_in_provenance(self):
        records = valid_records()
        records[0]["provenance"]["generator_version"] = "wrong_version"
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["record_provenance"], "FAIL")

    def test_rejects_incorrect_generator_source_hash_in_provenance(self):
        records = valid_records()
        records[0]["provenance"]["generator_source_sha256"] = "0" * 64
        records[0]["provenance"]["source_hashes"][
            "forklab/audit_v3.py"] = "0" * 64
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["record_provenance"], "FAIL")

    def test_rejects_incorrect_other_frozen_source_hashes(self):
        for relative in (
            "forklab/audit_v3_reference.py",
            "forklab/audit_v3_adversary.py",
            "forklab/audit_v3_validate.py",
        ):
            with self.subTest(relative=relative):
                records = valid_records()
                records[0]["provenance"]["source_hashes"][relative] = "0" * 64
                result = self._assert_rejected(records)
                self.assertEqual(result["gates"]["record_provenance"], "FAIL")

    def test_rejects_malformed_record_sections_and_failure_lists(self):
        records = valid_records()
        records[0]["lossless_decoding"]["pass"] = True
        records[0]["lossless_decoding"]["failures"] = ["contradictory"]
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["lossless_decoding"], "FAIL")

        records = valid_records()
        records[0]["reference_teams"]["message_only"]["complete"] = True
        records[0]["reference_teams"]["message_only"]["failures"] = ["x"]
        result = self._assert_rejected(records)
        self.assertEqual(result["gates"]["reference_policy_500_of_500"], "FAIL")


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
            self.assertTrue(summary["at2_pass"], summary["gates"])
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
            self.assertTrue(at2.verify_sha256sums(out)["ok"])

    def test_combine_rejects_corrupted_records(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "at2"
            at2.run_chunk(
                30000, 2, out,
                evaluator=lambda seed: make_record(seed))
            seed_path = out / "seeds" / at2.seed_file_name(30000)
            record = json.loads(seed_path.read_text(encoding="utf-8"))
            record["reference_teams"]["message_only"]["non_pass"] = 39
            seed_path.write_text(json.dumps(record), encoding="utf-8")
            # No pre-existing manifest: combine must evaluate and fail.
            summary = at2.combine_results(
                out, expected_seeds=range(30000, 30002))
            self.assertFalse(summary["at2_pass"])
            self.assertEqual(
                summary["gates"]["reference_policy_500_of_500"], "FAIL")

    def test_combine_verifies_existing_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "at2"
            at2.run_chunk(
                30000, 2, out,
                evaluator=lambda seed: make_record(seed))
            summary = at2.combine_results(
                out, expected_seeds=range(30000, 30002))
            self.assertTrue(summary["at2_pass"])
            seed_path = out / "seeds" / at2.seed_file_name(30000)
            record = json.loads(seed_path.read_text(encoding="utf-8"))
            record["pass"] = False
            seed_path.write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaises(at2.AT2ManifestError):
                at2.combine_results(
                    out, expected_seeds=range(30000, 30002))


class AT2IntegrationTests(unittest.TestCase):
    def test_development_seed_schema_and_acceptance(self):
        # Seed 0 is a development seed, never the held-out 30000-30499 block.
        record = at2.evaluate_seed(0)
        self.assertTrue(record["pass"], record["failures"])
        self.assertEqual(record["provenance"], PROVENANCE)
        result = at2.evaluate_acceptance(
            [record], expected_seeds=range(0, 1))
        self.assertTrue(result["at2_pass"], result["gates"])
        self.assertEqual(
            record["reference_teams"]["message_only"]["non_pass"], 40)
        self.assertEqual(
            record["reference_teams"]["message_plus_file"]["non_pass"], 56)
        self.assertEqual(len(record["weeks"]), v3.WEEKS)


if __name__ == "__main__":
    unittest.main()
