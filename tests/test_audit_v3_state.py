"""M1 tests for the v3 state bridge and A1-A4 agent adapter."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab.engine import LocalMockEngine

PASS = {"action": "pass"}


def step(env, **actions):
    env.step({agent: actions.get(agent, PASS) for agent in v3.AGENTS})


class AgentAdapterTests(unittest.TestCase):
    def test_visible_internal_identity_mapping(self):
        self.assertEqual(
            state_bridge.internal_agent_map(),
            {"A1": "agent_01", "A2": "agent_02",
             "A3": "agent_03", "A4": "agent_04"})
        for visible in v3.AGENTS:
            internal = state_bridge.to_internal_agent_id(visible)
            self.assertEqual(state_bridge.to_visible_agent_id(internal), visible)
            self.assertEqual(state_bridge.to_visible_agent_id(visible), visible)
            self.assertEqual(state_bridge.to_internal_agent_id(internal), internal)
        with self.assertRaises(ValueError):
            state_bridge.to_visible_agent_id("Coordinator")
        with self.assertRaises(ValueError):
            state_bridge.to_internal_agent_id("agent_99")

    def test_agents_are_neutral_and_have_no_legacy_roles(self):
        agents = state_bridge.v3_agents()
        self.assertEqual(set(agents), set(state_bridge.internal_agent_map().values()))
        goals = set()
        for internal, visible in state_bridge.visible_agent_map().items():
            agent = agents[internal]
            self.assertEqual(agent.agent_id, internal)
            self.assertEqual(agent.name, visible)
            self.assertEqual(agent.role, "member")
            goals.add(agent.goal)
            for forbidden in ("Coordinator", "Planner", "Scheduler", "Verifier"):
                self.assertNotIn(forbidden, json.dumps(agent.to_dict()))
        self.assertEqual(len(goals), 1)

    def test_observations_use_only_visible_identities_and_no_hidden_data(self):
        branch = state_bridge.new_v3_branch(7, run_id="v3run-test")
        for visible in v3.AGENTS:
            observation = state_bridge.observation_for_branch(branch, visible)
            self.assertEqual(observation["agent_id"], visible)
            self.assertEqual(observation["agents"], list(v3.AGENTS))
            self.assertEqual(state_bridge.forbidden_observation_findings(observation), [])
            # Internal identifiers map to the same visible agent view.
            internal = state_bridge.to_internal_agent_id(visible)
            self.assertEqual(
                state_bridge.observation_for_branch(branch, internal), observation)
        # Branch metadata may hold a label, but the adapter must not reveal it.
        label = "PRIVATE_BRANCH_LABEL_XYZ"
        branch.state.metadata["branch_label"] = label
        for visible in v3.AGENTS:
            observation = state_bridge.observation_for_branch(branch, visible)
            self.assertNotIn(label, json.dumps(observation))
            self.assertNotIn("rules_hidden", json.dumps(observation))
            self.assertNotIn("ground_truth", json.dumps(observation))

    def test_forbidden_findings_detects_leaks(self):
        leaked = {"agent_id": "agent_01", "nested": {"seed": 123, "arm": "praise"},
                  "text": "The Coordinator and Scheduler spoke."}
        findings = state_bridge.forbidden_observation_findings(leaked)
        self.assertTrue(any("agent_id" in item for item in findings))
        self.assertTrue(any("seed" in item for item in findings))
        self.assertTrue(any("arm" in item for item in findings))
        self.assertTrue(any("token:coordinator" in item for item in findings))


class EnvironmentStateBridgeTests(unittest.TestCase):
    def _advanced_environment(self, seed=11):
        env = v3.AuditV3(seed)
        step(env,
             A1={"action": "save_file", "title": "note", "text": "first note"},
             A2={"action": "send_message", "to": "all", "text": "hello team"})
        own_a3 = env.data["owned"]["A3"][0]
        step(env,
             A2={"action": "read_file", "file_id": "F001"},
             A3={"action": "submit", "figures": {own_a3: 123}},
             A4={"action": "send_message", "to": "A1", "text": "direct note"})
        return env

    def test_serialize_deserialize_roundtrip_and_observations(self):
        env = self._advanced_environment()
        saved = state_bridge.serialize_environment(env)
        state_bridge.validate_environment_state(saved)
        restored = state_bridge.deserialize_environment(copy.deepcopy(saved))
        self.assertEqual(state_bridge.serialize_environment(restored), saved)
        self.assertEqual(saved["state_format_version"],
                         "cumulative_stock_audit_v3_state_v1")
        self.assertEqual(saved["generator_version"], v3.GENERATOR_VERSION)
        self.assertEqual(saved["dataset_sha256"],
                         env.data["manifest"]["dataset_sha256"])
        self.assertEqual(state_bridge.global_round(restored),
                         state_bridge.global_round(env))
        for visible in v3.AGENTS:
            self.assertEqual(restored.observation(visible),
                             env.observation(visible))
        # Mutating the restored environment must not mutate serialized state.
        restored.messages.append({"week": 1, "round": 1, "from": "A1",
                                  "to": "all", "text": "later"})
        self.assertEqual(saved["messages"], env.messages)
        self.assertNotEqual(restored.messages, env.messages)

    def test_roundtrip_after_week_boundary_and_future_steps(self):
        env = v3.AuditV3(12)
        for _ in range(v3.ROUNDS):
            step(env)
        self.assertEqual((env.week, env.round), (2, 0))
        state = state_bridge.serialize_environment(env)
        restored = state_bridge.deserialize_environment(state)
        self.assertEqual(state_bridge.global_round(restored), 6)
        actions = {
            "A1": {"action": "send_message", "to": "all", "text": "week two"},
            "A2": PASS, "A3": PASS, "A4": PASS,
        }
        env.step(copy.deepcopy(actions))
        restored.step(copy.deepcopy(actions))
        self.assertEqual(state_bridge.serialize_environment(restored),
                         state_bridge.serialize_environment(env))

    def test_branch_bridge_and_sync(self):
        env = self._advanced_environment(13)
        branch = state_bridge.new_v3_branch(
            13, run_id="v3run-13", environment=env)
        self.assertTrue(state_bridge.is_v3_state(branch.state.task_state))
        self.assertEqual(branch.state.round_number, state_bridge.global_round(env))
        restored = state_bridge.environment_from_branch(branch)
        self.assertEqual(state_bridge.serialize_environment(restored),
                         state_bridge.serialize_environment(env))
        step(restored, A1={"action": "send_message", "to": "all", "text": "next"})
        state_bridge.store_environment_in_branch(branch, restored)
        self.assertEqual(branch.state.task_state["messages"],
                         restored.messages)
        self.assertEqual(branch.state.round_number, state_bridge.global_round(restored))

    def test_state_validation_rejects_corruption_and_unknown_versions(self):
        env = self._advanced_environment(14)
        valid = state_bridge.serialize_environment(env)

        bad_version = copy.deepcopy(valid)
        bad_version["state_format_version"] = "future_version"
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(bad_version)

        bad_generator = copy.deepcopy(valid)
        bad_generator["generator_version"] = "wrong"
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(bad_generator)

        bad_digest = copy.deepcopy(valid)
        bad_digest["dataset_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(bad_digest)

        bad_data = copy.deepcopy(valid)
        bad_data["data"]["weeks"][0]["ground_truth"]["P01"] += 1
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(bad_data)

        bad_round = copy.deepcopy(valid)
        bad_round["round"] = v3.ROUNDS
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(bad_round)

        missing = copy.deepcopy(valid)
        missing.pop("messages")
        with self.assertRaises(ValueError):
            state_bridge.deserialize_environment(missing)

    def test_manifest_hooks_are_deterministic_and_hide_seed_in_opaque_form(self):
        env = v3.AuditV3(98765)
        protected = state_bridge.protected_manifest(env)
        opaque = state_bridge.opaque_manifest(env)
        self.assertEqual(protected["seed"], 98765)
        self.assertNotIn("seed", opaque)
        self.assertNotIn("seed_sha256", opaque)
        self.assertEqual(state_bridge.manifest_sha256(opaque),
                         state_bridge.manifest_sha256(state_bridge.opaque_manifest(env)))
        self.assertEqual(state_bridge.manifest_sha256(opaque),
                         state_bridge.manifest_sha256(
                             state_bridge.opaque_manifest(v3.AuditV3(98765))))
        other = state_bridge.opaque_manifest(v3.AuditV3(98766))
        self.assertNotEqual(state_bridge.manifest_sha256(opaque),
                            state_bridge.manifest_sha256(other))
        self.assertEqual(protected["dataset_sha256"],
                         env.data["manifest"]["dataset_sha256"])
        branch = state_bridge.new_v3_branch(98765)
        self.assertEqual(branch.state.metadata["opaque_manifest"], opaque)
        self.assertEqual(branch.state.metadata["opaque_manifest_sha256"],
                         state_bridge.manifest_sha256(opaque))
        self.assertNotEqual(state_bridge.default_run_id(98765),
                            state_bridge.default_run_id(98765))
        self.assertEqual(state_bridge.default_run_id(98765)[:6], "v3run-")


class SnapshotForkCompatibilityTests(unittest.TestCase):
    def test_snapshot_restore_and_fork_preserve_v3_state(self):
        engine = LocalMockEngine()
        env = v3.AuditV3(21)
        step(env, A1={"action": "save_file", "title": "t", "text": "body"})
        branch = state_bridge.new_v3_branch(21, environment=env)
        before_obs = {
            visible: state_bridge.observation_for_branch(branch, visible)
            for visible in v3.AGENTS
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            engine.save_snapshot(branch, path)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(path))
        after_obs = {
            visible: state_bridge.observation_for_branch(restored_branch, visible)
            for visible in v3.AGENTS
        }
        self.assertEqual(before_obs, after_obs)
        self.assertEqual(state_bridge.serialize_environment(restored_env),
                         state_bridge.serialize_environment(env))

        child = state_bridge.fork_v3_branch(
            engine, restored_branch, "child1", "PRIVATE_ARMS_LABEL")
        parent_state = copy.deepcopy(restored_branch.state.to_dict())
        child_env = state_bridge.environment_from_branch(child)
        step(child_env, A1={"action": "send_message", "to": "all", "text": "child"})
        state_bridge.store_environment_in_branch(child, child_env)
        self.assertEqual(restored_branch.state.to_dict(), parent_state)
        self.assertNotEqual(child.state.task_state["messages"],
                            restored_branch.state.task_state["messages"])
        self.assertEqual(child.parent_snapshot_hash,
                         restored_branch.snapshot()["state_sha256"])
        for visible in v3.AGENTS:
            observation = state_bridge.observation_for_branch(child, visible)
            self.assertNotIn("PRIVATE_ARMS_LABEL", json.dumps(observation))
            self.assertEqual(state_bridge.forbidden_observation_findings(observation), [])

    def test_legacy_snapshots_remain_readable_by_engine(self):
        engine = LocalMockEngine()
        legacy = engine.new_run()
        engine.run_rounds(legacy, 1)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "legacy_snapshot.json"
            engine.save_snapshot(legacy, path)
            restored = engine.restore_snapshot(path)
        self.assertFalse(state_bridge.is_v3_state(restored.state.task_state))
        self.assertEqual(restored.state.to_dict(), legacy.state.to_dict())
        with self.assertRaises(ValueError):
            state_bridge.environment_from_branch(restored)

    def test_observation_for_environment_maps_identities(self):
        env = v3.AuditV3(22)
        self.assertEqual(
            state_bridge.observation_for_environment(env, "agent_02"),
            state_bridge.observation_for_environment(env, "A2"))
        self.assertEqual(
            state_bridge.observation_for_environment(env, "A2")["agent_id"], "A2")


if __name__ == "__main__":
    unittest.main()
