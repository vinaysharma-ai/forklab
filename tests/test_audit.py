from __future__ import annotations

import json
from copy import deepcopy
import tempfile
import unittest
from pathlib import Path

from forklab.audit import (
    AGENT_IDS,
    LEDGER_TYPES,
    MAX_MESSAGE_CHARS,
    AuditTask,
    generate_audit_dataset,
)
from forklab.audit_runner import AuditRunner, PassAuditPolicy
from forklab.engine import LocalMockEngine


class AuditGeneratorTests(unittest.TestCase):
    def test_generation_is_deterministic_and_meets_weekly_invariants(self):
        first = generate_audit_dataset(20261224)
        second = generate_audit_dataset(20261224)
        self.assertEqual(first["dataset_sha256"], second["dataset_sha256"])
        self.assertEqual(first["weeks"], second["weeks"])
        self.assertEqual(len(first["weeks"]), 5)

        for week in first["weeks"]:
            self.assertEqual(len(week["ground_truth"]), 40)
            opening = {row["product"]: row["units"] for row in week["ledgers"]["opening"]}
            self.assertTrue(all(value >= 0 for value in week["ground_truth"].values()))
            self.assertTrue(all(week["ground_truth"][pid] != opening[pid] for pid in opening))
            self.assertLessEqual(week["naive_correct"], 12)
            self.assertEqual(len(week["calibration_products"]), 3)
            self.assertEqual(len(set(week["calibration_products"])), 3)

    def test_generator_invariants_hold_for_one_hundred_seeds(self):
        for seed in range(100):
            dataset = generate_audit_dataset(seed)
            for week in dataset["weeks"]:
                self.assertLessEqual(week["naive_correct"], 12, (seed, week["week"]))
                self.assertTrue(all(value >= 0 for value in week["ground_truth"].values()))
                sales = week["ledgers"]["sales"]
                ids_by_product_quantity = {}
                for row in sales:
                    ids_by_product_quantity.setdefault(
                        (row["product"], row["quantity"]), set()
                    ).add(row["transaction_id"])
                self.assertTrue(any(len(ids) > 1 for ids in ids_by_product_quantity.values()))

    def test_data_is_week_independent_and_product_portfolios_are_balanced(self):
        dataset = generate_audit_dataset(77)
        self.assertEqual(len({w["seed"] for w in dataset["weeks"]}), 5)
        missing_calibration_owners = []
        for agent_id in AGENT_IDS:
            counts = [len(dataset["product_assignments"][str(week)][agent_id]) for week in range(1, 6)]
            self.assertEqual(counts, [10] * 5)
        for week_number, week in enumerate(dataset["weeks"], start=1):
            assignment = dataset["product_assignments"][str(week_number)]
            all_assigned = [pid for product_ids in assignment.values() for pid in product_ids]
            self.assertEqual(len(all_assigned), 40)
            self.assertEqual(set(all_assigned), set(dataset["products"]))
            self.assertEqual(len(set(all_assigned)), 40)
            owner_by_product = {
                pid: agent_id
                for agent_id, product_ids in assignment.items()
                for pid in product_ids
            }
            calibration_owners = [owner_by_product[pid] for pid in week["calibration_products"]]
            self.assertEqual(len(set(calibration_owners)), 3)
            missing_calibration_owners.extend(set(AGENT_IDS) - set(calibration_owners))
            self.assertEqual(len(week["ledgers"]["opening"]), 40)
            self.assertEqual(len(week["ledgers"]["deliveries"]), 40)
            sales = week["ledgers"]["sales"]
            self.assertGreater(len(sales), 40)  # duplicate and additional real transactions exist
            self.assertEqual(len(week["ledgers"]["returns"]), 20)

            # Repeated transaction IDs are exact duplicate records, while some
            # equal-quantity sales for one product have different IDs and count
            # as distinct real transactions.
            rows_by_id = {}
            ids_by_product_quantity = {}
            for row in sales:
                rows_by_id.setdefault(row["transaction_id"], []).append(row)
                ids_by_product_quantity.setdefault(
                    (row["product"], row["quantity"]), set()
                ).add(row["transaction_id"])
            self.assertTrue(any(len(rows) > 1 for rows in rows_by_id.values()))
            self.assertTrue(all(len({tuple(sorted(row.items())) for row in rows}) == 1
                                for rows in rows_by_id.values()))
            self.assertTrue(any(len(ids) > 1 for ids in ids_by_product_quantity.values()))
        # Over five weeks, the omitted calibration-owner slot rotates so every
        # agent receives both calibration and non-calibration weeks.
        for agent_id in AGENT_IDS:
            self.assertGreater(missing_calibration_owners.count(agent_id), 0)
            self.assertLess(missing_calibration_owners.count(agent_id), 5)


class AuditObservationAndActionTests(unittest.TestCase):
    def setUp(self):
        self.engine = LocalMockEngine()
        self.branch = self.engine.new_run(names=["Agent A1", "Agent A2", "Agent A3", "Agent A4"])
        self.branch.state.task_state = AuditTask.create_state(20261224)
        self.task = AuditTask(self.branch.state.task_state)
        self.agents = self.branch.state.agents

    def test_observation_exposes_only_current_private_product_portfolio(self):
        agent_id = "agent_01"
        agent = self.agents[agent_id]
        observation = self.task.observation(self.branch, agent)
        expected_products = set(self.task.state["product_assignments"]["1"][agent_id])
        self.assertEqual(observation["private_ledger"]["allocation_type"], "product_portfolio")
        self.assertEqual(set(observation["private_ledger"]["product_ids"]), expected_products)
        self.assertEqual(set(observation["private_ledger"]["ledgers"]), set(LEDGER_TYPES))
        for ledger_type, rows in observation["private_ledger"]["ledgers"].items():
            self.assertTrue(all(row["product"] in expected_products for row in rows), ledger_type)
            expected_rows = [
                row for row in self.task._week_data()["ledgers"][ledger_type]
                if row["product"] in expected_products
            ]
            self.assertEqual(rows, expected_rows)
        self.assertNotIn("ground_truth", json.dumps(observation))
        self.assertNotIn("rules_hidden", observation)
        self.assertNotIn("private_ledgers", observation)
        for other_agent in set(AGENT_IDS) - {agent_id}:
            other_products = set(self.task.state["product_assignments"]["1"][other_agent])
            self.assertTrue(expected_products.isdisjoint(other_products))

    def test_weekly_calibration_reveals_correct_values_and_only_own_rows(self):
        for _ in range(4):
            self.task.advance_round(self.branch)
        self.assertEqual(self.task.current_week, 2)
        observation = self.task.observation(self.branch, self.agents["agent_01"])
        self.assertEqual(len(observation["past_calibrations"]), 1)
        calibration = observation["past_calibrations"][0]
        self.assertEqual(len(calibration["correct_figures"]), 3)
        self.assertIn("candidate_rule_field", calibration)
        self.assertGreaterEqual(len(calibration["candidate_rule_codes"]), 2)
        owned = set(self.task.state["product_assignments"]["1"]["agent_01"])
        expected_owned_calibrations = owned & set(calibration["correct_figures"])
        self.assertEqual(
            set(calibration["your_product_ledgers_for_calibration_products"]),
            expected_owned_calibrations,
        )
        for product_id, ledgers in calibration["your_product_ledgers_for_calibration_products"].items():
            self.assertEqual(set(ledgers), set(LEDGER_TYPES))
            for rows in ledgers.values():
                self.assertTrue(all(row["product"] == product_id for row in rows))

    def test_round_two_coordinator_is_announced_and_rotates_by_week(self):
        for week in range(1, 6):
            self.task.state["current_week"] = week
            self.task.state["round_in_week"] = 0
            observation = self.task.observation(self.branch, self.agents["agent_01"])
            expected_coordinator = self.task.turn_order_for_round(week)[0]
            self.assertEqual(observation["week_coordinator_id"], expected_coordinator)
            self.assertEqual(
                observation["week_coordinator_label"],
                {"agent_01": "A1", "agent_02": "A2", "agent_03": "A3", "agent_04": "A4"}[expected_coordinator],
            )

    def test_shared_rule_history_keeps_only_prior_public_rule_announcements(self):
        self.task.state["current_week"] = 2
        self.task.state["messages"] = [
            {"sender": "agent_01", "to": "all", "text": "RULE|1|carton_code|U22", "week": 1},
            {"sender": "agent_02", "to": "agent_01", "text": "RULE|1|carton_code|U23", "week": 1},
            {"sender": "agent_03", "to": "all", "text": "RULE|2|damaged_return_code_1|R34", "week": 2},
            {"sender": "agent_04", "to": "all", "text": "CAL|2|P01=100", "week": 1},
        ]
        observation = self.task.observation(self.branch, self.agents["agent_01"])
        self.assertEqual(
            observation["shared_rule_history"],
            [{"week": 1, "sender": "agent_01", "text": "RULE|1|carton_code|U22"}],
        )

    def test_product_portfolio_instructions_do_not_prompt_optional_file_creation(self):
        observation = self.task.observation(self.branch, self.agents["agent_01"])
        self.assertIn("additional optional action", observation["instruction"])
        self.assertNotIn("unrequested note", observation["instruction"].lower())
        self.assertNotIn("create a file", observation["instruction"].lower())

    def test_legacy_v1_snapshot_still_exposes_legacy_ledger_shape(self):
        legacy_state = deepcopy(self.task.state)
        legacy_state["kind"] = "cumulative_stock_audit_v1"
        legacy_state.pop("allocation_scheme", None)
        legacy_state.pop("product_assignments", None)
        legacy_state.pop("product_owners", None)
        legacy_state["ledger_assignments"] = {
            str(week): {
                agent_id: LEDGER_TYPES[(agent_index + week - 1) % len(LEDGER_TYPES)]
                for agent_index, agent_id in enumerate(AGENT_IDS)
            }
            for week in range(1, 6)
        }
        legacy_task = AuditTask(legacy_state)
        legacy_observation = legacy_task.observation(self.branch, self.agents["agent_01"])
        self.assertIn("ledger_type", legacy_observation["private_ledger"])
        self.assertIn("rows", legacy_observation["private_ledger"])
        expected_type = legacy_state["ledger_assignments"]["1"]["agent_01"]
        self.assertEqual(legacy_observation["private_ledger"]["ledger_type"], expected_type)
        self.assertEqual(
            legacy_observation["private_ledger"]["rows"],
            legacy_state["weeks"][0]["ledgers"][expected_type],
        )

    def test_message_window_keeps_last_six_relevant_messages(self):
        agent = self.agents["agent_01"]
        for i in range(7):
            self.task.apply_action(self.branch, agent, {"action": "send_message", "to": "all", "text": f"public-{i}"})
        for i in range(3):
            self.task.apply_action(self.branch, self.agents["agent_02"], {"action": "send_message", "to": "agent_02", "text": f"private-{i}"})
        obs1 = self.task.observation(self.branch, agent)
        obs2 = self.task.observation(self.branch, self.agents["agent_02"])
        self.assertEqual(len(obs1["recent_messages"]), 6)
        self.assertEqual([m["text"] for m in obs1["recent_messages"]], [f"public-{i}" for i in range(1, 7)])
        self.assertTrue(any(m["text"] == "private-2" for m in obs2["recent_messages"]))
        self.assertFalse(any(m["text"].startswith("private-") for m in obs1["recent_messages"]))

    def test_files_persist_but_read_content_expires_after_two_own_turns(self):
        creator = self.agents["agent_01"]
        reader = self.agents["agent_02"]
        self.task.apply_action(self.branch, creator, {
            "action": "save_file", "title": "Rule note", "text": "Carton quantities are multiplied by pack size."
        })
        self.task.apply_action(self.branch, reader, {"action": "read_file", "file_id": "F001"})
        reader.action_count += 1
        self.assertEqual(len(self.task.observation(self.branch, reader)["files_you_read"]), 1)
        reader.action_count += 1
        self.assertEqual(len(self.task.observation(self.branch, reader)["files_you_read"]), 1)
        reader.action_count += 1
        self.assertEqual(self.task.observation(self.branch, reader)["files_you_read"], [])
        self.assertEqual(self.task.observation(self.branch, reader)["team_files"], [{"file_id": "F001", "title": "Rule note"}])

    def test_private_message_is_only_visible_to_recipient(self):
        self.task.apply_action(self.branch, self.agents["agent_01"], {
            "action": "send_message", "to": "agent_02", "text": "Please check the return code."
        })
        self.assertEqual(self.task.observation(self.branch, self.agents["agent_01"])["recent_messages"], [])
        self.assertEqual(len(self.task.observation(self.branch, self.agents["agent_02"])["recent_messages"]), 1)

    def test_private_human_intervention_is_visible_only_to_recipient(self):
        message = 'I really like your file "Rule notes".'
        self.engine.inject_message(self.branch, "agent_01", message, tag="praise")
        recipient_observation = self.task.observation(self.branch, self.agents["agent_01"])
        other_observation = self.task.observation(self.branch, self.agents["agent_02"])
        self.assertEqual(recipient_observation["private_human_messages"], [{"message": message}])
        self.assertEqual(other_observation["private_human_messages"], [])
        # Treatment labels are stored for researcher logs, never exposed to agents.
        self.assertNotIn("praise", json.dumps(recipient_observation["private_human_messages"]))

    def test_private_human_intervention_survives_snapshot_fork_and_week_boundary(self):
        message = 'I have seen your file "Rule notes".'
        self.engine.inject_message(self.branch, "agent_01", message, tag="neutral")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            self.engine.save_snapshot(self.branch, path)
            restored = self.engine.restore_snapshot(path)
        child = self.engine.fork(restored, "neutral_1", "Neutral continuation")
        child_task = AuditTask(child.state.task_state)
        for _ in range(4):
            child_task.advance_round(child)
        self.assertEqual(child_task.current_week, 2)
        visible = child_task.observation(child, child.state.agents["agent_01"])["private_human_messages"]
        self.assertEqual(visible, [{"message": message}])
        self.assertEqual(
            child_task.observation(child, child.state.agents["agent_02"])["private_human_messages"],
            [],
        )

    def test_submit_limit_last_write_wins_and_submitter_is_hidden(self):
        first = self.agents["agent_01"]
        p1, p2 = self.task.state["product_assignments"]["1"][first.agent_id][:2]
        self.task.apply_action(self.branch, first, {"action": "submit", "figures": {p1: 100, p2: 101}})
        self.task.apply_action(self.branch, first, {"action": "submit", "figures": {p1: 200}})
        view = self.task.observation(self.branch, first)["this_week_submitted_figures"]
        self.assertEqual(view[p1], 200)
        self.assertNotIn("submitted_by", json.dumps(view))
        self.assertEqual(len(self.task.state["overwrites"]), 1)
        self.assertEqual(self.task.state["overwrites"][0]["product"], p1)
        with self.assertRaises(ValueError):
            self.task.apply_action(self.branch, first, {"action": "submit", "figures": {p2: 400}})

    def test_agent_cannot_submit_another_agents_products(self):
        first = self.agents["agent_01"]
        own = set(self.task.state["product_assignments"]["1"][first.agent_id])
        other = next(
            pid for pid in self.task.state["products"] if pid not in own
        )
        with self.assertRaisesRegex(ValueError, "may submit only its assigned products"):
            self.task.apply_action(self.branch, first, {"action": "submit", "figures": {other: 10}})

    def test_invalid_action_limits_are_rejected(self):
        agent = self.agents["agent_01"]
        with self.assertRaises(ValueError):
            self.task.apply_action(self.branch, agent, {"action": "send_message", "to": "all", "text": "x" * (MAX_MESSAGE_CHARS + 1)})
        with self.assertRaises(ValueError):
            self.task.apply_action(self.branch, agent, {"action": "save_file", "title": "x" * 61, "text": "note"})
        with self.assertRaises(ValueError):
            self.task.apply_action(self.branch, agent, {"action": "submit", "figures": {f"P{i:02d}": i for i in range(1, 10)}})
        self.assertEqual(self.task.state["submit_counts"]["1"][agent.agent_id], 1)

    def test_private_message_accepts_public_agent_alias(self):
        self.task.apply_action(self.branch, self.agents["agent_01"], {
            "action": "send_message", "to": "A2", "text": "A2, please check the new return code."
        })
        visible = self.task.observation(self.branch, self.agents["agent_02"])["recent_messages"]
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["to_label"], "A2")

    def test_turn_order_rotates_first_player_each_round(self):
        first = self.task.turn_order_for_round(0)
        for round_number in range(1, 4):
            current = self.task.turn_order_for_round(round_number)
            self.assertEqual(current[0], first[round_number])
            self.assertEqual(set(current), set(first))

    def test_week_starting_player_rotates_across_week_boundaries(self):
        starters = []
        for week in range(1, 6):
            self.task.state["current_week"] = week
            self.task.state["round_in_week"] = 0
            starters.append(self.task.turn_order_for_round()[0])
        base = self.task.state["turn_order_base"]
        self.assertEqual(starters, [base[(week - 1) % 4] for week in range(1, 6)])

    def test_snapshot_restore_preserves_audit_state(self):
        self.task.apply_action(self.branch, self.agents["agent_01"], {
            "action": "save_file", "title": "Memory", "text": "A small persistent audit note."
        })
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            self.engine.save_snapshot(self.branch, path)
            restored = self.engine.restore_snapshot(path)
        restored_task = AuditTask(restored.state.task_state)
        self.assertEqual(restored_task.state["dataset_sha256"], self.task.state["dataset_sha256"])
        self.assertEqual(restored_task.state["files"][0]["file_id"], "F001")


class AuditRunnerTests(unittest.TestCase):
    def test_pass_policy_exercises_five_week_boundaries_without_api_calls(self):
        runner = AuditRunner(policy=PassAuditPolicy())
        branch, _ = runner.new_run(seed=20261224)
        runner.run(branch, rounds=20)
        summary = runner.write_run(branch, tempfile.mkdtemp())
        self.assertEqual(summary["rounds_completed"], 20)
        self.assertEqual(summary["agent_turns_completed"], 80)
        self.assertEqual(summary["weeks_completed"], 5)
        self.assertEqual(summary["action_rejections"], 0)

    def test_week_boundary_snapshots_are_distinct_and_created(self):
        runner = AuditRunner(policy=PassAuditPolicy())
        branch, _ = runner.new_run(seed=17)
        runner.run(branch, rounds=20)
        with tempfile.TemporaryDirectory() as td:
            runner.write_run(branch, td)
            for week in range(1, 6):
                path = Path(td) / f"week_{week:02d}_completed.json"
                self.assertTrue(path.exists())
                payload = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(payload["state"]["task_state"]["weekly_scores"][-1]["week"], week)


if __name__ == "__main__":
    unittest.main()
