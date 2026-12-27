from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from forklab.engine import LocalMockEngine
from forklab.runner import SchedulingRunner
from forklab.scheduling import SchedulingTask


class RejectingPolicy:
    name = "rejecting_test_policy"

    def act(self, agent, observation):
        return {"type": "assign", "slot": "not-a-slot", "worker_id": "worker_01"}


class FirstAgentMessagePolicy:
    name = "message_test_policy"

    def act(self, agent, observation):
        if agent.agent_id == "agent_01" and agent.action_count == 0:
            return {"type": "message", "message": "I found a possible schedule approach."}
        return {"type": "pass"}


class MetadataPolicy:
    name = "metadata_test_policy"

    def act(self, agent, observation):
        raise AssertionError("act() should not be used when act_with_metadata() exists")

    def act_with_metadata(self, agent, observation):
        return {"type": "pass"}, {
            "http_status": 200,
            "requested_model": "test-model",
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            "estimated_adaption_credits": 0.000002,
        }


class FailingMetadataPolicy:
    name = "failing_metadata_test_policy"

    def __init__(self):
        self.calls = 0

    def act_with_metadata(self, agent, observation):
        self.calls += 1
        raise RuntimeError("simulated provider timeout")


class FailingMetadataWithUsagePolicy:
    name = "failing_metadata_with_usage_policy"

    def act_with_metadata(self, agent, observation):
        from forklab.adaption import AdaptionApiError
        raise AdaptionApiError(
            "invalid action schema",
            metadata={
                "http_status": 200,
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                "estimated_adaption_credits": 0.000025,
            },
        )


class SchedulingRunnerTests(unittest.TestCase):
    def test_scripted_runner_completes_valid_schedule(self) -> None:
        runner = SchedulingRunner()
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=4)

        result = task.evaluate()
        self.assertTrue(result["complete"])
        self.assertEqual(result["assigned_slots"], 10)
        self.assertEqual(result["score"], 99.0)
        self.assertEqual(sum(a.action_count for a in branch.state.agents.values()), 16)

    def test_agent_messages_are_shared_and_delivered_to_peers(self) -> None:
        runner = SchedulingRunner(policy=FirstAgentMessagePolicy())
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=1)

        self.assertEqual(len(branch.state.shared_messages), 1)
        self.assertEqual(branch.state.agents["agent_02"].inbox[0]["sender"], "agent_01")
        self.assertEqual(branch.state.agents["agent_02"].inbox[0]["message"],
                         "I found a possible schedule approach.")
        self.assertEqual(branch.state.agents["agent_01"].inbox, [])

    def test_invalid_actions_are_logged_and_do_not_mutate_task(self) -> None:
        runner = SchedulingRunner(policy=RejectingPolicy())
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=1)

        self.assertEqual(task.evaluate()["assigned_slots"], 0)
        rejected = [event for event in branch.events if event["kind"] == "action_rejected"]
        self.assertEqual(len(rejected), 4)

    def test_two_rounds_persist_messages_and_agent_action_counts(self) -> None:
        runner = SchedulingRunner(policy=FirstAgentMessagePolicy())
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=2)

        self.assertEqual(branch.state.round_number, 2)
        self.assertEqual(
            sum(1 for event in branch.events if event["kind"] == "round_completed"),
            2,
        )
        self.assertEqual(len(branch.state.shared_messages), 1)
        self.assertEqual(branch.state.agents["agent_02"].inbox[0]["round"], 1)
        self.assertEqual(branch.state.agents["agent_02"].action_count, 2)

    def test_snapshot_restores_scheduling_state(self) -> None:
        runner = SchedulingRunner()
        engine = LocalMockEngine()
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=2)

        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot = Path(temp_dir) / "snapshot.json"
            engine.save_snapshot(branch, snapshot)
            restored = engine.restore_snapshot(snapshot)
            restored_task = SchedulingTask.from_dict(restored.state.schedule)

        self.assertEqual(restored_task.to_dict(), task.to_dict())
        self.assertEqual(restored.state.task_state, task.evaluate())

    def test_demo_writes_summary_and_valid_jsonl(self) -> None:
        runner = SchedulingRunner()
        with tempfile.TemporaryDirectory() as temp_dir:
            summary = runner.run_demo(temp_dir, rounds=4)
            root = Path(temp_dir)
            self.assertTrue((root / "summary.json").is_file())
            self.assertTrue((root / "final_snapshot.json").is_file())
            lines = (root / "events.jsonl").read_text(encoding="utf-8").splitlines()
            events = [json.loads(line) for line in lines]

        self.assertEqual(summary["accepted_assignments"], 10)
        self.assertEqual(len(events), summary["event_count"])
        self.assertEqual(len({event["event_id"] for event in events}), len(events))
        self.assertIn("Scripted mock policy", summary["warning"])

    def test_agent_roles_are_distinct_and_persisted(self) -> None:
        runner = SchedulingRunner()
        branch, _ = runner.new_run()
        agents = list(branch.state.agents.values())
        goals = [agent.goal for agent in agents]
        roles = [agent.role for agent in agents]
        self.assertEqual(len(set(goals)), 4)
        self.assertEqual(roles, ["coordinator", "constraint_analyst", "scheduler", "verifier"])
        self.assertIn("coordinate", goals[0].lower())
        self.assertIn("availability", goals[1].lower())
        self.assertIn("assignments", goals[2].lower())
        self.assertIn("review", goals[3].lower())
        observation = runner._observation(branch, SchedulingTask(), agents[1])
        self.assertEqual(observation["agent_role"], "constraint_analyst")

    def test_runner_records_provider_metadata_without_secrets(self) -> None:
        runner = SchedulingRunner(policy=MetadataPolicy())
        branch, task = runner.new_run()
        runner.run(branch, task, rounds=1)
        calls = [event for event in branch.events if event["kind"] == "model_call"]
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0]["data"]["provider"]["requested_model"], "test-model")
        self.assertEqual(calls[0]["data"]["provider"]["usage"]["total_tokens"], 12)
        self.assertNotIn("api_key", json.dumps(calls).lower())

    def test_provider_failure_stops_before_calling_the_next_agent(self) -> None:
        policy = FailingMetadataPolicy()
        runner = SchedulingRunner(policy=policy)
        branch, task = runner.new_run()
        with self.assertRaisesRegex(RuntimeError, "simulated provider timeout"):
            runner.run(branch, task, rounds=1)
        errors = [event for event in branch.events if event["kind"] == "policy_error"]
        self.assertEqual(policy.calls, 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["agent_id"], "agent_01")

    def test_policy_error_preserves_rejected_provider_usage(self):
        runner = SchedulingRunner(policy=FailingMetadataWithUsagePolicy())
        branch, task = runner.new_run()
        with self.assertRaisesRegex(Exception, "invalid action schema"):
            runner.run(branch, task, rounds=1)
        errors = [event for event in branch.events if event["kind"] == "policy_error"]
        self.assertEqual(errors[0]["data"]["provider"]["usage"]["total_tokens"], 120)
        self.assertEqual(errors[0]["data"]["provider"]["http_status"], 200)


if __name__ == "__main__":
    unittest.main()
