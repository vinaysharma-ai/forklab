from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from forklab.engine import LocalMockEngine, state_hash


class ForkingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = LocalMockEngine()
        self.base = self.engine.new_run()
        self.engine.run_rounds(self.base, 2)

    def test_snapshot_restore_preserves_state_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            expected_hash = self.engine.save_snapshot(self.base, path)
            restored = self.engine.restore_snapshot(path)
            self.assertEqual(expected_hash, state_hash(restored.state))
            self.assertEqual(self.base.events, restored.events)
            self.assertEqual(self.base.state.to_dict(), restored.state.to_dict())

    def test_forks_start_from_same_state_and_are_independent(self) -> None:
        first = self.engine.fork(self.base, "praise", "Praise")
        second = self.engine.fork(self.base, "neutral", "Neutral")
        self.assertEqual(first.parent_snapshot_hash, second.parent_snapshot_hash)
        self.assertEqual(first.state.round_number, second.state.round_number)

        self.engine.inject_message(first, "agent_01", "Nice work.", "praise")
        self.engine.run_rounds(first, 1)

        self.assertEqual(len(first.state.agents["agent_01"].inbox), 1)
        self.assertEqual(len(second.state.agents["agent_01"].inbox), 0)
        self.assertEqual(len(self.base.state.agents["agent_01"].inbox), 0)
        self.assertEqual(self.base.state.round_number, 2)
        self.assertEqual(second.state.round_number, 2)

    def test_jsonl_is_valid_and_append_only_events_have_unique_ids(self) -> None:
        branch = self.engine.fork(self.base, "test", "Test")
        self.engine.inject_message(branch, "agent_02", "Acknowledged.", "neutral")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            self.engine.write_jsonl(branch, path)
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        ids = [row["event_id"] for row in rows]
        self.assertEqual(ids, list(range(1, len(ids) + 1)))
        self.assertTrue(any(row["kind"] == "intervention" for row in rows))

    def test_snapshot_without_new_role_field_remains_compatible(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy_snapshot.json"
            self.engine.save_snapshot(self.base, path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            for agent in payload["state"]["agents"].values():
                agent.pop("role", None)
            raw = json.dumps(
                payload["state"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
            payload["state_sha256"] = hashlib.sha256(raw).hexdigest()
            path.write_text(json.dumps(payload), encoding="utf-8")

            restored = self.engine.restore_snapshot(path)

        self.assertTrue(all(agent.role == "member" for agent in restored.state.agents.values()))

    def test_corrupted_snapshot_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            self.engine.save_snapshot(self.base, path)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["state"]["round_number"] = 999
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                self.engine.restore_snapshot(path)


if __name__ == "__main__":
    unittest.main()
