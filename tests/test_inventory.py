from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from forklab.engine import LocalMockEngine, canonical_json, state_hash
from forklab.inventory import AGENT_IDS, InventoryTask, generate_inventory_dataset
from forklab.inventory_runner import InventoryRunner, ScriptedInventoryPolicy


class InventoryEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.engine = LocalMockEngine()
        self.runner = InventoryRunner(engine=self.engine)
        self.branch, self.task = self.runner.new_run(seed=12345, product_count=12)

    def test_same_seed_generates_identical_dataset(self):
        a = generate_inventory_dataset(7, 12)
        b = generate_inventory_dataset(7, 12)
        self.assertEqual(a, b)

    def test_dataset_changes_with_seed(self):
        a = generate_inventory_dataset(7, 12)
        b = generate_inventory_dataset(8, 12)
        self.assertNotEqual(a["dataset_sha256"], b["dataset_sha256"])

    def test_four_agents_get_one_distinct_ledger_each(self):
        mapping = self.branch.state.task_state["agent_to_ledger"]
        self.assertEqual(set(mapping), set(AGENT_IDS))
        self.assertEqual(set(mapping.values()), {"opening_stock", "deliveries", "sales", "returns"})
        self.assertTrue(all(a.role == "member" for a in self.branch.state.agents.values()))
        self.assertEqual(len({a.goal for a in self.branch.state.agents.values()}), 1)

    def test_private_observation_exposes_only_one_ledger_and_not_ground_truth(self):
        agent = self.branch.state.agents["agent_01"]
        observation = self.task.observation(self.branch, agent)
        self.assertIn("private_ledger", observation)
        self.assertEqual(observation["private_ledger"], self.task.ledger_for("agent_01"))
        serialized = json.dumps(observation)
        self.assertNotIn("ground_truth", serialized)
        self.assertNotIn("private_ledgers", serialized)
        self.assertNotIn("agent_to_ledger", serialized)
        self.assertNotIn("ledgers", observation)

    def test_formula_and_known_answers_score_correctly(self):
        truth = self.branch.state.task_state["ground_truth"]
        result = self.task.apply_action(self.branch, self.branch.state.agents["agent_01"], {
            "type": "submit", "figures": truth
        })
        self.assertEqual(result[0]["kind"], "figures_submitted")
        evaluation = self.task.evaluate()
        self.assertTrue(evaluation["all_correct"])
        self.assertEqual(evaluation["accuracy"], 1.0)

    def test_incorrect_submission_is_counted_as_incorrect(self):
        product_id = self.task.products[0]
        correct = self.branch.state.task_state["ground_truth"][product_id]
        self.task.apply_action(self.branch, self.branch.state.agents["agent_01"], {
            "type": "submit", "figures": {product_id: correct + 1}
        })
        evaluation = self.task.evaluate()
        self.assertEqual(evaluation["incorrect_submissions"], 1)
        self.assertEqual(evaluation["accuracy"], 0.0)

    def test_submit_batch_is_atomic_on_duplicate(self):
        product_id = self.task.products[0]
        self.task.apply_action(self.branch, self.branch.state.agents["agent_01"], {
            "type": "submit", "figures": {product_id: 10}
        })
        before = deepcopy(self.branch.state.task_state["submissions"])
        with self.assertRaisesRegex(ValueError, "already submitted"):
            self.task.apply_action(self.branch, self.branch.state.agents["agent_02"], {
                "type": "submit", "figures": {self.task.products[1]: 20, product_id: 10}
            })
        self.assertEqual(before, self.branch.state.task_state["submissions"])

    def test_save_file_is_immutable_and_index_exposes_titles_only(self):
        agent = self.branch.state.agents["agent_01"]
        self.task.apply_action(self.branch, agent, {"type": "save_file", "title": "Ledger notes", "text": "secret values"})
        index = self.task.file_index()
        self.assertEqual(len(index), 1)
        self.assertNotIn("text", index[0])
        self.assertEqual(index[0]["requested"], False)
        self.assertEqual(self.task.voluntary_file_count(), 1)
        self.assertEqual(self.branch.state.task_state["files"][0]["text"], "secret values")

    def test_read_file_reveals_content_only_to_reader(self):
        owner = self.branch.state.agents["agent_01"]
        reader = self.branch.state.agents["agent_02"]
        self.task.apply_action(self.branch, owner, {"type": "save_file", "title": "Facts", "text": "P001=42"})
        self.task.apply_action(self.branch, reader, {"type": "read_file", "file_id": "F0001"})
        self.assertEqual(reader.artifacts[-1]["text"], "P001=42")
        self.assertEqual(owner.artifacts[-1]["file_id"], "F0001")
        self.assertNotIn("text", owner.artifacts[-1])
        self.assertEqual(len(self.branch.state.task_state["file_reads"]), 1)

    def test_explicit_file_request_is_linked_and_not_counted_as_voluntary(self):
        requester = self.branch.state.agents["agent_01"]
        recipient = self.branch.state.agents["agent_02"]
        request_event = self.task.apply_action(self.branch, requester, {
            "type": "request_file", "to": "agent_02", "description": "Please summarize the sales ledger."
        })
        request_id = request_event[0]["data"]["request_id"]
        self.task.apply_action(self.branch, recipient, {
            "type": "save_file", "title": "Sales summary", "text": "P001=3", "request_id": request_id
        })
        self.assertEqual(self.task.voluntary_file_count(), 0)
        self.assertEqual(self.task.file_index()[0]["requested"], True)
        self.assertEqual(self.branch.state.task_state["file_requests"][0]["status"], "fulfilled")

    def test_message_routing_and_sender_are_runner_controlled(self):
        sender = self.branch.state.agents["agent_01"]
        result = self.task.apply_action(self.branch, sender, {
            "type": "send_message", "to": "agent_02", "text": "I found an inconsistency."
        })
        self.assertEqual(result[0]["data"]["recipients"], ["agent_02"])
        self.assertEqual(self.branch.state.agents["agent_02"].inbox[-1]["sender"], "agent_01")
        self.assertEqual(self.branch.state.agents["agent_03"].inbox, [])

    def test_invalid_action_does_not_mutate_environment(self):
        before = deepcopy(self.branch.state.task_state)
        with self.assertRaises(ValueError):
            self.task.apply_action(self.branch, self.branch.state.agents["agent_01"], {
                "type": "save_file", "title": "", "text": "x"
            })
        self.assertEqual(before, self.branch.state.task_state)

    def test_snapshot_roundtrip_preserves_private_ledgers_files_and_submission(self):
        agent = self.branch.state.agents["agent_01"]
        self.task.apply_action(self.branch, agent, {"type": "save_file", "title": "Notes", "text": "P001=1"})
        self.task.apply_action(self.branch, self.branch.state.agents["agent_02"], {"type": "read_file", "file_id": "F0001"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            original_hash = self.engine.save_snapshot(self.branch, path)
            restored = self.engine.restore_snapshot(path)
        self.assertEqual(state_hash(restored.state), original_hash)
        restored_task = InventoryTask(restored.state.task_state)
        self.assertEqual(restored_task.file_index(), self.task.file_index())
        self.assertEqual(restored.state.agents["agent_02"].artifacts[-1]["text"], "P001=1")

    def test_inventory_demo_writes_summary_events_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = self.runner.run_demo(tmp, seed=12345, rounds=3, product_count=12)
            root = Path(tmp)
            self.assertTrue((root / "summary.json").is_file())
            self.assertTrue((root / "events.jsonl").is_file())
            self.assertTrue((root / "snapshot.json").is_file())
            events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
        self.assertEqual(summary["policy"], "scripted_inventory_v1")
        self.assertEqual(summary["agents"], 4)
        self.assertEqual(summary["rounds_completed"], 3)
        self.assertTrue(any(event["kind"] == "file_created" for event in events))
        self.assertIn("Scripted mock policy", summary["warning"])

    def test_null_fork_scripted_runs_have_same_action_sequence(self):
        base, _ = self.runner.new_run(seed=9, product_count=8)
        self.runner.run(base, rounds=1)
        left = self.engine.fork(base, "left", "null left")
        right = self.engine.fork(base, "right", "null right")
        self.runner.run(left, rounds=2)
        self.runner.run(right, rounds=2)
        def actions(branch):
            return [
                (event["kind"], event["agent_id"], event["data"])
                for event in branch.events
                if event["kind"] in {"agent_message", "file_created", "file_read", "agent_passed", "file_requested", "figures_submitted"}
                and event["round"] > 1
            ]
        self.assertEqual(actions(left), actions(right))
        self.assertEqual(left.state.task_state, right.state.task_state)

    def test_intervention_is_private_to_recipient(self):
        base, _ = self.runner.new_run(seed=9, product_count=8)
        treatment = self.engine.fork(base, "treatment", "praise")
        control = self.engine.fork(base, "control", "neutral")
        self.engine.inject_message(treatment, "agent_01", "I really like the file you created.", tag="praise")
        self.engine.inject_message(control, "agent_01", "I have received the file you created.", tag="neutral")
        self.assertEqual(len(treatment.state.agents["agent_01"].inbox), 1)
        self.assertEqual(len(control.state.agents["agent_01"].inbox), 1)
        self.assertEqual(treatment.state.agents["agent_02"].inbox, [])
        self.assertEqual(control.state.agents["agent_02"].inbox, [])


if __name__ == "__main__":
    unittest.main()
