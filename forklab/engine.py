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
LEGACY_SNAPSHOT_FORMAT_VERSION = 1
SNAPSHOT_FORMAT_VERSION = 2


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def state_hash(state: WorldState) -> str:
    return hashlib.sha256(canonical_json(state.to_dict()).encode("utf-8")).hexdigest()


def events_hash(events: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        canonical_json(events).encode("utf-8")).hexdigest()


def _is_v3_world_state(state: WorldState) -> bool:
    task_state = state.task_state if isinstance(state.task_state, dict) else {}
    if not isinstance(task_state.get("state_format_version"), str):
        return False
    from . import audit_v3_state as state_bridge
    return state_bridge.is_v3_state(task_state)


def _v3_event_context(state: WorldState) -> dict[str, int] | None:
    if not _is_v3_world_state(state):
        return None
    from . import audit_v3_state as state_bridge
    task_state = state.task_state
    week = int(task_state.get("week", 1))
    rnd = int(task_state.get("round", 0))
    done = week > state_bridge.v3.WEEKS or int(state.round_number) >= (
        state_bridge.v3.WEEKS * state_bridge.v3.ROUNDS)
    return {
        "global_round": int(state.round_number),
        "week": min(max(week, 1), state_bridge.v3.WEEKS),
        "round_in_week": (
            state_bridge.v3.ROUNDS if done
            else min(max(rnd + 1, 1), state_bridge.v3.ROUNDS)),
    }


def _v3_snapshot_metadata(state: WorldState) -> tuple[str, dict[str, Any], str] | None:
    if not _is_v3_world_state(state):
        return None
    from . import audit_v3_state as state_bridge
    task_state = state.task_state
    context = state.metadata.get("manifest_context")
    manifest = state_bridge.protected_manifest(
        task_state,
        manifest_context=context if isinstance(context, dict) else None,
    )
    return (
        task_state["state_format_version"],
        manifest,
        state_bridge.manifest_sha256(manifest),
    )


def validate_event_records(
    events: Any,
    state_dict: dict[str, Any],
    *,
    v3_context: bool = False,
) -> None:
    """Validate append-only event ordering and identity before restore."""
    if not isinstance(events, list):
        raise ValueError("Snapshot events must be a list")
    allowed_branch_ids = {state_dict.get("branch_id")}
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Snapshot event must be an object")
        if event.get("kind") == "branch_created":
            data = event.get("data")
            if isinstance(data, dict) and isinstance(
                    data.get("parent_branch_id"), str):
                allowed_branch_ids.add(data["parent_branch_id"])
    required = {
        "event_id", "run_id", "branch_id", "round", "kind",
        "agent_id", "text", "data",
    }
    if v3_context:
        required |= {"global_round", "week", "round_in_week"}
    for index, event in enumerate(events, start=1):
        if not isinstance(event, dict):
            raise ValueError("Snapshot event must be an object")
        missing = sorted(required - set(event))
        if missing:
            raise ValueError(
                f"Snapshot event {index} missing fields: {missing}")
        if type(event["event_id"]) is not int or event["event_id"] != index:
            raise ValueError(
                "Snapshot event IDs must be contiguous unique integers starting at 1")
        if event["run_id"] != state_dict.get("run_id"):
            raise ValueError(
                f"Snapshot event {index} run_id does not match state")
        branch_id = event["branch_id"]
        if not isinstance(branch_id, str) or not branch_id:
            raise ValueError(f"Snapshot event {index} branch_id is invalid")
        if branch_id not in allowed_branch_ids:
            raise ValueError(
                f"Snapshot event {index} branch_id does not match branch history")
        if type(event["round"]) is not int:
            raise ValueError(f"Snapshot event {index} round must be an integer")
        if not isinstance(event["kind"], str) or not event["kind"]:
            raise ValueError(f"Snapshot event {index} kind is invalid")
        if event["agent_id"] is not None and not isinstance(
                event["agent_id"], str):
            raise ValueError(
                f"Snapshot event {index} agent_id must be a string or null")
        if not isinstance(event["text"], str):
            raise ValueError(f"Snapshot event {index} text must be a string")
        if not isinstance(event["data"], dict):
            raise ValueError(f"Snapshot event {index} data must be an object")
        if v3_context:
            for key in ("global_round", "week", "round_in_week"):
                if type(event[key]) is not int:
                    raise ValueError(
                        f"Snapshot event {index} {key} must be an integer")


@dataclass
class Branch:
    state: WorldState
    events: list[dict[str, Any]]
    parent_snapshot_hash: str | None = None

    def snapshot(self) -> dict[str, Any]:
        v3_metadata = _v3_snapshot_metadata(self.state)
        return {
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "engine_version": ENGINE_VERSION,
            "state_format_version": (
                v3_metadata[0] if v3_metadata is not None else None),
            "state": self.state.to_dict(),
            "events": copy.deepcopy(self.events),
            "event_count": len(self.events),
            "parent_snapshot_hash": self.parent_snapshot_hash,
            "state_sha256": state_hash(self.state),
            "events_sha256": events_hash(self.events),
            "protected_manifest": (
                copy.deepcopy(v3_metadata[1])
                if v3_metadata is not None else None),
            "protected_manifest_sha256": (
                v3_metadata[2] if v3_metadata is not None else None),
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
        event = {
            "event_id": len(branch.events) + 1,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "round": branch.state.round_number,
            "kind": kind,
            "agent_id": agent_id,
            "text": text,
            "data": copy.deepcopy(data),
        }
        context = _v3_event_context(branch.state)
        if context is not None:
            event.update(context)
        branch.events.append(event)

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

    @staticmethod
    def _restore_legacy_snapshot(payload: dict[str, Any]) -> Branch:
        raw_state = payload.get("state")
        if not isinstance(raw_state, dict):
            raise ValueError("Snapshot state must be an object")
        events = payload.get("events")
        if not isinstance(events, list):
            raise ValueError("Snapshot events must be a list")
        actual_hash = hashlib.sha256(
            canonical_json(raw_state).encode("utf-8")).hexdigest()
        if actual_hash != payload.get("state_sha256"):
            raise ValueError("Snapshot state hash mismatch; file may be corrupted")
        state = WorldState.from_dict(raw_state)
        return Branch(
            state=state,
            events=copy.deepcopy(events),
            parent_snapshot_hash=actual_hash,
        )

    @staticmethod
    def _restore_v2_snapshot(payload: dict[str, Any]) -> Branch:
        if "state_format_version" not in payload:
            raise ValueError("Snapshot missing state_format_version")
        raw_state = payload.get("state")
        if not isinstance(raw_state, dict):
            raise ValueError("Snapshot state must be an object")
        events = payload.get("events")
        if not isinstance(events, list):
            raise ValueError("Snapshot events must be a list")
        if "event_count" not in payload or type(payload.get("event_count")) is not int:
            raise ValueError("Snapshot missing integer event_count")
        if payload["event_count"] != len(events):
            raise ValueError("Snapshot event_count does not match events length")
        if "parent_snapshot_hash" not in payload:
            raise ValueError("Snapshot missing parent_snapshot_hash")
        parent_hash = payload.get("parent_snapshot_hash")
        if parent_hash is not None and not isinstance(parent_hash, str):
            raise ValueError("Snapshot parent_snapshot_hash must be null or a string")
        actual_state_hash = hashlib.sha256(
            canonical_json(raw_state).encode("utf-8")).hexdigest()
        if actual_state_hash != payload.get("state_sha256"):
            raise ValueError("Snapshot state hash mismatch; file may be corrupted")
        if not isinstance(payload.get("events_sha256"), str):
            raise ValueError("Snapshot missing events_sha256")
        actual_events_hash = events_hash(events)
        if actual_events_hash != payload.get("events_sha256"):
            raise ValueError("Snapshot events hash mismatch; file may be corrupted")
        task_state = raw_state.get("task_state")
        state_bridge = None
        if (isinstance(task_state, dict)
                and (task_state.get("environment")
                     or "state_format_version" in task_state)):
            from . import audit_v3_state as candidate_bridge
            if (candidate_bridge.is_v3_state(task_state)
                    or task_state.get("environment")
                    == candidate_bridge.v3.VERSION):
                state_bridge = candidate_bridge
        is_v3 = state_bridge is not None
        if is_v3:
            if payload.get("state_format_version") != task_state.get(
                    "state_format_version"):
                raise ValueError(
                    "Snapshot state_format_version does not match state")
            state_bridge.validate_v3_snapshot_payload(
                payload,
                hashes_verified=True,
            )
        else:
            if payload.get("state_format_version") is not None:
                raise ValueError(
                    "Unsupported snapshot state_format_version for legacy state")
            if payload.get("protected_manifest") is not None or payload.get(
                    "protected_manifest_sha256") is not None:
                raise ValueError(
                    "Legacy snapshot must not contain v3 protected manifest")
        validate_event_records(events, raw_state, v3_context=is_v3)
        state = WorldState.from_dict(raw_state)
        return Branch(
            state=state,
            events=copy.deepcopy(events),
            parent_snapshot_hash=parent_hash,
        )

    def restore_snapshot(self, path: str | Path) -> Branch:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Snapshot could not be read: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("Snapshot must be a JSON object")
        version = payload.get("format_version")
        if version == LEGACY_SNAPSHOT_FORMAT_VERSION:
            return self._restore_legacy_snapshot(payload)
        if version == SNAPSHOT_FORMAT_VERSION:
            return self._restore_v2_snapshot(payload)
        raise ValueError(f"Unsupported snapshot format_version: {version!r}")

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
