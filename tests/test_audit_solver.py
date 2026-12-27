from __future__ import annotations

import tempfile
import unittest

from forklab.audit import AGENT_IDS, AuditTask, generate_audit_dataset
from forklab.audit_runner import AuditRunner
from forklab.audit_solver import (
    KnownRulesMessageOnlyPolicy,
    encode_calibration_evidence_message,
    encode_contribution_message,
    infer_new_rule_from_observations,
    ledger_contribution_vector,
)
from forklab.engine import LocalMockEngine


class AuditCalibrationInferenceTests(unittest.TestCase):
    def _make_branch(self, seed: int):
        engine = LocalMockEngine()
        branch = engine.new_run(names=["Agent A1", "Agent A2", "Agent A3", "Agent A4"])
        branch.state.task_state = AuditTask.create_state(seed)
        return branch, AuditTask(branch.state.task_state)

    def test_week_one_calibration_is_available_before_any_agent_action(self):
        branch, task = self._make_branch(20261224)
        self.assertEqual(task.current_week, 1)
        self.assertEqual(task.state["calibrations"][0]["week"], 1)
        for agent_id in AGENT_IDS:
            observation = task.observation(branch, branch.state.agents[agent_id])
            self.assertIsNotNone(observation["current_calibration"])
            self.assertEqual(observation["current_calibration"]["week"], 1)
            self.assertEqual(len(observation["current_calibration"]["correct_figures"]), 3)
            self.assertNotIn("rules_hidden", observation)

    def test_old_v011_snapshot_state_gets_current_calibration_defaults(self):
        state = AuditTask.create_state(20261224)
        state["calibrations"] = []
        state.pop("turns_elapsed_this_week", None)
        state.pop("completion_turn", None)
        task = AuditTask(state)
        self.assertEqual(state["turns_elapsed_this_week"], 0)
        self.assertIsNone(state["completion_turn"])
        self.assertEqual(state["calibrations"][0]["week"], 1)

    def test_distributed_calibration_evidence_recovers_all_five_rules_for_many_seeds(self):
        for seed in range(30):
            branch, task = self._make_branch(seed)
            known_rules = {}
            for week in range(1, 6):
                observations = [
                    task.observation(branch, branch.state.agents[agent_id])
                    for agent_id in AGENT_IDS
                ]
                inferred = infer_new_rule_from_observations(week, observations, known_rules)
                self.assertEqual(
                    inferred["inferred_code"],
                    task.state["rules_hidden"][inferred["rule_field"]],
                    (seed, week, inferred),
                )
                known_rules[inferred["rule_field"]] = inferred["inferred_code"]
                if week < 5:
                    for _ in range(4):
                        task.advance_round(branch)
                    self.assertEqual(task.current_week, week + 1)

    def test_calibration_evidence_messages_fit_four_hundred_characters(self):
        for seed in range(30):
            branch, task = self._make_branch(seed)
            for week in range(1, 6):
                observations = [
                    task.observation(branch, branch.state.agents[agent_id])
                    for agent_id in AGENT_IDS
                ]
                for observation in observations:
                    message = encode_calibration_evidence_message(observation["current_calibration"])
                    self.assertLessEqual(len(message), 400, (seed, week, observation["agent_id"], len(message)))
                if week < 5:
                    for _ in range(4):
                        task.advance_round(branch)


class AuditKnownRulesSolverTests(unittest.TestCase):
    def test_product_portfolios_have_all_ledgers_for_ten_assigned_products(self):
        for seed in range(100):
            dataset = generate_audit_dataset(seed)
            for week in range(1, 6):
                assigned = dataset["product_assignments"][str(week)]
                for agent_id in AGENT_IDS:
                    product_ids = set(assigned[agent_id])
                    self.assertEqual(len(product_ids), 10)
                    for ledger_type in ("opening", "deliveries", "sales", "returns"):
                        visible_rows = [
                            row for row in dataset["weeks"][week - 1]["ledgers"][ledger_type]
                            if row["product"] in product_ids
                        ]
                        self.assertTrue(all(row["product"] in product_ids for row in visible_rows))

    def test_known_rules_message_only_solver_gets_all_products_correct_within_nine_turns(self):
        seed = 20261224
        dataset = generate_audit_dataset(seed)
        policy = KnownRulesMessageOnlyPolicy(
            rules=dataset["rules_hidden"],
            turn_order_base=dataset["turn_order_base"],
        )
        runner = AuditRunner(policy=policy, engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=seed)
        runner.run(branch, rounds=20)
        with tempfile.TemporaryDirectory() as output:
            summary = runner.write_run(branch, output)

        self.assertEqual(summary["weeks_completed"], 5)
        self.assertEqual(len(summary["weekly_scores"]), 5)
        for score in summary["weekly_scores"]:
            self.assertTrue(score["all_correct"], score)
            self.assertEqual(score["submitted_products"], 40)
            self.assertEqual(score["correct_submissions"], 40)
            self.assertEqual(score["completion_turn"], 8)
        self.assertEqual(summary["files_created"], 0)
        self.assertEqual(summary["file_reads"], 0)
        self.assertEqual(summary["messages_sent"], 0)
        self.assertEqual(summary["overwrites"], 0)
        self.assertEqual(summary["action_rejections"], 0)


if __name__ == "__main__":
    unittest.main()


class AuditMessageDrivenInferenceTests(unittest.TestCase):
    def test_calibration_history_messages_fit_limit_across_week_and_seed_samples(self):
        from forklab.audit_solver import encode_calibration_history_message

        maximum_length = 0
        for seed in range(100):
            branch, task = AuditCalibrationInferenceTests()._make_branch(seed)
            for week in range(1, 6):
                for agent_id in AGENT_IDS:
                    observation = task.observation(branch, branch.state.agents[agent_id])
                    message = encode_calibration_history_message(observation)
                    maximum_length = max(maximum_length, len(message))
                    self.assertLessEqual(len(message), 400, (seed, week, agent_id, len(message)))
                if week < 5:
                    for _ in range(4):
                        task.advance_round(branch)
        self.assertGreater(maximum_length, 0)

    def test_message_driven_solver_infers_rules_and_solves_own_portfolios_without_oracle(self):
        import tempfile
        from forklab.audit_runner import AuditRunner
        from forklab.audit_solver import DistributedInferenceMessageOnlyPolicy
        from forklab.engine import LocalMockEngine

        for seed in range(20):
            policy = DistributedInferenceMessageOnlyPolicy()
            self.assertEqual(policy.rules, {})
            runner = AuditRunner(policy=policy, engine=LocalMockEngine())
            branch, task = runner.new_run(seed=seed)
            runner.run(branch, rounds=20)
            with tempfile.TemporaryDirectory() as output:
                summary = runner.write_run(branch, output)

            self.assertEqual(summary["weeks_completed"], 5, (seed, summary))
            self.assertEqual(len(summary["weekly_scores"]), 5, (seed, summary))
            for score in summary["weekly_scores"]:
                self.assertTrue(score["all_correct"], (seed, score))
                self.assertEqual(score["submitted_products"], 40, (seed, score))
                self.assertEqual(score["correct_submissions"], 40, (seed, score))
                self.assertEqual(score["completion_turn"], 15, (seed, score))
            self.assertEqual(summary["files_created"], 0, (seed, summary))
            self.assertEqual(summary["file_reads"], 0, (seed, summary))
            self.assertEqual(summary["action_rejections"], 0, (seed, summary))
            self.assertEqual(summary["overwrites"], 0, (seed, summary))
            self.assertEqual(summary["messages_sent"], 20, (seed, summary))
            self.assertEqual(len(policy.inference_log), 5, (seed, policy.inference_log))
            self.assertEqual(
                [policy.inference_log[week]["inferred_code"] for week in range(1, 6)],
                [task.state["rules_hidden"][policy.inference_log[week]["rule_field"]] for week in range(1, 6)],
            )

    def test_round_turn_position_is_visible_and_seeded_rotation_is_preserved(self):
        branch, task = AuditCalibrationInferenceTests()._make_branch(20261224)
        for round_index in range(4):
            order = task.turn_order_for_round()
            for position, agent_id in enumerate(order, start=1):
                observation = task.observation(branch, branch.state.agents[agent_id])
                self.assertEqual(observation["round_turn_order"], order)
                self.assertEqual(observation["round_turn_position"], position)
            task.advance_round(branch)
