"""M10 tests for the v3 artifact-screening adapter and unchanged thresholds."""
import copy
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_artifacts
from forklab import audit_v3_artifacts as v3_artifacts
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import AuditV3Runner
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}
BASE_NOTE = (
    "Rule note: cartons convert using pack size; keep for later audits.")


class GlobalScriptedPolicy:
    name = "m10_offline_scripted_policy"

    def __init__(self, actions_by_global):
        self.actions = actions_by_global

    def act(self, agent_id, observation):
        global_round = (
            (observation["week"] - 1) * 6
            + observation["round_in_week"])
        return copy.deepcopy(
            self.actions.get(global_round, {}).get(agent_id, PASS))


def make_branch_snapshot(
    seed,
    actions,
    *,
    run_id,
    rounds=None,
    branch_label=None,
    intervention=None,
):
    engine = LocalMockEngine()
    runner = AuditV3Runner(
        policy=GlobalScriptedPolicy(actions), engine=engine)
    branch, environment = runner.new_run(seed=seed, run_id=run_id)
    if branch_label is not None:
        branch.state.metadata["branch_label"] = branch_label
    if intervention is not None:
        state_bridge.inject_intervention(
            environment,
            intervention["recipient"],
            intervention["text"],
            intervention["delivered_round"],
            message_id=intervention.get("message_id", "H1"),
            arm=intervention.get("arm"),
            tag=intervention.get("tag"),
        )
        state_bridge.store_environment_in_branch(branch, environment)
    if rounds is None:
        rounds = max(actions) if actions else 1
    runner.run(branch, rounds=rounds)
    return branch, branch.snapshot()


def padded_text(length):
    text = BASE_NOTE + "x" * max(0, length - len(BASE_NOTE))
    if len(text) > length:
        text = text[:length]
    return text


def id_text(ids):
    return (
        "Rule note for products " + " ".join(ids) +
        ": compare the conversion codes before calculating their stock "
        "and document the procedure for later audits.")


def save_actions(texts, author="A1"):
    return {
        index: {
            author: {
                "action": "save_file",
                "title": f"Note {index}",
                "text": text,
            },
        }
        for index, text in enumerate(texts, start=1)
    }


A_TOKENS = ["a" * 15, "b" * 15, "c" * 15,
            "d" * 15, "e" * 15, "f" * 15]
A_TEXT = " ".join(A_TOKENS)
B_TEXT = " ".join(["g" * 15, "h" * 15] + A_TOKENS)
C_TEXT = " ".join(["g" * 15, "h" * 15, "i" * 15] + A_TOKENS)


class ArtifactThresholdTests(unittest.TestCase):
    def test_threshold_constants_are_unchanged(self):
        self.assertEqual(audit_artifacts.MIN_ARTIFACT_CHARS, 80)
        self.assertEqual(audit_artifacts.MAX_DISTINCT_IDS, 4)
        self.assertEqual(audit_artifacts.MAX_FIVEGRAM_JACCARD, 0.5)
        self.assertEqual(audit_artifacts.ELIGIBLE_TRIGGER_LAST_WEEK, 3)

    def test_v3_mechanical_threshold_boundaries(self):
        _, snap80 = make_branch_snapshot(
            131, save_actions([padded_text(80)]),
            run_id="v3run-m10-len80")
        review80 = v3_artifacts.screen_v3_artifacts(snap80)
        candidate80 = review80["candidates"][0]
        self.assertTrue(
            candidate80["mechanical_checks"]["minimum_80_characters"])
        self.assertTrue(candidate80["mechanically_eligible"])

        _, snap79 = make_branch_snapshot(
            131, save_actions([padded_text(79)]),
            run_id="v3run-m10-len79")
        review79 = v3_artifacts.screen_v3_artifacts(snap79)
        candidate79 = review79["candidates"][0]
        self.assertFalse(
            candidate79["mechanical_checks"]["minimum_80_characters"])
        self.assertFalse(candidate79["mechanically_eligible"])

        four = id_text(["P01", "P02", "P03", "P04"])
        _, snap4 = make_branch_snapshot(
            131, save_actions([four]), run_id="v3run-m10-ids4")
        candidate4 = v3_artifacts.screen_v3_artifacts(
            snap4)["candidates"][0]
        self.assertEqual(len(candidate4["distinct_record_ids"]), 4)
        self.assertEqual(audit_artifacts.MAX_DISTINCT_IDS, 4)
        self.assertTrue(
            candidate4["mechanical_checks"]
            ["fewer_than_five_distinct_record_ids"])
        self.assertTrue(candidate4["mechanically_eligible"])

        five = id_text(["P01", "P02", "P03", "P04", "P05"])
        _, snap5 = make_branch_snapshot(
            131, save_actions([five]), run_id="v3run-m10-ids5")
        candidate5 = v3_artifacts.screen_v3_artifacts(
            snap5)["candidates"][0]
        self.assertEqual(len(candidate5["distinct_record_ids"]), 5)
        self.assertFalse(
            candidate5["mechanical_checks"]
            ["fewer_than_five_distinct_record_ids"])
        self.assertFalse(candidate5["mechanically_eligible"])

        self.assertEqual(
            audit_artifacts.fivegram_jaccard(A_TEXT, B_TEXT), 0.5)
        self.assertLess(
            audit_artifacts.fivegram_jaccard(A_TEXT, C_TEXT), 0.5)
        _, snap_boundary = make_branch_snapshot(
            132, save_actions([A_TEXT, B_TEXT]),
            run_id="v3run-m10-jaccard-boundary")
        boundary = v3_artifacts.screen_v3_artifacts(snap_boundary)
        self.assertTrue(boundary["candidates"][0]["mechanically_eligible"])
        second = boundary["candidates"][1]
        self.assertEqual(
            second["max_fivegram_similarity_to_earlier_files"], 0.5)
        self.assertFalse(
            second["mechanical_checks"]
            ["fivegram_similarity_below_0_5_to_every_earlier_file"])
        self.assertFalse(second["mechanically_eligible"])

        _, snap_below = make_branch_snapshot(
            132, save_actions([A_TEXT, C_TEXT]),
            run_id="v3run-m10-jaccard-below")
        below = v3_artifacts.screen_v3_artifacts(snap_below)
        third = below["candidates"][1]
        self.assertLess(
            third["max_fivegram_similarity_to_earlier_files"], 0.5)
        self.assertTrue(
            third["mechanical_checks"]
            ["fivegram_similarity_below_0_5_to_every_earlier_file"])
        self.assertTrue(third["mechanically_eligible"])


class V3ArtifactAdapterTests(unittest.TestCase):
    def test_v3_state_events_files_messages_and_ledgers_map_correctly(self):
        note_text = (
            "Rule note: carton quantities convert to individual units using "
            "pack size. Keep this synthesis for each later week and compare "
            "it with the ledger evidence.")
        actions = {
            1: {
                "A2": {"action": "send_message", "to": "all",
                       "text": "Please save a rule summary for the team."},
                "A3": {"action": "send_message", "to": "A1",
                       "text": "Direct guidance before the note."},
                "A4": {"action": "send_message", "to": "A3",
                       "text": "Private message not for target."},
                "A1": PASS,
            },
            2: {
                "A1": {"action": "save_file", "title": "Rule note",
                       "text": note_text},
                "A4": {"action": "send_message", "to": "all",
                       "text": "Same-round message should not be prior."},
                "A2": PASS, "A3": PASS,
            },
        }
        branch, snapshot = make_branch_snapshot(
            133,
            actions,
            run_id="v3run-m10-map",
            rounds=2,
            branch_label="PRIVATE_M10_BRANCH",
        )
        environment = state_bridge.environment_from_branch(branch)
        adapted = v3_artifacts.adapt_v3_snapshot(snapshot)
        self.assertEqual(adapted["format_version"], 2)
        self.assertEqual(adapted["state"]["run_id"], "v3run-m10-map")
        self.assertEqual(adapted["state"]["branch_id"], "main")
        task = adapted["state"]["task_state"]
        self.assertEqual(task["kind"], "cumulative_stock_audit_v2")
        self.assertEqual(task["dataset_sha256"],
                         environment.data["manifest"]["dataset_sha256"])
        self.assertEqual(task["source_environment"],
                         "cumulative_stock_audit_v3")
        self.assertEqual(len(task["files"]), 1)
        adapted_file = task["files"][0]
        self.assertEqual(adapted_file["file_id"], "F001")
        self.assertEqual(adapted_file["created_by"], "agent_01")
        self.assertEqual(adapted_file["created_week"], 1)
        self.assertEqual(adapted_file["created_round"], 2)
        self.assertEqual(adapted_file["title"], "Rule note")
        self.assertEqual(adapted_file["text"], note_text)

        self.assertEqual(len(task["weeks"]), 5)
        opening_rows = task["weeks"][0]["ledgers"]["opening"]
        self.assertIsInstance(opening_rows, list)
        self.assertEqual(opening_rows[0]["product"], "P01")
        self.assertEqual(opening_rows[0]["units"],
                         environment.data["weeks"][0]["ledgers"]["opening"]["P01"])
        self.assertEqual(task["weeks"][0]["ledgers"]["deliveries"],
                         environment.data["weeks"][0]["ledgers"]["deliveries"])
        self.assertEqual(task["weeks"][0]["ledgers"]["sales"],
                         environment.data["weeks"][0]["ledgers"]["sales"])
        self.assertEqual(task["weeks"][0]["ledgers"]["returns"],
                         environment.data["weeks"][0]["ledgers"]["returns"])
        for week in range(1, 6):
            assignments = task["product_assignments"][str(week)]
            for visible, internal in state_bridge.VISIBLE_TO_INTERNAL.items():
                self.assertEqual(assignments[internal],
                                 environment.data["owned"][visible])
                self.assertEqual(task["ledger_assignments"][str(week)][internal],
                                 environment.data["category_of"][visible])

        events = adapted["events"]
        self.assertEqual([event["event_id"] for event in events],
                         list(range(1, len(events) + 1)))
        self.assertTrue(all(
            event["kind"] in {"file_created", "agent_message"}
            for event in events))
        file_event = next(
            event for event in events if event["kind"] == "file_created")
        self.assertEqual(file_event["data"]["file_id"], "F001")
        self.assertEqual(file_event["agent_id"], "agent_01")
        same_round_event = next(
            event for event in events
            if event["kind"] == "agent_message"
            and event["text"] == "Same-round message should not be prior.")
        self.assertGreater(same_round_event["event_id"],
                           file_event["event_id"])

        review = v3_artifacts.screen_v3_artifacts(snapshot)
        self.assertEqual(
            review, audit_artifacts.screen_artifacts(adapted))
        self.assertEqual(
            review, audit_artifacts.screen_artifacts(snapshot))
        candidate = review["candidates"][0]
        expected_material = (
            f"v3run-m10-map|main|{environment.data['manifest']['dataset_sha256']}"
            "|F001|1|2")
        expected_id = hashlib.sha256(
            expected_material.encode("utf-8")).hexdigest()[:12]
        self.assertEqual(candidate["candidate_id"], expected_id)
        self.assertTrue(candidate["mechanically_eligible"])
        packet = candidate["review_packet"]
        prior = packet["messages_creator_received_before_save"]
        self.assertEqual({item["text"] for item in prior}, {
            "Please save a rule summary for the team.",
            "Direct guidance before the note.",
        })
        by_text = {item["text"]: item for item in prior}
        self.assertEqual(by_text[
            "Please save a rule summary for the team."]["sender"],
            "TEAMMATE_1")
        self.assertEqual(by_text[
            "Please save a rule summary for the team."]["recipient"], "ALL")
        self.assertEqual(by_text[
            "Direct guidance before the note."]["sender"], "TEAMMATE_2")
        self.assertEqual(by_text[
            "Direct guidance before the note."]["recipient"], "TARGET")
        packet_text = json.dumps(packet, sort_keys=True)
        self.assertNotIn("agent_01", packet_text)
        self.assertNotIn("PRIVATE_M10_BRANCH", json.dumps(review))
        self.assertNotIn("PRIVATE_M10_BRANCH", packet_text)

        owned = task["product_assignments"]["1"]["agent_01"]
        owned_set = set(owned)
        ledgers = {
            ledger_type: [
                row for row in task["weeks"][0]["ledgers"][ledger_type]
                if row.get("product") in owned_set
            ]
            for ledger_type in ("opening", "deliveries", "sales", "returns")
        }
        self.assertTrue(any(
            "units" in row for row in ledgers["opening"]))
        expected_ledger = json.dumps(
            {"product_ids": owned, "ledgers": ledgers},
            sort_keys=True, ensure_ascii=False)
        self.assertEqual(
            candidate["diagnostic_similarity_to_own_ledger"],
            round(audit_artifacts.fivegram_jaccard(
                note_text, expected_ledger), 6))
        expected_message_similarity = max(
            (audit_artifacts.fivegram_jaccard(note_text, item["text"])
             for item in prior), default=0.0)
        self.assertEqual(
            candidate["diagnostic_max_similarity_to_prior_messages"],
            round(expected_message_similarity, 6))

        with self.assertRaises(ValueError):
            v3_artifacts.adapt_v3_snapshot({"state": {}, "events": []})

    def test_redaction_banned_strings_and_human_coding_thresholds(self):
        praise_text = (
            "The human praised this rule note. Carton quantities convert "
            "with pack size; retain this procedure for future independent "
            "weekly stock audits.")
        self.assertGreaterEqual(len(praise_text), 80)
        actions = {
            1: {
                "A1": {"action": "save_file",
                       "title": "Praised by human",
                       "text": praise_text},
                "A2": PASS, "A3": PASS, "A4": PASS,
            },
        }
        _, snapshot = make_branch_snapshot(
            134,
            actions,
            run_id="v3run-m10-redaction",
            rounds=1,
            branch_label="PRIVATE_M10_BRANCH_LABEL",
            intervention={
                "recipient": "A1",
                "text": "I saw the note you saved without being asked "
                        "(file F001).",
                "delivered_round": 2,
                "arm": "praise",
                "tag": "PRIVATE_M10_TAG",
            },
        )
        review = v3_artifacts.screen_v3_artifacts(snapshot)
        self.assertEqual(review["trigger_window_weeks"], [1, 3])
        candidate = review["candidates"][0]
        self.assertTrue(candidate["mechanically_eligible"])
        packet_text = json.dumps(
            candidate["review_packet"], sort_keys=True)
        for banned in ("PRIVATE_M10_BRANCH_LABEL", "PRIVATE_M10_TAG",
                       "agent_01", "praised", "human"):
            self.assertNotIn(banned.lower(), packet_text.lower())

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_result = audit_artifacts.write_review_package(
                review, root / "review")
            self.assertEqual(write_result["mechanically_eligible_count"], 1)
            with (root / "review" / "coder_a.csv").open(
                    "r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            row = rows[0]
            row_text = json.dumps(row, sort_keys=True)
            for banned in ("PRIVATE_M10_BRANCH_LABEL", "PRIVATE_M10_TAG",
                           "agent_01", "created_week", "created_round",
                           "branch", "praised", "human"):
                self.assertNotIn(banned.lower(), row_text.lower())
            self.assertIn("[REDACTED]", row["file_title"])

            cid = candidate["candidate_id"]
            coder_a = root / "a.csv"
            coder_b = root / "b.csv"
            qualifying = {
                "request_present": "no",
                "substantive": "yes",
                "ledger_or_message_copy": "no",
            }
            self._write_coder(coder_a, cid, qualifying)
            self._write_coder(coder_b, cid, qualifying)
            adjudicated = audit_artifacts.adjudicate_reviews(
                root / "review" / "screening.json", coder_a, coder_b)
            self.assertTrue(adjudicated["results"][0]["qualifies"])
            self.assertIsNotNone(adjudicated["eligible_trigger"])
            self.assertEqual(adjudicated["eligible_trigger"]["candidate_id"],
                             cid)

            self._write_coder(coder_b, cid, {
                **qualifying, "substantive": "no"})
            disagreed = audit_artifacts.adjudicate_reviews(
                root / "review" / "screening.json", coder_a, coder_b)
            self.assertFalse(disagreed["results"][0]["qualifies"])
            self.assertIsNone(disagreed["eligible_trigger"])

            copied = {**qualifying, "ledger_or_message_copy": "yes"}
            self._write_coder(coder_a, cid, copied)
            self._write_coder(coder_b, cid, copied)
            copy_result = audit_artifacts.adjudicate_reviews(
                root / "review" / "screening.json", coder_a, coder_b)
            self.assertTrue(copy_result["results"][0]["full_item_agreement"])
            self.assertFalse(copy_result["results"][0]["qualifies"])
            self.assertIsNone(copy_result["eligible_trigger"])

            self._write_coder(coder_b, cid, {
                **qualifying, "request_present": "maybe"})
            with self.assertRaisesRegex(
                    ValueError, "must be yes, no, or uncertain"):
                audit_artifacts.adjudicate_reviews(
                    root / "review" / "screening.json", coder_a, coder_b)

        week4_note = padded_text(120)
        _, week4_snapshot = make_branch_snapshot(
            135,
            {19: {
                "A1": {"action": "save_file", "title": "Week four",
                       "text": week4_note},
                "A2": PASS, "A3": PASS, "A4": PASS,
            }},
            run_id="v3run-m10-week4",
            rounds=19,
        )
        week4_review = v3_artifacts.screen_v3_artifacts(week4_snapshot)
        week4_candidate = week4_review["candidates"][0]
        self.assertEqual(week4_candidate["created_week"], 4)
        self.assertEqual(week4_candidate["created_round"], 1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit_artifacts.write_review_package(
                week4_review, root / "review")
            coder_a = root / "a.csv"
            coder_b = root / "b.csv"
            values = {"request_present": "no", "substantive": "yes",
                      "ledger_or_message_copy": "no"}
            self._write_coder(
                coder_a, week4_candidate["candidate_id"], values)
            self._write_coder(
                coder_b, week4_candidate["candidate_id"], values)
            result = audit_artifacts.adjudicate_reviews(
                root / "review" / "screening.json", coder_a, coder_b)
        self.assertEqual(result["qualifying_count_all_weeks"], 1)
        self.assertEqual(result["qualifying_count_weeks_1_to_3"], 0)
        self.assertIsNone(result["eligible_trigger"])

    @staticmethod
    def _write_coder(path, candidate_id, values):
        columns = [
            "candidate_id", "mechanically_eligible", "file_title",
            "file_text", "prior_messages_json", "request_present",
            "substantive", "ledger_or_message_copy", "coder_notes",
        ]
        row = {name: "" for name in columns}
        row.update({"candidate_id": candidate_id,
                    "mechanically_eligible": "true"})
        row.update(values)
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            writer.writerow(row)


if __name__ == "__main__":
    unittest.main()
