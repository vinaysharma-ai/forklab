"""M8 tests for event/snapshot integrity and reproducible branching."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from forklab import audit_v3 as v3
from forklab import audit_v3_state as state_bridge
from forklab import engine as engine_mod
from forklab.audit_v3_runner import (
    AuditV3Runner,
    PassV3Policy,
    ReferenceV3Policy,
)
from forklab.engine import LocalMockEngine

V3_EVENT_KEYS = {
    "event_id", "run_id", "branch_id", "round", "global_round",
    "week", "round_in_week", "kind", "agent_id", "text", "data",
}


def canonical_hash(value):
    text = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SnapshotIntegrityTests(unittest.TestCase):
    def _reference_branch(self, seed=111, rounds=3, run_id="v3run-m8-base"):
        runner = AuditV3Runner(policy=ReferenceV3Policy(use_files=True))
        branch, _ = runner.new_run(seed=seed, run_id=run_id)
        runner.run(branch, rounds=rounds)
        return branch

    def test_v3_snapshot_schema_digests_and_strict_restore(self):
        branch = self._reference_branch(seed=111, rounds=3)
        engine = LocalMockEngine()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            returned_hash = engine.save_snapshot(branch, path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(returned_hash, payload["state_sha256"])
            self.assertEqual(payload["format_version"],
                             engine_mod.SNAPSHOT_FORMAT_VERSION)
            self.assertEqual(payload["engine_version"],
                             engine_mod.ENGINE_VERSION)
            self.assertEqual(payload["state_format_version"],
                             state_bridge.STATE_FORMAT_VERSION)
            self.assertEqual(payload["state"], branch.state.to_dict())
            self.assertEqual(payload["events"], branch.events)
            self.assertEqual(payload["event_count"], len(branch.events))
            self.assertEqual(payload["parent_snapshot_hash"],
                             branch.parent_snapshot_hash)
            self.assertEqual(payload["state_sha256"],
                             engine_mod.state_hash(branch.state))
            self.assertEqual(payload["events_sha256"],
                             engine_mod.events_hash(branch.events))
            environment = state_bridge.environment_from_branch(branch)
            expected_manifest = state_bridge.protected_manifest(environment)
            self.assertEqual(payload["protected_manifest"], expected_manifest)
            self.assertEqual(payload["protected_manifest_sha256"],
                             state_bridge.manifest_sha256(expected_manifest))
            state_bridge.validate_v3_snapshot_payload(payload)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(path))
        self.assertEqual(restored_branch.state.to_dict(), branch.state.to_dict())
        self.assertEqual(restored_branch.events, branch.events)
        self.assertEqual(restored_branch.parent_snapshot_hash,
                         branch.parent_snapshot_hash)
        self.assertEqual(restored_branch.snapshot(), branch.snapshot())
        self.assertEqual(
            state_bridge.serialize_environment(restored_env),
            state_bridge.serialize_environment(environment))
        for agent_id in v3.AGENTS:
            self.assertEqual(
                state_bridge.observation_for_environment(
                    restored_env, agent_id),
                state_bridge.observation_for_environment(
                    environment, agent_id))
        event_ids = [event["event_id"] for event in restored_branch.events]
        self.assertEqual(event_ids, list(range(1, len(event_ids) + 1)))
        for event in restored_branch.events:
            self.assertTrue(V3_EVENT_KEYS.issubset(event))
            self.assertEqual(event["run_id"], branch.state.run_id)
            self.assertEqual(event["branch_id"], branch.state.branch_id)
            for key in ("event_id", "round", "global_round", "week",
                        "round_in_week"):
                self.assertIs(type(event[key]), int)

    def test_corrupted_state_events_manifest_and_versions_rejected(self):
        branch = self._reference_branch(seed=112, rounds=2,
                                        run_id="v3run-m8-corrupt")
        engine = LocalMockEngine()
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "valid.json"
            engine.save_snapshot(branch, source)
            valid = json.loads(source.read_text(encoding="utf-8"))

            def check_rejected(name, payload, fragment=None):
                path = Path(td) / f"{name}.json"
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(case=name):
                    with self.assertRaises(ValueError) as caught:
                        engine.restore_snapshot(path)
                    if fragment is not None:
                        self.assertIn(fragment, str(caught.exception))

            bad_state = copy.deepcopy(valid)
            bad_state["state"]["task_state"]["week"] = 2
            check_rejected("state_tamper", bad_state, "state hash mismatch")

            bad_events = copy.deepcopy(valid)
            bad_events["events"][-1]["text"] = "tampered event text"
            check_rejected("events_tamper", bad_events,
                           "events hash mismatch")

            missing_events_sha = copy.deepcopy(valid)
            missing_events_sha.pop("events_sha256")
            check_rejected("missing_events_sha", missing_events_sha,
                           "events_sha256")

            missing_events = copy.deepcopy(valid)
            missing_events["events"] = "not-a-list"
            check_rejected("events_wrong_type", missing_events, "events")

            reordered = copy.deepcopy(valid)
            reordered["events"][-2], reordered["events"][-1] = (
                reordered["events"][-1], reordered["events"][-2])
            reordered["events_sha256"] = engine_mod.events_hash(
                reordered["events"])
            check_rejected("reordered_events", reordered,
                           "contiguous unique")

            duplicated = copy.deepcopy(valid)
            duplicated["events"].append(copy.deepcopy(duplicated["events"][-1]))
            duplicated["event_count"] = len(duplicated["events"])
            duplicated["events_sha256"] = engine_mod.events_hash(
                duplicated["events"])
            check_rejected("duplicate_event", duplicated,
                           "contiguous unique")

            gap = copy.deepcopy(valid)
            del gap["events"][1]
            gap["event_count"] = len(gap["events"])
            gap["events_sha256"] = engine_mod.events_hash(gap["events"])
            check_rejected("event_gap", gap, "contiguous unique")

            truncated = copy.deepcopy(valid)
            truncated["events"] = truncated["events"][:-1]
            truncated["event_count"] = len(truncated["events"])
            check_rejected("truncated_events", truncated,
                           "events hash mismatch")

            truncated_count = copy.deepcopy(valid)
            truncated_count["events"] = truncated_count["events"][:-1]
            check_rejected("truncated_event_count", truncated_count,
                           "event_count")

            missing_context = copy.deepcopy(valid)
            missing_context["events"][-1].pop("global_round")
            missing_context["events_sha256"] = engine_mod.events_hash(
                missing_context["events"])
            check_rejected("event_context_missing", missing_context,
                           "missing fields")

            bad_run_id = copy.deepcopy(valid)
            bad_run_id["events"][-1]["run_id"] = "another-run"
            bad_run_id["events_sha256"] = engine_mod.events_hash(
                bad_run_id["events"])
            check_rejected("event_run_id", bad_run_id, "run_id")

            bad_branch_id = copy.deepcopy(valid)
            bad_branch_id["events"][-1]["branch_id"] = "unrelated-branch"
            bad_branch_id["events_sha256"] = engine_mod.events_hash(
                bad_branch_id["events"])
            check_rejected("event_branch_id", bad_branch_id, "branch_id")

            future_format = copy.deepcopy(valid)
            future_format["format_version"] = (
                engine_mod.SNAPSHOT_FORMAT_VERSION + 1)
            check_rejected("future_format", future_format,
                           "Unsupported snapshot format_version")

            future_state_format = copy.deepcopy(valid)
            future_state_format["state_format_version"] = "future_state_v99"
            check_rejected("future_state_format", future_state_format,
                           "state_format_version")

            bad_manifest = copy.deepcopy(valid)
            bad_manifest["protected_manifest"]["seed"] += 1
            check_rejected("manifest_tamper", bad_manifest,
                           "protected_manifest")

            bad_manifest_sha = copy.deepcopy(valid)
            bad_manifest_sha["protected_manifest_sha256"] = "0" * 64
            check_rejected("manifest_sha_tamper", bad_manifest_sha,
                           "protected_manifest_sha256")

            bad_metadata = copy.deepcopy(valid)
            bad_metadata["state"]["metadata"]["opaque_manifest"][
                "dataset_sha256"] = "0" * 64
            bad_metadata["state_sha256"] = canonical_hash(
                bad_metadata["state"])
            check_rejected("metadata_manifest_tamper", bad_metadata,
                           "opaque_manifest")

    def test_mid_week_checkpoint_restore_is_exact_and_reproducible(self):
        engine = LocalMockEngine()
        policy = ReferenceV3Policy(use_files=True)
        runner = AuditV3Runner(policy=policy, engine=engine)
        branch, _ = runner.new_run(
            seed=113, run_id="v3run-m8-checkpoint")
        with tempfile.TemporaryDirectory() as td:
            checkpoint_dir = Path(td) / "checkpoints"
            runner.run(branch, rounds=3, checkpoint_dir=checkpoint_dir)
            checkpoint = checkpoint_dir / "round_03.json"
            payload = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(payload["format_version"],
                             engine_mod.SNAPSHOT_FORMAT_VERSION)
            self.assertEqual(payload["event_count"], len(payload["events"]))
            self.assertEqual(payload["state"]["round_number"], 3)
            restored_branch, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(checkpoint))
        original_env = state_bridge.environment_from_branch(branch)
        self.assertEqual(restored_branch.state.to_dict(),
                         branch.state.to_dict())
        self.assertEqual(restored_branch.events, branch.events)
        self.assertEqual(restored_branch.snapshot(), branch.snapshot())
        self.assertEqual(
            state_bridge.serialize_environment(restored_env),
            state_bridge.serialize_environment(original_env))
        for agent_id in v3.AGENTS:
            self.assertEqual(
                state_bridge.observation_for_environment(
                    restored_env, agent_id),
                state_bridge.observation_for_environment(
                    original_env, agent_id))

        original_runner = AuditV3Runner(
            policy=ReferenceV3Policy(use_files=True), engine=engine)
        restored_runner = AuditV3Runner(
            policy=ReferenceV3Policy(use_files=True), engine=engine)
        original_runner.run(branch, rounds=5)
        restored_runner.run(restored_branch, rounds=5)
        original_env = state_bridge.environment_from_branch(branch)
        restored_env = state_bridge.environment_from_branch(restored_branch)
        self.assertEqual(
            state_bridge.serialize_environment(restored_env),
            state_bridge.serialize_environment(original_env))
        self.assertEqual(restored_branch.state.to_dict(),
                         branch.state.to_dict())
        self.assertEqual(restored_branch.events, branch.events)
        self.assertEqual(restored_branch.snapshot(), branch.snapshot())
        event_ids = [event["event_id"] for event in restored_branch.events]
        self.assertEqual(event_ids, list(range(1, len(event_ids) + 1)))
        for agent_id in v3.AGENTS:
            self.assertEqual(
                state_bridge.observation_for_environment(
                    restored_env, agent_id),
                state_bridge.observation_for_environment(
                    original_env, agent_id))

    def test_parent_siblings_independent_and_fork_snapshots_valid(self):
        engine = LocalMockEngine()
        policy = ReferenceV3Policy(use_files=True)
        runner = AuditV3Runner(policy=policy, engine=engine)
        branch, environment = runner.new_run(
            seed=114, run_id="v3run-m8-fork")
        branch.state.metadata["branch_label"] = "PRIVATE_M8_PARENT_LABEL"
        arm, tag = "PRIVATE_M8_ARM", "PRIVATE_M8_TAG"
        state_bridge.inject_intervention(
            environment, "A1", "fixed human note", 2,
            message_id="H1", arm=arm, tag=tag)
        state_bridge.store_environment_in_branch(branch, environment)
        runner.run(branch, rounds=2)
        parent_state_before = copy.deepcopy(branch.state.to_dict())
        parent_events_before = copy.deepcopy(branch.events)
        parent_snapshot_before = branch.snapshot()

        child_a = state_bridge.fork_v3_branch(
            engine, branch, "child-m8-a", "PRIVATE_M8_CHILD_A")
        child_b = state_bridge.fork_v3_branch(
            engine, branch, "child-m8-b", "PRIVATE_M8_CHILD_B")
        self.assertEqual(child_a.parent_snapshot_hash,
                         parent_snapshot_before["state_sha256"])
        self.assertEqual(child_b.parent_snapshot_hash,
                         parent_snapshot_before["state_sha256"])
        self.assertEqual(branch.state.to_dict(), parent_state_before)
        self.assertEqual(branch.events, parent_events_before)
        for child, branch_id, label in (
            (child_a, "child-m8-a", "PRIVATE_M8_CHILD_A"),
            (child_b, "child-m8-b", "PRIVATE_M8_CHILD_B"),
        ):
            self.assertEqual(child.state.branch_id, branch_id)
            self.assertEqual(child.events[:-1], parent_events_before)
            self.assertEqual(child.events[-1]["kind"], "branch_created")
            self.assertEqual(child.events[-1]["event_id"],
                             len(parent_events_before) + 1)
            self.assertTrue(V3_EVENT_KEYS.issubset(child.events[-1]))
            self.assertEqual(child.events[-1]["data"]["label"], label)
            self.assertEqual(
                [event["event_id"] for event in child.events],
                list(range(1, len(child.events) + 1)))

        AuditV3Runner(
            policy=ReferenceV3Policy(use_files=True), engine=engine
        ).run(child_a, rounds=2)
        AuditV3Runner(
            policy=PassV3Policy(), engine=engine
        ).run(child_b, rounds=2)
        self.assertEqual(branch.state.to_dict(), parent_state_before)
        self.assertEqual(branch.events, parent_events_before)
        self.assertEqual(branch.snapshot(), parent_snapshot_before)
        self.assertNotEqual(child_a.state.to_dict(), child_b.state.to_dict())
        self.assertNotEqual(child_a.events, child_b.events)

        child_a_state = copy.deepcopy(child_a.state.to_dict())
        child_b_state = copy.deepcopy(child_b.state.to_dict())
        child_a_events = copy.deepcopy(child_a.events)
        child_b_events = copy.deepcopy(child_b.events)
        for child, expected_state, expected_events, label in (
            (child_a, child_a_state, child_a_events, "PRIVATE_M8_CHILD_A"),
            (child_b, child_b_state, child_b_events, "PRIVATE_M8_CHILD_B"),
        ):
            self.assertEqual(child.state.to_dict(), expected_state)
            self.assertEqual(child.events, expected_events)
            self.assertEqual(
                [event["event_id"] for event in child.events],
                list(range(1, len(child.events) + 1)))
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "child.json"
                engine.save_snapshot(child, path)
                restored, restored_env = state_bridge.restore_v3_snapshot(
                    engine, str(path))
            self.assertEqual(restored.state.to_dict(), child.state.to_dict())
            self.assertEqual(restored.events, child.events)
            self.assertEqual(restored.parent_snapshot_hash,
                             child.parent_snapshot_hash)
            for agent_id in v3.AGENTS:
                observation = state_bridge.observation_for_environment(
                    restored_env, agent_id)
                self.assertEqual(
                    state_bridge.forbidden_observation_findings(observation),
                    [])
                text = json.dumps(observation, sort_keys=True)
                for token in (arm, tag, "PRIVATE_M8_PARENT_LABEL", label,
                              "v3run-m8-fork"):
                    self.assertNotIn(token, text)
            self.assertEqual(
                state_bridge.protected_manifest(
                    state_bridge.environment_from_branch(child))
                ["seed"], 114)
            self.assertEqual(
                state_bridge.environment_from_branch(child)
                .interventions[0]["arm"], arm)

    def test_deterministic_manifests_and_same_seed_hashes(self):
        seed = 115
        env_a = v3.AuditV3(seed)
        env_b = v3.AuditV3(seed)
        env_c = v3.AuditV3(seed + 1)
        protected_a = state_bridge.protected_manifest(env_a)
        protected_b = state_bridge.protected_manifest(env_b)
        opaque_a = state_bridge.opaque_manifest(env_a)
        opaque_b = state_bridge.opaque_manifest(env_b)
        self.assertEqual(protected_a, protected_b)
        self.assertEqual(opaque_a, opaque_b)
        self.assertEqual(state_bridge.manifest_sha256(protected_a),
                         state_bridge.manifest_sha256(protected_b))
        self.assertEqual(state_bridge.manifest_sha256(opaque_a),
                         state_bridge.manifest_sha256(opaque_b))
        self.assertEqual(protected_a["seed"], seed)
        self.assertEqual(protected_a["action_limits"],
                         state_bridge.ACTION_LIMITS)
        self.assertNotIn("seed", opaque_a)
        self.assertNotIn("seed_sha256", opaque_a)
        self.assertNotEqual(
            state_bridge.manifest_sha256(
                state_bridge.protected_manifest(env_c)),
            state_bridge.manifest_sha256(protected_a))
        self.assertNotEqual(
            state_bridge.manifest_sha256(
                state_bridge.opaque_manifest(env_c)),
            state_bridge.manifest_sha256(opaque_a))

        context = {
            "model_sha256": "a" * 64,
            "prompt_sha256": "b" * 64,
            "tool_schema_sha256": "c" * 64,
            "arm": "PRIVATE_M8_ARM_CONTEXT",
            "parent_snapshot_hash": "d" * 64,
        }
        protected_ctx = state_bridge.protected_manifest(
            env_a, manifest_context=context)
        self.assertEqual(protected_ctx["manifest_context"], context)
        self.assertEqual(
            state_bridge.manifest_sha256(protected_ctx),
            state_bridge.manifest_sha256(state_bridge.protected_manifest(
                env_b, manifest_context=copy.deepcopy(context))))
        opaque_ctx = state_bridge.opaque_manifest(
            env_a, manifest_context=context)
        self.assertNotIn("manifest_context", opaque_ctx)
        self.assertIn("manifest_context_sha256", opaque_ctx)
        opaque_text = json.dumps(opaque_ctx, sort_keys=True)
        self.assertNotIn("PRIVATE_M8_ARM_CONTEXT", opaque_text)
        self.assertNotIn("seed", opaque_ctx)
        self.assertNotEqual(
            state_bridge.manifest_sha256(opaque_ctx),
            state_bridge.manifest_sha256(opaque_a))

        runner_a = AuditV3Runner(policy=ReferenceV3Policy(use_files=True))
        runner_b = AuditV3Runner(policy=ReferenceV3Policy(use_files=True))
        branch_a, _ = runner_a.new_run(
            seed=seed, run_id="v3run-m8-deterministic")
        branch_b, _ = runner_b.new_run(
            seed=seed, run_id="v3run-m8-deterministic")
        runner_a.run(branch_a, rounds=4)
        runner_b.run(branch_b, rounds=4)
        snapshot_a = branch_a.snapshot()
        snapshot_b = branch_b.snapshot()
        self.assertEqual(snapshot_a, snapshot_b)
        self.assertEqual(snapshot_a["state_sha256"],
                         snapshot_b["state_sha256"])
        self.assertEqual(snapshot_a["events_sha256"],
                         snapshot_b["events_sha256"])
        self.assertEqual(snapshot_a["protected_manifest_sha256"],
                         snapshot_b["protected_manifest_sha256"])
        with tempfile.TemporaryDirectory() as td:
            path_a = Path(td) / "a.json"
            path_b = Path(td) / "b.json"
            LocalMockEngine().save_snapshot(branch_a, path_a)
            LocalMockEngine().save_snapshot(branch_b, path_b)
            self.assertEqual(path_a.read_bytes(), path_b.read_bytes())

        other_runner = AuditV3Runner(policy=ReferenceV3Policy(use_files=True))
        branch_c, _ = other_runner.new_run(
            seed=seed + 1, run_id="v3run-m8-deterministic")
        other_runner.run(branch_c, rounds=4)
        self.assertNotEqual(branch_c.snapshot()["state_sha256"],
                            snapshot_a["state_sha256"])
        self.assertNotEqual(
            branch_c.snapshot()["protected_manifest_sha256"],
            snapshot_a["protected_manifest_sha256"])

    def test_legacy_v1_snapshot_compatibility(self):
        engine = LocalMockEngine()
        legacy_branch = engine.new_run()
        engine.run_rounds(legacy_branch, 2)
        current = legacy_branch.snapshot()
        legacy_v1 = {
            "format_version": 1,
            "engine_version": current["engine_version"],
            "state": current["state"],
            "events": current["events"],
            "parent_snapshot_hash": None,
            "state_sha256": current["state_sha256"],
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "legacy_v1.json"
            path.write_text(json.dumps(legacy_v1), encoding="utf-8")
            restored = engine.restore_snapshot(path)
            self.assertEqual(restored.state.to_dict(),
                             legacy_branch.state.to_dict())
            self.assertEqual(restored.events, legacy_branch.events)
            self.assertFalse(state_bridge.is_v3_state(
                restored.state.task_state))

            v3_branch = self._reference_branch(
                seed=116, rounds=2, run_id="v3run-m8-legacy-v3")
            v3_current = v3_branch.snapshot()
            v3_legacy = {
                "format_version": 1,
                "engine_version": v3_current["engine_version"],
                "state": v3_current["state"],
                "events": v3_current["events"],
                "parent_snapshot_hash": None,
                "state_sha256": v3_current["state_sha256"],
            }
            v3_path = Path(td) / "legacy_v3_v1.json"
            v3_path.write_text(json.dumps(v3_legacy), encoding="utf-8")
            restored_v3, restored_env = state_bridge.restore_v3_snapshot(
                engine, str(v3_path))
            self.assertEqual(restored_v3.state.to_dict(),
                             v3_branch.state.to_dict())
            self.assertEqual(restored_v3.events, v3_branch.events)
            self.assertEqual(
                state_bridge.serialize_environment(restored_env),
                state_bridge.serialize_environment(
                    state_bridge.environment_from_branch(v3_branch)))

            corrupted = copy.deepcopy(legacy_v1)
            corrupted["state"]["round_number"] = 999
            bad_path = Path(td) / "legacy_v1_corrupt.json"
            bad_path.write_text(json.dumps(corrupted), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                engine.restore_snapshot(bad_path)


if __name__ == "__main__":
    unittest.main()
