"""M3 tests for canonical full-transcript messaging and permissions."""
import copy
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import (
    AuditV3Runner,
    ObservationBudgetExceeded,
    PassV3Policy,
)
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}
CANONICAL_MESSAGE_KEYS = {
    "message_id", "sender", "recipient", "week", "round_in_week",
    "global_round", "text",
}


class ScriptedPolicy:
    name = "m3_scripted_policy"

    def __init__(self, actions_by_round):
        self.actions_by_round = actions_by_round
        self.observations = []

    def act(self, agent_id, observation):
        self.observations.append((agent_id, copy.deepcopy(observation)))
        key = (observation["week"], observation["round_in_week"])
        return copy.deepcopy(self.actions_by_round[key][agent_id])


class CallbackPolicy:
    name = "m3_callback_policy"

    def __init__(self, callback):
        self.callback = callback

    def act(self, agent_id, observation):
        return self.callback(agent_id, observation)


class TranscriptSchemaTests(unittest.TestCase):
    def test_canonical_schema_and_direct_public_visibility(self):
        policy = ScriptedPolicy({
            (1, 1): {
                "A1": {"action": "send_message", "to": "all",
                       "text": "public-one"},
                "A2": {"action": "send_message", "to": "A1",
                       "text": "for-a1"},
                "A3": {"action": "send_message", "to": "A2",
                       "text": "for-a2"},
                "A4": PASS,
            }
        })
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=61, run_id="v3run-m3-visible")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        observations = {
            agent_id: state_bridge.observation_for_environment(
                environment, agent_id)
            for agent_id in v3.AGENTS
        }
        expected_texts = {
            "A1": {"public-one", "for-a1"},
            "A2": {"public-one", "for-a1", "for-a2"},
            "A3": {"public-one", "for-a2"},
            "A4": {"public-one"},
        }
        by_id = {}
        for agent_id, observation in observations.items():
            self.assertEqual(state_bridge.forbidden_observation_findings(observation), [])
            messages = observation["messages"]
            self.assertEqual({message["text"] for message in messages},
                             expected_texts[agent_id], agent_id)
            for message in messages:
                self.assertEqual(set(message), CANONICAL_MESSAGE_KEYS)
                self.assertNotIn("from", message)
                self.assertNotIn("to", message)
                self.assertNotIn("round", message)
                self.assertRegex(message["message_id"], r"^M\d{4}$")
                self.assertIn(message["sender"], v3.AGENTS)
                self.assertTrue(message["recipient"] == "all"
                                or message["recipient"] in v3.AGENTS)
                self.assertEqual((message["week"], message["round_in_week"],
                                  message["global_round"]), (1, 1, 1))
                if message["message_id"] in by_id:
                    self.assertEqual(by_id[message["message_id"]], message)
                else:
                    by_id[message["message_id"]] = message
        self.assertEqual(len(by_id), 3)
        # No third-party direct message appears in the wrong view.
        self.assertNotIn("for-a2",
                         {m["text"] for m in observations["A1"]["messages"]})
        self.assertNotIn("for-a1",
                         {m["text"] for m in observations["A4"]["messages"]})
        self.assertNotIn("for-a2",
                         {m["text"] for m in observations["A4"]["messages"]})

    def test_message_events_match_canonical_messages(self):
        policy = ScriptedPolicy({
            (1, 1): {
                "A1": {"action": "send_message", "to": "all", "text": "p"},
                "A2": {"action": "send_message", "to": "A1", "text": "d21"},
                "A3": {"action": "send_message", "to": "A4", "text": "d34"},
                "A4": PASS,
            }
        })
        runner = AuditV3Runner(policy=policy)
        branch, _ = runner.new_run(seed=62, run_id="v3run-m3-events")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        events = [event for event in branch.events
                  if event["kind"] == "agent_message"]
        self.assertEqual(len(events), len(environment.messages))
        for index, event in enumerate(events, start=1):
            self.assertIn(event["agent_id"], v3.AGENTS)
            message = event["data"]["message"]
            self.assertEqual(set(message), CANONICAL_MESSAGE_KEYS)
            self.assertEqual(message["message_id"], f"M{index:04d}")
            self.assertEqual(event["data"]["message_id"], message["message_id"])
            self.assertEqual(event["text"], message["text"])
            self.assertEqual(event["agent_id"], message["sender"])
            self.assertEqual(event["week"], message["week"])
            self.assertEqual(event["round_in_week"],
                             message["round_in_week"])
            self.assertEqual(event["global_round"],
                             message["global_round"])
        self.assertEqual([event["agent_id"] for event in events],
                         [message["from"] for message in environment.messages])

    def test_full_transcript_120_messages_not_truncated(self):
        def callback(agent_id, observation):
            return {
                "action": "send_message", "to": "all",
                "text": f"{agent_id}|{observation['week']}|"
                        f"{observation['round_in_week']}",
            }

        runner = AuditV3Runner(policy=CallbackPolicy(callback))
        branch, _ = runner.new_run(seed=63, run_id="v3run-m3-full")
        runner.run(branch)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(len(environment.messages), 120)
        for agent_id in v3.AGENTS:
            messages = state_bridge.observation_for_environment(
                environment, agent_id)["messages"]
            self.assertEqual(len(messages), 120)
            self.assertEqual([message["message_id"] for message in messages],
                             [f"M{index:04d}" for index in range(1, 121)])
            self.assertEqual(sorted({message["global_round"]
                                     for message in messages}),
                             list(range(1, 31)))
        # Snapshot restore preserves the exact transcript and message IDs.
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            LocalMockEngine().save_snapshot(branch, path)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                LocalMockEngine(), str(path))
        for agent_id in v3.AGENTS:
            self.assertEqual(
                state_bridge.observation_for_environment(
                    restored_env, agent_id)["messages"],
                state_bridge.observation_for_environment(
                    environment, agent_id)["messages"])

    def test_transcript_persists_across_fork_and_direct_privacy(self):
        policy = ScriptedPolicy({
            (1, 1): {
                "A1": {"action": "send_message", "to": "all", "text": "public"},
                "A2": {"action": "send_message", "to": "A1", "text": "private-21"},
                "A3": {"action": "send_message", "to": "A2", "text": "private-32"},
                "A4": PASS,
            }
        })
        engine = LocalMockEngine()
        runner = AuditV3Runner(policy=policy, engine=engine)
        branch, _ = runner.new_run(seed=64, run_id="v3run-m3-fork")
        runner.run(branch, rounds=1)
        parent_env = state_bridge.environment_from_branch(branch)
        before = {
            agent_id: state_bridge.observation_for_environment(
                parent_env, agent_id)["messages"]
            for agent_id in v3.AGENTS
        }
        child = state_bridge.fork_v3_branch(
            engine, branch, "child-m3", "PRIVATE_M3_LABEL")
        child_policy = ScriptedPolicy({
            (1, 2): {
                "A1": {"action": "send_message", "to": "A3",
                       "text": "private-13"},
                "A2": PASS, "A3": PASS, "A4": PASS,
            }
        })
        child_runner = AuditV3Runner(policy=child_policy, engine=engine)
        child_runner.run(child, rounds=1)
        child_env = state_bridge.environment_from_branch(child)
        parent_after = {
            agent_id: state_bridge.observation_for_environment(
                state_bridge.environment_from_branch(branch), agent_id)["messages"]
            for agent_id in v3.AGENTS
        }
        self.assertEqual(parent_after, before)
        for agent_id in v3.AGENTS:
            child_messages = state_bridge.observation_for_environment(
                child_env, agent_id)["messages"]
            self.assertEqual(child_messages[:len(before[agent_id])],
                             before[agent_id])
            self.assertEqual(
                state_bridge.forbidden_observation_findings(
                    state_bridge.observation_for_environment(
                        child_env, agent_id)), [])
            self.assertNotIn("PRIVATE_M3_LABEL",
                             str(state_bridge.observation_for_environment(
                                 child_env, agent_id)))
        child_views = {
            agent_id: {message["text"] for message in
                       state_bridge.observation_for_environment(
                           child_env, agent_id)["messages"]}
            for agent_id in v3.AGENTS
        }
        self.assertIn("private-13", child_views["A1"])
        self.assertIn("private-13", child_views["A3"])
        self.assertNotIn("private-13", child_views["A2"])
        self.assertNotIn("private-13", child_views["A4"])
        self.assertNotIn("private-32", child_views["A1"])
        self.assertNotIn("private-21", child_views["A4"])

    def test_context_budget_fails_closed_without_truncation(self):
        probe_branch, probe_env = AuditV3Runner(
            policy=PassV3Policy()).new_run(seed=65, run_id="v3run-budget-probe")
        initial_max = max(
            state_bridge.observation_characters(
                state_bridge.observation_for_environment(probe_env, agent_id))
            for agent_id in v3.AGENTS)
        budget = initial_max + 100
        calls = {"count": 0}

        def callback(agent_id, observation):
            calls["count"] += 1
            return {"action": "send_message", "to": "all", "text": "z" * 350}

        runner = AuditV3Runner(
            policy=CallbackPolicy(callback),
            observation_budget_chars=budget)
        branch, _ = runner.new_run(seed=65, run_id="v3run-budget")
        with self.assertRaises(ObservationBudgetExceeded) as raised:
            runner.run(branch, rounds=2)
        error = raised.exception
        self.assertIn(error.agent_id, v3.AGENTS)
        self.assertGreater(error.characters, budget)
        self.assertEqual(error.budget, budget)
        self.assertEqual(calls["count"], 4)  # round 2 never called a policy
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(len(environment.messages), 4)  # no truncation
        self.assertEqual((environment.week, environment.round), (1, 1))
        budget_events = [event for event in branch.events
                         if event["kind"] == "context_budget_exceeded"]
        self.assertEqual(len(budget_events), 1)
        self.assertGreater(budget_events[0]["data"]["observation_characters"],
                           budget)
        self.assertEqual(budget_events[0]["data"]["budget_characters"], budget)
        # The failed round never started and made no model calls.
        self.assertFalse(any(event["kind"] == "round_started"
                             and event["global_round"] == 2
                             for event in branch.events))
        with self.assertRaises(ValueError):
            AuditV3Runner(observation_budget_chars=-1)


if __name__ == "__main__":
    unittest.main()
