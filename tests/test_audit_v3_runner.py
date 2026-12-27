"""M2 tests for the simultaneous v3 runner core."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import (
    AuditV3Runner,
    PassV3Policy,
    ReferenceV3Policy,
)
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}


class ScriptedPolicy:
    name = "scripted_v3_test_policy"

    def __init__(self, actions_by_round):
        self.actions_by_round = actions_by_round
        self.observations = []

    def act(self, agent_id, observation):
        self.observations.append((agent_id, copy.deepcopy(observation)))
        key = (observation["week"], observation["round_in_week"])
        return copy.deepcopy(self.actions_by_round[key][agent_id])


class CallbackPolicy:
    name = "callback_v3_test_policy"

    def __init__(self, callback):
        self.callback = callback

    def act(self, agent_id, observation):
        return self.callback(agent_id, observation)


class SimultaneousRoundTests(unittest.TestCase):
    def test_observations_frozen_before_actions_and_same_round_invisible(self):
        actions = {
            (1, 1): {
                "A1": {"action": "send_message", "to": "all", "text": "round-one"},
                "A2": {"action": "save_file", "title": "note", "text": "body"},
                "A3": {"action": "read_file", "file_id": "F001"},
                "A4": PASS,
            },
            (1, 2): {"A1": PASS, "A2": PASS,
                     "A3": {"action": "read_file", "file_id": "F001"},
                     "A4": PASS},
            (1, 3): {a: PASS for a in v3.AGENTS},
        }
        policy = ScriptedPolicy(actions)
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=31, run_id="v3run-freeze")
        runner.run(branch, rounds=3)
        self.assertEqual(len(policy.observations), 12)
        for agent_id, observation in policy.observations:
            self.assertIn(agent_id, v3.AGENTS)
            self.assertEqual(state_bridge.forbidden_observation_findings(observation), [])

        round1 = {agent_id: obs for agent_id, obs in policy.observations
                  if (obs["week"], obs["round_in_week"]) == (1, 1)}
        self.assertEqual(set(round1), set(v3.AGENTS))
        for obs in round1.values():
            self.assertEqual(obs["messages"], [])
            self.assertEqual(obs["files"], [])
            self.assertEqual(obs["file_contents"], [])
        # A3 cannot see the file created earlier in the same round.
        round2 = {agent_id: obs for agent_id, obs in policy.observations
                  if (obs["week"], obs["round_in_week"]) == (1, 2)}
        self.assertEqual(round2["A3"]["your_last_action_result"],
                         "invalid: no such file")
        self.assertEqual([m["text"] for m in round2["A1"]["messages"]],
                         ["round-one"])
        self.assertEqual(len(round2["A1"]["files"]), 1)
        self.assertEqual(round2["A1"]["file_contents"], [])
        self.assertEqual(round2["A2"]["file_contents"][0]["text"], "body")
        round3 = {agent_id: obs for agent_id, obs in policy.observations
                  if (obs["week"], obs["round_in_week"]) == (1, 3)}
        self.assertEqual(round3["A3"]["file_contents"][0]["text"], "body")
        self.assertEqual(round3["A1"]["file_contents"], [])

        environment = state_bridge.environment_from_branch(branch)
        results = [entry["result"] for entry in environment.log[:4]]
        self.assertEqual(results.count("ok"), 3)
        self.assertEqual(sum(r.startswith("invalid:") for r in results), 1)

    def test_action_dict_order_does_not_change_task_result(self):
        seed = 32
        actions = {
            "A1": {"action": "send_message", "to": "all", "text": "hello"},
            "A2": {"action": "save_file", "title": "t", "text": "body"},
            "A3": {"action": "read_file", "file_id": "F001"},
            "A4": {"action": "send_message", "to": "A2", "text": "direct"},
        }
        first, second = v3.AuditV3(seed), v3.AuditV3(seed)
        first.step(copy.deepcopy(actions))
        reversed_actions = {key: actions[key] for key in reversed(list(actions))}
        second.step(reversed_actions)
        self.assertEqual(state_bridge.serialize_environment(first),
                         state_bridge.serialize_environment(second))

    def test_six_rounds_per_week_and_thirty_rounds_total(self):
        runner = AuditV3Runner(policy=PassV3Policy())
        branch, _ = runner.new_run(seed=33, run_id="v3run-six")
        runner.run(branch, rounds=v3.ROUNDS)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (2, 0))
        self.assertEqual(len(environment.scores), 1)
        self.assertEqual(state_bridge.global_round(environment), 6)

        runner.run(branch)
        environment = state_bridge.environment_from_branch(branch)
        self.assertTrue(environment.done)
        self.assertEqual((environment.week, environment.round), (6, 0))
        self.assertEqual(len(environment.scores), v3.WEEKS)
        self.assertEqual(branch.state.round_number, 30)
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, 30)
        rounded = [event for event in branch.events
                   if event["kind"] == "round_completed"]
        self.assertEqual(len(rounded), 30)
        self.assertEqual([event["global_round"] for event in rounded],
                         list(range(1, 31)))
        self.assertEqual(sum(event["kind"] == "week_completed"
                             for event in branch.events), v3.WEEKS)
        event_ids = [event["event_id"] for event in branch.events]
        self.assertEqual(event_ids, list(range(1, len(event_ids) + 1)))

    def test_invalid_action_nonfatal_and_other_agents_continue(self):
        actions = {
            (1, 1): {
                "A1": {"action": "send_message", "to": "all", "text": "x" * 401},
                "A2": {"action": "send_message", "to": "all", "text": "valid"},
                "A3": {"action": "save_file", "title": "note", "text": "body"},
                "A4": PASS,
            }
        }
        policy = ScriptedPolicy(actions)
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=34, run_id="v3run-invalid")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual([message["text"] for message in environment.messages],
                         ["valid"])
        self.assertEqual(len(environment.files), 1)
        self.assertEqual(environment.last_result["A1"][:8], "invalid:")
        for agent_id in v3.AGENTS:
            self.assertEqual(
                environment.last_result[agent_id] == "ok", agent_id != "A1")
        for agent in branch.state.agents.values():
            self.assertEqual(agent.action_count, 1)
        self.assertEqual(
            sum(event["kind"] == "action_rejected" for event in branch.events), 1)
        self.assertEqual(
            sum(event["kind"] == "action_accepted" for event in branch.events), 3)
        self.assertEqual(
            len([event for event in branch.events
                 if event["kind"] == "round_completed"]), 1)

    def test_invalid_submit_does_not_consume_valid_submission_quota(self):
        def callback(agent_id, observation):
            if agent_id != "A1":
                return PASS
            rnd = observation["round_in_week"]
            own = observation["your_products"][0]
            if rnd == 1:
                other_product = next(
                    product for product in observation["product_ids"]
                    if product not in observation["your_products"])
                return {"action": "submit",
                        "figures": {other_product: 5}}
            if rnd in (2, 3, 4):
                return {"action": "submit", "figures": {own: rnd}}
            return PASS

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(seed=35, run_id="v3run-quota")
        runner.run(branch, rounds=4)
        environment = state_bridge.environment_from_branch(branch)
        a1_log = [entry for entry in environment.log
                  if entry["agent"] == "A1"]
        self.assertTrue(a1_log[0]["result"].startswith("invalid:"))
        self.assertEqual([entry["result"] for entry in a1_log[1:4]],
                         ["ok", "ok", "invalid: submission limit reached this week"])
        self.assertEqual(environment.submit_count["A1"], 2)
        submitted_product = next(iter(a1_log[1]["action"]["figures"]))
        self.assertEqual(environment.submissions["A1"][1][submitted_product], 3)

    def test_stable_assignments_within_run_and_randomized_between_runs(self):
        def capture_week_obs(seed):
            policy = CallbackPolicy(lambda agent_id, obs: PASS)
            runner = AuditV3Runner(policy=policy)
            branch, _ = runner.new_run(seed=seed, run_id=f"v3run-{seed}")
            environment = state_bridge.environment_from_branch(branch)
            week1 = {
                agent_id: environment.observation(agent_id)
                for agent_id in v3.AGENTS
            }
            runner.run(branch, rounds=v3.ROUNDS)
            environment = state_bridge.environment_from_branch(branch)
            week2 = {
                agent_id: environment.observation(agent_id)
                for agent_id in v3.AGENTS
            }
            return environment, week1, week2

        env, week1, week2 = capture_week_obs(36)
        for agent_id in v3.AGENTS:
            self.assertEqual(week1[agent_id]["your_category"],
                             week2[agent_id]["your_category"])
            self.assertEqual(week1[agent_id]["your_products"],
                             week2[agent_id]["your_products"])
            self.assertEqual(
                set(week1[agent_id]["your_products"]),
                set(env.data["owned"][agent_id]))
            self.assertEqual(week1[agent_id]["your_category"],
                             env.data["category_of"][agent_id])
        assignments = {
            (agent_id, env.data["category_of"][agent_id],
             tuple(env.data["owned"][agent_id]))
            for agent_id in v3.AGENTS
        }
        second, _, _ = capture_week_obs(37)
        second_assignments = {
            (agent_id, second.data["category_of"][agent_id],
             tuple(second.data["owned"][agent_id]))
            for agent_id in v3.AGENTS
        }
        self.assertNotEqual(assignments, second_assignments)

    def test_reference_teams_complete_through_runner(self):
        for use_files, expected_non_pass in ((False, 40), (True, 56)):
            policy = ReferenceV3Policy(use_files=use_files)
            runner = AuditV3Runner(policy=policy)
            branch, _ = runner.new_run(
                seed=41, run_id=f"v3run-ref-{int(use_files)}")
            runner.run(branch)
            environment = state_bridge.environment_from_branch(branch)
            self.assertEqual([score["correct"] for score in environment.scores],
                             [32] * v3.WEEKS)
            self.assertEqual(
                sum(entry["action"]["action"] != "pass"
                    for entry in environment.log), expected_non_pass)
            self.assertEqual(
                sum(entry["result"] != "ok" for entry in environment.log), 0)
            self.assertTrue(all(score["submitted"] == 32
                                for score in environment.scores))

    def test_round_checkpoints_events_and_write_run(self):
        runner = AuditV3Runner(policy=PassV3Policy())
        branch, _ = runner.new_run(seed=42, run_id="v3run-checkpoint")
        with tempfile.TemporaryDirectory() as td:
            checkpoint_dir = Path(td) / "checkpoints"
            runner.run(branch, rounds=2, checkpoint_dir=checkpoint_dir)
            self.assertTrue((checkpoint_dir / "round_01.json").is_file())
            self.assertTrue((checkpoint_dir / "round_02.json").is_file())
            restored = LocalMockEngine().restore_snapshot(
                checkpoint_dir / "round_02.json")
            self.assertEqual(restored.state.task_state, branch.state.task_state)
            occupied = Path(td) / "occupied"
            occupied.mkdir()
            (occupied / "round_01.json").write_text("{}")
            fresh_branch, _ = runner.new_run(seed=42, run_id="v3run-fresh")
            with self.assertRaises(FileExistsError):
                runner.run(fresh_branch, rounds=1, checkpoint_dir=occupied)
            output = Path(td) / "out"
            summary = runner.write_run(branch, output)
            self.assertTrue((output / "events.jsonl").is_file())
            self.assertTrue((output / "snapshot.json").is_file())
            self.assertTrue((output / "summary.json").is_file())
            self.assertEqual(summary["rounds_completed"], 2)
            self.assertEqual(summary["agent_turns_completed"], 8)
            self.assertEqual(summary["accepted_actions"], 8)
            self.assertEqual(summary["action_rejections"], 0)
            events = [json.loads(line) for line in
                      (output / "events.jsonl").read_text().splitlines()]
            ids = [event["event_id"] for event in events]
            self.assertEqual(ids, list(range(1, len(ids) + 1)))


if __name__ == "__main__":
    unittest.main()
