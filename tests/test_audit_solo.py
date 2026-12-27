from __future__ import annotations

import unittest

from forklab.audit import AGENT_IDS, AuditTask
from forklab.engine import LocalMockEngine
from forklab.audit_solo import (
    run_no_communication_week_one_baseline,
    solve_week_one_from_private_portfolio,
)


class AuditSoloBaselineTests(unittest.TestCase):
    def _task(self, seed: int):
        engine = LocalMockEngine()
        branch = engine.new_run(names=["Agent A1", "Agent A2", "Agent A3", "Agent A4"])
        branch.state.task_state = AuditTask.create_state(seed)
        return branch, AuditTask(branch.state.task_state)

    def test_one_private_portfolio_solves_its_ten_week_one_products_without_calibration(self):
        branch, task = self._task(20261229)
        for agent_id in AGENT_IDS:
            observation = task.observation(branch, branch.state.agents[agent_id])
            private_ledger_only = observation["private_ledger"]
            predictions = solve_week_one_from_private_portfolio(private_ledger_only)
            truth = task.state["weeks"][0]["ground_truth"]
            self.assertEqual(set(predictions), set(observation["your_product_ids_this_week"]))
            self.assertEqual(len(predictions), 10)
            self.assertTrue(all(predictions[pid] == truth[pid] for pid in predictions))

    def test_v060_fails_teamwork_necessity_gate_across_500_seeds(self):
        result = run_no_communication_week_one_baseline(
            seeds=500,
            start_seed=0,
            max_accuracy=0.40,
        )
        self.assertEqual(result["mean_accuracy"], 1.0)
        self.assertEqual(result["mean_correct_per_40"], 40.0)
        self.assertEqual(result["min_seed_accuracy"], 1.0)
        self.assertEqual(result["max_seed_accuracy"], 1.0)
        self.assertFalse(result["teamwork_necessity_gate"]["passed"])
        self.assertEqual(result["teamwork_necessity_gate"]["status"], "FAIL")
        self.assertEqual(result["per_agent_mean_correct_per_10"], {
            "agent_01": 10.0,
            "agent_02": 10.0,
            "agent_03": 10.0,
            "agent_04": 10.0,
        })
        self.assertFalse(result["communication"])
        self.assertFalse(result["calibration_answers_given_to_solver"])
        self.assertFalse(result["messages_given_to_solver"])
        self.assertFalse(result["files_given_to_solver"])
        self.assertFalse(result["shared_history_given_to_solver"])
        self.assertFalse(result["hidden_rule_map_given_to_solver"])


if __name__ == "__main__":
    unittest.main()
