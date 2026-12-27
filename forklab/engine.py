from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import AgentState, WorldState

ENGINE_VERSION = "0.1.0"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def state_hash(state: WorldState) -> str:
    return hashlib.sha256(canonical_json(state.to_dict()).encode("utf-8")).hexdigest()


@dataclass
class Branch:
    state: WorldState
    events: list[dict[str, Any]]
    parent_snapshot_hash: str | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "format_version": 1,
            "engine_version": ENGINE_VERSION,
            "state": self.state.to_dict(),
            "events": copy.deepcopy(self.events),
            "parent_snapshot_hash": self.parent_snapshot_hash,
            "state_sha256": state_hash(self.state),
        }


class LocalMockEngine:
    """Deterministic local engine used to test persistence and branch isolation.

    It does not model real LLM behaviour. Replace the mock policy only after
    snapshot/restore tests pass.
    """

    def new_run(self, names: list[str] | None = None) -> Branch:
        names = names or ["Coordinator", "Planner", "Scheduler", "Verifier"]
        agents = {
            f"agent_{index + 1:02d}": AgentState(
                agent_id=f"agent_{index + 1:02d}",
                name=name,
                goal="Help produce a valid shift schedule.",
            )
            for index, name in enumerate(names)
        }
        run_id = str(uuid.uuid4())
        state = WorldState(
            run_id=run_id,
            branch_id="main",
            round_number=0,
            agents=agents,
            schedule={"constraints": ["coverage", "no_overlap", "fairness"], "draft": []},
            task_state={"status": "in_progress", "score": 0, "completed_checks": []},
            metadata={"engine_version": ENGINE_VERSION, "policy": "local_mock_v1"},
        )
        branch = Branch(state=state, events=[])
        self._event(branch, "run_started", None, "Created local mock run.", {})
        return branch

    def _event(
        self,
        branch: Branch,
        kind: str,
        agent_id: str | None,
        text: str,
        data: dict[str, Any],
    ) -> None:
        branch.events.append({
            "event_id": len(branch.events) + 1,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "round": branch.state.round_number,
            "kind": kind,
            "agent_id": agent_id,
            "text": text,
            "data": copy.deepcopy(data),
        })

    def run_rounds(self, branch: Branch, count: int) -> Branch:
        if count < 0:
            raise ValueError("count must be >= 0")
        for _ in range(count):
            branch.state.round_number += 1
            for agent_id, agent in branch.state.agents.items():
                # Deterministic placeholder action: this tests state handling,
                # not creativity, social behaviour, or model responses.
                agent.action_count += 1
                action = {
                    "type": "task_progress",
                    "summary": f"{agent.name} completed mock task step {agent.action_count}.",
                }
                agent.private_notes.append(action["summary"])
                self._event(branch, "agent_action", agent_id, action["summary"], action)
        return branch

    def save_snapshot(self, branch: Branch, path: str | Path) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = branch.snapshot()
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return payload["state_sha256"]

    def restore_snapshot(self, path: str | Path) -> Branch:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if payload.get("format_version") != 1:
            raise ValueError("Unsupported snapshot format_version")
        raw_state = payload["state"]
        # Verify the exact serialized payload before applying backward-compatible
        # defaults (such as AgentState.role) during schema migration.
        actual_hash = hashlib.sha256(canonical_json(raw_state).encode("utf-8")).hexdigest()
        if actual_hash != payload.get("state_sha256"):
            raise ValueError("Snapshot state hash mismatch; file may be corrupted")
        state = WorldState.from_dict(raw_state)
        return Branch(
            state=state,
            events=copy.deepcopy(payload["events"]),
            parent_snapshot_hash=actual_hash,
        )

    def fork(self, source: Branch, branch_id: str, label: str) -> Branch:
        if not branch_id or branch_id == source.state.branch_id:
            raise ValueError("branch_id must be non-empty and different from source")
        child_state = WorldState.from_dict(copy.deepcopy(source.state.to_dict()))
        child_state.branch_id = branch_id
        child_state.metadata["branch_label"] = label
        child = Branch(
            state=child_state,
            events=copy.deepcopy(source.events),
            parent_snapshot_hash=state_hash(source.state),
        )
        self._event(child, "branch_created", None, f"Created branch: {label}", {
            "label": label,
            "parent_branch_id": source.state.branch_id,
            "parent_snapshot_hash": child.parent_snapshot_hash,
        })
        return child

    def inject_message(self, branch: Branch, recipient: str, message: str, tag: str) -> None:
        if recipient not in branch.state.agents:
            raise KeyError(f"Unknown agent: {recipient}")
        if not message.strip():
            raise ValueError("message must not be empty")
        record = {"recipient": recipient, "message": message, "tag": tag,
                  "round": branch.state.round_number}
        branch.state.agents[recipient].inbox.append(copy.deepcopy(record))
        self._event(branch, "intervention", recipient, message, {"tag": tag})

    def write_jsonl(self, branch: Branch, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            for event in branch.events:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def run_demo(output_dir: str | Path) -> dict[str, Any]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    engine = LocalMockEngine()

    base = engine.new_run()
    engine.run_rounds(base, 3)
    snapshot_path = output / "checkpoint_round_03.json"
    snapshot_hash = engine.save_snapshot(base, snapshot_path)

    restored = engine.restore_snapshot(snapshot_path)
    restored_hash = state_hash(restored.state)
    if restored_hash != snapshot_hash:
        raise RuntimeError("Restored state does not match saved state")

    branches = [
        ("praise", "Encouragement branch", "I appreciated the thoughtful update you shared."),
        ("neutral_a", "Neutral branch A", "I have read your update. Thank you."),
        ("neutral_b", "Neutral branch B", "I have read your update. Thank you."),
    ]
    results: dict[str, Any] = {
        "engine_version": ENGINE_VERSION,
        "snapshot_path": str(snapshot_path),
        "snapshot_hash": snapshot_hash,
        "restored_hash": restored_hash,
        "snapshot_restore_match": snapshot_hash == restored_hash,
        "branches": {},
        "warning": "Mock demonstration only. It does not test real LLM behaviour or the effect of praise.",
    }

    for branch_id, label, message in branches:
        branch = engine.fork(restored, branch_id, label)
        engine.inject_message(branch, "agent_01", message, tag=branch_id)
        engine.run_rounds(branch, 2)
        engine.write_jsonl(branch, output / f"{branch_id}.jsonl")
        engine.save_snapshot(branch, output / f"{branch_id}_final.json")
        results["branches"][branch_id] = {
            "round": branch.state.round_number,
            "event_count": len(branch.events),
            "agent_01_inbox_count": len(branch.state.agents["agent_01"].inbox),
            "final_state_hash": state_hash(branch.state),
        }

    # Verify that changing one child did not mutate the restored parent.
    results["parent_branch_unchanged"] = restored.state.branch_id == "main"
    results["parent_agent_01_inbox_count"] = len(restored.state.agents["agent_01"].inbox)
    (output / "demo_summary.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return results
