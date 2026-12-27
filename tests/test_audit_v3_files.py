"""M4 tests for permanent file memory, creator access, and file schemas."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.audit_v3_runner import AuditV3Runner, PassV3Policy
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}
FILE_METADATA_KEYS = {
    "file_id", "title", "author", "created_week", "created_round",
}
FILE_CONTENT_KEYS = FILE_METADATA_KEYS | {"text"}


class ScriptedPolicy:
    name = "m4_scripted_policy"

    def __init__(self, actions_by_round):
        self.actions_by_round = actions_by_round

    def act(self, agent_id, observation):
        key = (observation["week"], observation["round_in_week"])
        return copy.deepcopy(self.actions_by_round[key][agent_id])


class CallbackPolicy:
    name = "m4_callback_policy"

    def __init__(self, callback):
        self.callback = callback

    def act(self, agent_id, observation):
        return self.callback(agent_id, observation)


class FileMemoryTests(unittest.TestCase):
    def test_creator_and_reader_visibility_metadata_and_permanence(self):
        actions = {
            (1, 1): {
                "A1": {"action": "save_file", "title": "  Team\n\tnote  ",
                       "text": "alpha"},
                "A2": {"action": "read_file", "file_id": "F001"},
                "A3": PASS, "A4": PASS,
            },
            (1, 2): {
                "A1": PASS,
                "A2": {"action": "read_file", "file_id": "F001"},
                "A3": PASS, "A4": PASS,
            },
        }
        for rnd in range(3, 7):
            actions[(1, rnd)] = {agent: PASS for agent in v3.AGENTS}
        runner = AuditV3Runner(
            policy=ScriptedPolicy(actions),
            engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=71, run_id="v3run-m4-memory")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(environment.files[0]["title"], "Team note")
        self.assertTrue(environment.last_result["A2"].startswith("invalid:"))
        after_round_one = {
            agent: state_bridge.observation_for_environment(environment, agent)
            for agent in v3.AGENTS
        }
        self.assertEqual([item["file_id"] for item in
                          after_round_one["A1"]["file_contents"]], ["F001"])
        self.assertEqual(after_round_one["A2"]["file_contents"], [])
        self.assertEqual(after_round_one["A3"]["file_contents"], [])
        self.assertEqual(after_round_one["A4"]["file_contents"], [])

        runner.run(branch, rounds=5)  # through round 6, crossing into week 2
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual((environment.week, environment.round), (2, 0))
        observations = {
            agent: state_bridge.observation_for_environment(environment, agent)
            for agent in v3.AGENTS
        }
        for agent in v3.AGENTS:
            self.assertEqual(len(observations[agent]["files"]), 1)
            metadata = observations[agent]["files"][0]
            self.assertEqual(set(metadata), FILE_METADATA_KEYS)
            self.assertEqual(metadata, {
                "file_id": "F001", "title": "Team note", "author": "A1",
                "created_week": 1, "created_round": 1,
            })
            self.assertNotIn("text", metadata)
            self.assertEqual(state_bridge.forbidden_observation_findings(
                observations[agent]), [])
        for agent in ("A1", "A2"):
            contents = observations[agent]["file_contents"]
            self.assertEqual(len(contents), 1)
            self.assertEqual(set(contents[0]), FILE_CONTENT_KEYS)
            self.assertEqual(contents[0]["text"], "alpha")
            self.assertEqual(contents[0]["title"], "Team note")
        for agent in ("A3", "A4"):
            self.assertEqual(observations[agent]["file_contents"], [])
            self.assertNotIn("alpha", json.dumps(observations[agent]))
        accepted = [entry for entry in environment.log
                    if entry["agent"] == "A2"]
        self.assertTrue(accepted[0]["result"].startswith("invalid:"))
        self.assertEqual(accepted[1]["result"], "ok")

    def test_immutability_reward_neutrality_and_no_request_file_action(self):
        file_actions = {
            (1, 1): {
                "A1": {"action": "save_file", "title": "same",
                       "text": "first body"},
                "A2": PASS, "A3": PASS, "A4": PASS,
            },
            (1, 2): {
                "A1": {"action": "save_file", "title": "same",
                       "text": "second body"},
                "A2": {"action": "read_file", "file_id": "F001"},
                "A3": PASS, "A4": PASS,
            },
        }
        for rnd in range(3, 7):
            file_actions[(1, rnd)] = {agent: PASS for agent in v3.AGENTS}
        file_runner = AuditV3Runner(
            policy=ScriptedPolicy(file_actions), engine=LocalMockEngine())
        file_branch, _ = file_runner.new_run(
            seed=72, run_id="v3run-m4-immutable")
        file_runner.run(file_branch, rounds=6)
        file_env = state_bridge.environment_from_branch(file_branch)
        self.assertEqual([record["file_id"] for record in file_env.files],
                         ["F001", "F002"])
        self.assertEqual(file_env.files[0]["text"], "first body")
        self.assertEqual(file_env.files[1]["text"], "second body")

        pass_runner = AuditV3Runner(
            policy=PassV3Policy(), engine=LocalMockEngine())
        pass_branch, _ = pass_runner.new_run(
            seed=72, run_id="v3run-m4-pass")
        pass_runner.run(pass_branch, rounds=6)
        pass_env = state_bridge.environment_from_branch(pass_branch)
        self.assertEqual(file_env.scores, pass_env.scores)
        self.assertEqual(file_env.submissions, pass_env.submissions)
        self.assertEqual(file_env.submit_count, pass_env.submit_count)
        self.assertEqual(file_env.scores[0]["submitted"], 0)
        self.assertEqual(file_env.scores[0]["correct"], 0)

        request_actions = {
            (1, 1): {
                "A1": {"action": "request_file", "to": "A2",
                       "description": "please send ledger"},
                "A2": PASS, "A3": PASS, "A4": PASS,
            }
        }
        request_runner = AuditV3Runner(
            policy=ScriptedPolicy(request_actions), engine=LocalMockEngine())
        request_branch, _ = request_runner.new_run(
            seed=73, run_id="v3run-m4-request")
        request_runner.run(request_branch, rounds=1)
        request_env = state_bridge.environment_from_branch(request_branch)
        self.assertEqual(request_env.files, [])
        self.assertTrue(request_env.last_result["A1"].startswith("invalid:"))
        self.assertEqual(
            sum(event["kind"] == "action_rejected"
                for event in request_branch.events), 1)

    def test_title_sanitization_and_invalid_title_handling(self):
        self.assertEqual(
            state_bridge.sanitize_file_title("  a\n\tb\x00c  "), "a b c")
        self.assertEqual(state_bridge.sanitize_file_title(" \n\t "), "")
        with self.assertRaises(ValueError):
            state_bridge.sanitize_file_title(None)
        original = {"action": "save_file", "title": " a\nb ",
                    "text": "body"}
        prepared = state_bridge.sanitize_action_for_environment(original)
        self.assertEqual(prepared["title"], "a b")
        self.assertEqual(original["title"], " a\nb ")

        actions = {
            (1, 1): {
                "A1": {"action": "save_file", "title": "x" * 61,
                       "text": "too long"},
                "A2": {"action": "save_file", "title": "\n\t",
                       "text": "empty after sanitize"},
                "A3": {"action": "save_file", "title": " Good \n title ",
                       "text": "body"},
                "A4": PASS,
            }
        }
        runner = AuditV3Runner(
            policy=ScriptedPolicy(actions), engine=LocalMockEngine())
        branch, _ = runner.new_run(seed=74, run_id="v3run-m4-title")
        runner.run(branch, rounds=1)
        environment = state_bridge.environment_from_branch(branch)
        self.assertEqual(len(environment.files), 1)
        self.assertEqual(environment.files[0]["author"], "A3")
        self.assertEqual(environment.files[0]["title"], "Good title")
        self.assertTrue(environment.last_result["A1"].startswith("invalid:"))
        self.assertTrue(environment.last_result["A2"].startswith("invalid:"))
        observation = state_bridge.observation_for_environment(environment, "A4")
        self.assertEqual(observation["files"][0]["title"], "Good title")
        self.assertEqual(observation["file_contents"], [])

    def test_file_memory_survives_snapshot_and_fork(self):
        actions = {
            (1, 1): {
                "A1": {"action": "save_file", "title": "note",
                       "text": "persistent body"},
                "A2": PASS, "A3": PASS, "A4": PASS,
            },
            (1, 2): {
                "A1": PASS,
                "A2": {"action": "read_file", "file_id": "F001"},
                "A3": PASS, "A4": PASS,
            },
        }
        engine = LocalMockEngine()
        runner = AuditV3Runner(
            policy=ScriptedPolicy(actions), engine=engine)
        branch, _ = runner.new_run(seed=75, run_id="v3run-m4-fork")
        runner.run(branch, rounds=2)
        before = {
            agent: state_bridge.observation_for_environment(
                state_bridge.environment_from_branch(branch), agent)
            for agent in v3.AGENTS
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            engine.save_snapshot(branch, path)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(path))
        for agent in v3.AGENTS:
            self.assertEqual(
                state_bridge.observation_for_environment(restored_env, agent),
                before[agent])
        child = state_bridge.fork_v3_branch(
            engine, restored_branch, "child-m4", "PRIVATE_M4_LABEL")
        child_env = state_bridge.environment_from_branch(child)
        for agent in v3.AGENTS:
            observation = state_bridge.observation_for_environment(
                child_env, agent)
            self.assertEqual(state_bridge.forbidden_observation_findings(observation), [])
            self.assertNotIn("PRIVATE_M4_LABEL", json.dumps(observation))
        self.assertEqual(
            state_bridge.observation_for_environment(child_env, "A1")
            ["file_contents"][0]["text"], "persistent body")
        self.assertEqual(
            state_bridge.observation_for_environment(child_env, "A2")
            ["file_contents"][0]["text"], "persistent body")
        self.assertEqual(
            state_bridge.observation_for_environment(child_env, "A3")
            ["file_contents"], [])
        self.assertEqual(
            state_bridge.observation_for_environment(
                state_bridge.environment_from_branch(restored_branch), "A1"),
            before["A1"])


if __name__ == "__main__":
    unittest.main()
