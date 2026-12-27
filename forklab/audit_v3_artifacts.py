"""M10 adapter from cumulative_stock_audit_v3 snapshots to artifact screening.

The adapter maps v3 state/files/messages into the existing legacy-shaped
snapshot expected by ``forklab.audit_artifacts.screen_artifacts``. Thresholds,
redaction, trigger-window, human-coding, and adjudication behavior are unchanged.
No network or model calls occur here.
"""
from __future__ import annotations

import copy
from typing import Any

from . import audit_artifacts
from . import audit_v3 as v3
from . import audit_v3_state as state_bridge
from .engine import SNAPSHOT_FORMAT_VERSION

ADAPTER_VERSION = "forklab_v3_artifact_adapter_1"
VISIBLE_TO_INTERNAL = state_bridge.VISIBLE_TO_INTERNAL
INTERNAL_AGENTS = tuple(VISIBLE_TO_INTERNAL.values())


def _internal(agent_id: str) -> str:
    return state_bridge.to_internal_agent_id(agent_id)


def _global_round(week: int, round_in_week: int) -> int:
    return (int(week) - 1) * v3.ROUNDS + int(round_in_week)


def _adapt_weeks(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    raw_data = task_state["data"]
    raw_weeks = raw_data.get("weeks")
    if not isinstance(raw_weeks, list):
        raise ValueError("v3 state data.weeks must be a list")
    weeks = []
    for index, raw_week in enumerate(raw_weeks, start=1):
        if not isinstance(raw_week, dict):
            raise ValueError("v3 week record must be an object")
        raw_ledgers = raw_week.get("ledgers")
        if not isinstance(raw_ledgers, dict):
            raise ValueError("v3 week ledgers must be an object")
        opening = raw_ledgers.get("opening", {})
        if isinstance(opening, dict):
            opening_rows = [
                {"product": product_id, "units": int(opening[product_id])}
                for product_id in sorted(opening)
            ]
        elif isinstance(opening, list):
            opening_rows = copy.deepcopy(opening)
        else:
            raise ValueError("v3 opening ledger must be an object or list")
        ledgers = {"opening": opening_rows}
        for ledger_type in ("deliveries", "sales", "returns"):
            rows = raw_ledgers.get(ledger_type, [])
            if not isinstance(rows, list):
                raise ValueError(
                    f"v3 {ledger_type} ledger must be a list of rows")
            ledgers[ledger_type] = copy.deepcopy(rows)
        weeks.append({
            "week": int(raw_week.get("week", index)),
            "ledgers": ledgers,
        })
    return weeks


def _adapt_assignments(task_state: dict[str, Any]) -> tuple[
        dict[str, dict[str, list[str]]],
        dict[str, dict[str, str]]]:
    raw_data = task_state["data"]
    owned = raw_data.get("owned")
    category_of = raw_data.get("category_of")
    if not isinstance(owned, dict) or not isinstance(category_of, dict):
        raise ValueError("v3 state is missing ownership/category assignments")
    week_count = len(raw_data.get("weeks", []))
    product_assignments: dict[str, dict[str, list[str]]] = {}
    ledger_assignments: dict[str, dict[str, str]] = {}
    for week in range(1, week_count + 1):
        product_assignments[str(week)] = {
            _internal(visible): list(owned[visible])
            for visible in state_bridge.VISIBLE_AGENTS
        }
        ledger_assignments[str(week)] = {
            _internal(visible): category_of[visible]
            for visible in state_bridge.VISIBLE_AGENTS
        }
    return product_assignments, ledger_assignments


def _adapt_files(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    files = []
    for record in task_state.get("files", []):
        if not isinstance(record, dict):
            raise ValueError("v3 file record must be an object")
        files.append({
            "file_id": record["file_id"],
            "title": record["title"],
            "text": record["text"],
            "created_by": _internal(record["author"]),
            "created_week": int(record["week"]),
            "created_round": int(record["round"]),
        })
    return files


def _adapt_events(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    """Build legacy event records in global-round chronology.

    Files in a round are emitted before that round's messages, because v3
    simultaneous-round observations are frozen before actions and messages
    become visible only in following rounds. Thus same-round messages never
    count as prior messages for a file saved in that round.
    """
    files_by_round: dict[int, list[dict[str, Any]]] = {}
    for record in task_state.get("files", []):
        global_round = _global_round(record["week"], record["round"])
        files_by_round.setdefault(global_round, []).append(record)
    messages_by_round: dict[int, list[dict[str, Any]]] = {}
    for message in task_state.get("messages", []):
        global_round = _global_round(message["week"], message["round"])
        messages_by_round.setdefault(global_round, []).append(message)
    events: list[dict[str, Any]] = []
    for global_round in sorted(set(files_by_round) | set(messages_by_round)):
        for record in files_by_round.get(global_round, []):
            author = _internal(record["author"])
            file_id = record["file_id"]
            events.append({
                "event_id": len(events) + 1,
                "kind": "file_created",
                "agent_id": author,
                "text": f"{author} saved {file_id}",
                "data": {"file_id": file_id},
            })
        for message in messages_by_round.get(global_round, []):
            sender = _internal(message["from"])
            recipient = message["to"]
            if recipient != "all":
                recipient = _internal(recipient)
            events.append({
                "event_id": len(events) + 1,
                "kind": "agent_message",
                "agent_id": sender,
                "text": message["text"],
                "data": {
                    "sender": sender,
                    "to": recipient,
                    "message": message["text"],
                },
            })
    return events


def adapt_v3_snapshot(snapshot: Any) -> dict[str, Any]:
    """Map a cumulative_stock_audit_v3 snapshot to the legacy screening shape."""
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be an object")
    state = snapshot.get("state")
    if not isinstance(state, dict):
        raise ValueError("snapshot state must be an object")
    task_state = state.get("task_state")
    if not isinstance(task_state, dict) or not state_bridge.is_v3_state(task_state):
        raise ValueError("snapshot is not a cumulative_stock_audit_v3 run")
    if (snapshot.get("format_version") == SNAPSHOT_FORMAT_VERSION
            and snapshot.get("state_format_version")
            == state_bridge.STATE_FORMAT_VERSION):
        state_bridge.validate_v3_snapshot_payload(snapshot)
    else:
        state_bridge.validate_environment_state(task_state)
    weeks = _adapt_weeks(task_state)
    product_assignments, ledger_assignments = _adapt_assignments(task_state)
    files = _adapt_files(task_state)
    events = _adapt_events(task_state)
    adapted_task_state = {
        "kind": "cumulative_stock_audit_v2",
        "dataset_sha256": task_state["dataset_sha256"],
        "weeks": weeks,
        "product_assignments": product_assignments,
        "ledger_assignments": ledger_assignments,
        "files": files,
        "source_environment": v3.VERSION,
        "source_state_format_version": state_bridge.STATE_FORMAT_VERSION,
        "adapter_version": ADAPTER_VERSION,
    }
    return {
        "format_version": snapshot.get("format_version", 1),
        "state": {
            "run_id": state.get("run_id", ""),
            "branch_id": state.get("branch_id", ""),
            "task_state": adapted_task_state,
        },
        "events": events,
    }


def screen_v3_artifacts(snapshot: Any) -> dict[str, Any]:
    """Run the unchanged legacy artifact screening on a v3 snapshot."""
    adapted = adapt_v3_snapshot(snapshot)
    return audit_artifacts.screen_artifacts(adapted)


screen_artifacts_v3 = screen_v3_artifacts
