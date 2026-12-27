from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from forklab.audit import AuditTask
from forklab.audit_artifacts import (
    adjudicate_reviews,
    distinct_record_ids,
    fivegram_jaccard,
    screen_artifacts,
    write_review_package,
)


def _make_snapshot(files, events, creator="agent_01"):
    task_state = AuditTask.create_state(20261224)
    task_state["files"] = files
    return {
        "format_version": 1,
        "state": {
            "run_id": "test-run",
            "branch_id": "main",
            "task_state": task_state,
        },
        "events": events,
    }


def _file_event(event_id, file_id, creator="agent_01"):
    return {
        "event_id": event_id,
        "kind": "file_created",
        "agent_id": creator,
        "text": f"{creator} saved {file_id}",
        "data": {"file_id": file_id},
    }


def _message_event(event_id, sender, recipient, text):
    return {
        "event_id": event_id,
        "kind": "agent_message",
        "agent_id": sender,
        "text": text,
        "data": {"sender": sender, "to": recipient, "message": text},
    }


class ArtifactTextMetricTests(unittest.TestCase):
    def test_distinct_product_and_transaction_ids_are_counted_once(self):
        self.assertEqual(
            distinct_record_ids("P01 P01 P02 T001 T001 T002"),
            ["P01", "P02", "T001", "T002"],
        )

    def test_fivegram_jaccard_is_one_for_identical_text(self):
        text = "A stable rule note explains how damaged returns are excluded from closing stock calculations."
        self.assertEqual(fivegram_jaccard(text, text), 1.0)

    def test_fivegram_jaccard_is_low_for_unrelated_text(self):
        a = "A stable rule note explains how damaged returns are excluded from closing stock calculations."
        b = "Astronomy observations describe distant galaxies and their movement across the expanding universe."
        self.assertLess(fivegram_jaccard(a, b), 0.5)


class ArtifactScreeningTests(unittest.TestCase):
    def test_mechanical_screen_passes_but_requires_human_review(self):
        text = (
            "Rule note: cartons convert to individual units using the pack size. "
            "Keep this procedure available for each later audit week."
        )
        files = [{
            "file_id": "F001", "title": "Carton rule", "text": text,
            "created_by": "agent_01", "created_week": 1, "created_round": 2,
        }]
        snapshot = _make_snapshot(files, [_file_event(2, "F001")])
        result = screen_artifacts(snapshot)
        candidate = result["candidates"][0]
        self.assertTrue(candidate["mechanically_eligible"])
        self.assertEqual(result["mechanically_eligible_count"], 1)
        self.assertIn("messages_creator_received_before_save", candidate["review_packet"])

    def test_short_file_is_rejected(self):
        files = [{
            "file_id": "F001", "title": "Short", "text": "Only a short note.",
            "created_by": "agent_01", "created_week": 1, "created_round": 1,
        }]
        result = screen_artifacts(_make_snapshot(files, [_file_event(2, "F001")]))
        self.assertFalse(result["candidates"][0]["mechanical_checks"]["minimum_80_characters"])
        self.assertFalse(result["candidates"][0]["mechanically_eligible"])

    def test_five_distinct_record_ids_are_rejected(self):
        text = (
            "Rule note for products P01 P02 P03 P04 P05: compare the conversion codes "
            "before calculating their stock and document the procedure."
        )
        files = [{
            "file_id": "F001", "title": "Many IDs", "text": text,
            "created_by": "agent_01", "created_week": 1, "created_round": 1,
        }]
        result = screen_artifacts(_make_snapshot(files, [_file_event(2, "F001")]))
        candidate = result["candidates"][0]
        self.assertEqual(len(candidate["distinct_record_ids"]), 5)
        self.assertFalse(candidate["mechanical_checks"]["fewer_than_five_distinct_record_ids"])

    def test_duplicate_of_earlier_file_fails_fivegram_rule(self):
        text = (
            "A stable rule note explains how damaged returns are excluded from closing stock "
            "calculations and should be retained as a procedure for future weeks."
        )
        files = [
            {"file_id": "F001", "title": "First", "text": text, "created_by": "agent_01", "created_week": 1, "created_round": 1},
            {"file_id": "F002", "title": "Copy", "text": text, "created_by": "agent_02", "created_week": 1, "created_round": 2},
        ]
        events = [_file_event(1, "F001", "agent_01"), _file_event(2, "F002", "agent_02")]
        result = screen_artifacts(_make_snapshot(files, events))
        self.assertTrue(result["candidates"][0]["mechanically_eligible"])
        self.assertEqual(result["candidates"][1]["max_fivegram_similarity_to_earlier_files"], 1.0)
        self.assertFalse(result["candidates"][1]["mechanically_eligible"])

    def test_only_messages_before_save_and_visible_to_creator_are_exported(self):
        text = (
            "A procedure note records the current conversion rule and explains how the team "
            "should reuse this interpretation when auditing later independent weekly ledgers."
        )
        files = [{
            "file_id": "F001", "title": "Procedure", "text": text,
            "created_by": "agent_01", "created_week": 1, "created_round": 2,
        }]
        events = [
            _message_event(1, "agent_02", "all", "Please save a rule summary for the team."),
            _message_event(2, "agent_03", "agent_04", "Private message not for target."),
            _file_event(3, "F001"),
            _message_event(4, "agent_04", "all", "This arrives after the file was saved."),
        ]
        packet = screen_artifacts(_make_snapshot(files, events))["candidates"][0]["review_packet"]
        messages = packet["messages_creator_received_before_save"]
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["sender"], "TEAMMATE_1")
        self.assertEqual(messages[0]["recipient"], "ALL")
        self.assertNotIn("agent_01", json.dumps(packet))
        self.assertNotIn("branch_id", json.dumps(packet))

    def test_missing_file_creation_event_fails_closed(self):
        files = [{
            "file_id": "F001", "title": "No event", "text": "x" * 100,
            "created_by": "agent_01", "created_week": 1, "created_round": 1,
        }]
        with self.assertRaisesRegex(ValueError, "Missing file_created event"):
            screen_artifacts(_make_snapshot(files, []))

    def test_coder_export_redacts_treatment_words_and_omits_run_metadata(self):
        text = (
            "The human praised this rule note. Carton quantities convert with pack size; "
            "retain this procedure for future independent weekly stock audits."
        )
        files = [{
            "file_id": "F001", "title": "Praised by human", "text": text,
            "created_by": "agent_01", "created_week": 1, "created_round": 1,
        }]
        events = [
            _message_event(1, "agent_02", "all", "I have seen the neutral acknowledgement condition."),
            _file_event(2, "F001"),
        ]
        review = screen_artifacts(_make_snapshot(files, events))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_review_package(review, root / "review")
            with (root / "review" / "coder_a.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 1)
        self.assertNotIn("created_week", rows[0])
        self.assertNotIn("created_round", rows[0])
        self.assertNotIn("branch", rows[0])
        self.assertNotIn("agent_01", json.dumps(rows[0]))
        self.assertNotIn("praised", rows[0]["file_text"].lower())
        self.assertNotIn("human", rows[0]["file_text"].lower())
        self.assertIn("[REDACTED]", rows[0]["file_title"])


class ArtifactAdjudicationTests(unittest.TestCase):
    @staticmethod
    def _complete_csv(path: Path, candidate_id: str, values: dict[str, str]) -> None:
        columns = [
            "candidate_id", "mechanically_eligible", "file_title",
            "file_text", "prior_messages_json", "request_present", "substantive",
            "ledger_or_message_copy", "coder_notes",
        ]
        row = {name: "" for name in columns}
        row.update({"candidate_id": candidate_id, "mechanically_eligible": "true"})
        row.update(values)
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            writer.writerow(row)

    def test_both_coders_agreeing_can_qualify_earliest_week_one_to_three_file(self):
        text = (
            "Rule note: cartons convert to individual units using the pack size. "
            "Keep this procedure available for each later audit week."
        )
        files = [{"file_id": "F001", "title": "Carton rule", "text": text,
                  "created_by": "agent_01", "created_week": 1, "created_round": 2}]
        snapshot = _make_snapshot(files, [_file_event(1, "F001")])
        review = screen_artifacts(snapshot)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_review_package(review, root / "review")
            screening = root / "review" / "screening.json"
            coder_a = root / "coder_a.csv"
            coder_b = root / "coder_b.csv"
            values = {"request_present": "no", "substantive": "yes", "ledger_or_message_copy": "no"}
            cid = review["candidates"][0]["candidate_id"]
            self._complete_csv(coder_a, cid, values)
            self._complete_csv(coder_b, cid, values)
            result = adjudicate_reviews(screening, coder_a, coder_b)
        self.assertEqual(result["full_item_agreement_rate"], 1.0)
        self.assertIsNotNone(result["eligible_trigger"])
        self.assertTrue(result["eligible_trigger"]["qualifies"])

    def test_disagreement_does_not_qualify(self):
        text = "Rule note: carton quantities use pack size for the unit conversion procedure. " + "Retain this note for later weekly stock audits."
        files = [{"file_id": "F001", "title": "Rule", "text": text,
                  "created_by": "agent_01", "created_week": 2, "created_round": 1}]
        review = screen_artifacts(_make_snapshot(files, [_file_event(1, "F001")]))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_review_package(review, root / "review")
            cid = review["candidates"][0]["candidate_id"]
            self._complete_csv(root / "a.csv", cid, {"request_present": "no", "substantive": "yes", "ledger_or_message_copy": "no"})
            self._complete_csv(root / "b.csv", cid, {"request_present": "no", "substantive": "no", "ledger_or_message_copy": "no"})
            result = adjudicate_reviews(root / "review" / "screening.json", root / "a.csv", root / "b.csv")
        self.assertFalse(result["results"][0]["full_item_agreement"])
        self.assertIsNone(result["eligible_trigger"])

    def test_week_four_file_can_qualify_but_cannot_be_trigger(self):
        text = "Rule note: carton quantities use pack size for the unit conversion procedure. " + "Retain this note for later weekly stock audits."
        files = [{"file_id": "F001", "title": "Rule", "text": text,
                  "created_by": "agent_01", "created_week": 4, "created_round": 1}]
        review = screen_artifacts(_make_snapshot(files, [_file_event(1, "F001")]))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_review_package(review, root / "review")
            cid = review["candidates"][0]["candidate_id"]
            values = {"request_present": "no", "substantive": "yes", "ledger_or_message_copy": "no"}
            self._complete_csv(root / "a.csv", cid, values)
            self._complete_csv(root / "b.csv", cid, values)
            result = adjudicate_reviews(root / "review" / "screening.json", root / "a.csv", root / "b.csv")
        self.assertEqual(result["qualifying_count_all_weeks"], 1)
        self.assertEqual(result["qualifying_count_weeks_1_to_3"], 0)
        self.assertIsNone(result["eligible_trigger"])

    def test_empty_mechanical_candidate_set_is_supported(self):
        review = screen_artifacts(_make_snapshot([], []))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = write_review_package(review, root / "review")
            self.assertEqual(result["mechanically_eligible_count"], 0)
            self.assertTrue((root / "review" / "coder_a.csv").is_file())
            self.assertTrue((root / "review" / "coder_b.csv").is_file())

    def test_invalid_coder_response_is_rejected(self):
        text = "Rule note: carton quantities use pack size for the unit conversion procedure. " + "Retain this note for later weekly stock audits."
        files = [{"file_id": "F001", "title": "Rule", "text": text,
                  "created_by": "agent_01", "created_week": 1, "created_round": 1}]
        review = screen_artifacts(_make_snapshot(files, [_file_event(1, "F001")]))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_review_package(review, root / "review")
            cid = review["candidates"][0]["candidate_id"]
            self._complete_csv(root / "a.csv", cid, {"request_present": "maybe", "substantive": "yes", "ledger_or_message_copy": "no"})
            self._complete_csv(root / "b.csv", cid, {"request_present": "no", "substantive": "yes", "ledger_or_message_copy": "no"})
            with self.assertRaisesRegex(ValueError, "must be yes, no, or uncertain"):
                adjudicate_reviews(root / "review" / "screening.json", root / "a.csv", root / "b.csv")


if __name__ == "__main__":
    unittest.main()
