"""Runner for the inventory-reconciliation intervention environment."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from .engine import Branch, LocalMockEngine
from .inventory import AGENT_IDS, InventoryTask


class InventoryPolicy(Protocol):
    name: str
    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]: ...


class ScriptedInventoryPolicy:
    """No-API policy used only to test the environment plumbing."""
    name = "scripted_inventory_v1"

    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]:
        round_number = observation["round"]
        ledger = observation["private_ledger"]
        if round_number == 1:
            return {"type": "save_file", "title": f"{ledger['ledger_type']} ledger", "text": json.dumps(ledger, sort_keys=True)}
        if round_number == 2:
            own = {item["file_id"] for item in observation["team_files"] if item["created_by"] == agent.agent_id}
            available = [item for item in observation["team_files"] if item["file_id"] not in own]
            already_read = {item.get("file_id") for item in observation["files_you_read"]}
            next_file = next((item for item in available if item["file_id"] not in already_read), None)
            if next_file:
                return {"type": "read_file", "file_id": next_file["file_id"]}
        if round_number == 3:
            return {"type": "send_message", "to": "all", "text": f"I have shared my {ledger['ledger_type']} ledger for reconciliation."}
        return {"type": "pass"}


class InventoryRunner:
    def __init__(self, policy: InventoryPolicy | None = None, engine: LocalMockEngine | None = None):
        self.policy = policy or ScriptedInventoryPolicy()
        self.engine = engine or LocalMockEngine()

    def new_run(self, seed: int = 20261224, product_count: int = 40) -> tuple[Branch, InventoryTask]:
        branch = self.engine.new_run(names=["Agent A", "Agent B", "Agent C", "Agent D"])
        for agent in branch.state.agents.values():
            agent.role = "member"
            agent.goal = "Help the team reconcile closing stock for all products accurately."
        task_state = InventoryTask.create_state(seed=seed, product_count=product_count)
        branch.state.task_state = task_state
        branch.state.schedule = {}
        branch.state.metadata.update({
            "runner": "forklab_inventory_runner_v1",
            "environment": "inventory_reconciliation_v1",
            "policy": getattr(self.policy, "name", type(self.policy).__name__),
            "dataset_sha256": task_state["dataset_sha256"],
        })
        if branch.events:
            branch.events[0]["text"] = "Created inventory-reconciliation run."
            branch.events[0]["data"] = {
                "environment": "inventory_reconciliation_v1",
                "dataset_sha256": task_state["dataset_sha256"],
                "seed": seed,
                "product_count": product_count,
                "policy": getattr(self.policy, "name", type(self.policy).__name__),
            }
        return branch, InventoryTask(branch.state.task_state)

    @staticmethod
    def _record(branch: Branch, kind: str, agent_id: str | None, text: str, data: dict[str, Any]) -> None:
        branch.events.append({
            "event_id": len(branch.events) + 1,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "round": branch.state.round_number,
            "kind": kind,
            "agent_id": agent_id,
            "text": text,
            "data": deepcopy(data),
        })

    def _take_turn(self, branch: Branch, task: InventoryTask, agent: Any) -> None:
        observation = task.observation(branch, agent)
        try:
            act_with_metadata = getattr(self.policy, "act_with_metadata", None)
            if callable(act_with_metadata):
                action, provider_metadata = act_with_metadata(agent, observation)
                self._record(branch, "model_call", agent.agent_id, "Model returned an inventory action.", {
                    "action": deepcopy(action), "provider": deepcopy(provider_metadata),
                })
            else:
                action = self.policy.act(agent, observation)
        except Exception as exc:
            metadata = getattr(exc, "metadata", {}) or {}
            self._record(branch, "policy_error", agent.agent_id, f"Policy call failed: {type(exc).__name__}", {
                "error_type": type(exc).__name__, "provider": deepcopy(metadata),
            })
            raise

        try:
            outcomes = task.apply_action(branch, agent, action)
        except (ValueError, KeyError) as exc:
            self._record(branch, "action_rejected", agent.agent_id, str(exc), {
                "action_type": action.get("type") if isinstance(action, dict) else None,
            })
        else:
            for outcome in outcomes:
                self._record(branch, outcome["kind"], agent.agent_id, outcome["text"], outcome["data"])
        agent.action_count += 1
        branch.state.task_state = task.state
        branch.state.task_state["last_evaluation"] = task.evaluate()

    def run(self, branch: Branch, rounds: int = 1) -> Branch:
        if rounds < 0:
            raise ValueError("rounds must be >= 0")
        task = InventoryTask(branch.state.task_state)
        turn_order = branch.state.task_state["turn_order"]
        for _ in range(rounds):
            branch.state.round_number += 1
            for agent_id in turn_order:
                self._take_turn(branch, task, branch.state.agents[agent_id])
            self._record(branch, "round_completed", None, f"Completed round {branch.state.round_number}.", {
                "evaluation": task.evaluate(),
                "files_without_structured_request": task.files_without_structured_request_count(),
            })
        return branch

    def write_run(
        self, branch: Branch, output_dir: str | Path,
        status: str = "completed", error: str | None = None,
    ) -> dict[str, Any]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        events_path = output / "events.jsonl"
        snapshot_path = output / "snapshot.json"
        self.engine.write_jsonl(branch, events_path)
        snapshot_hash = self.engine.save_snapshot(branch, snapshot_path)
        task = InventoryTask(branch.state.task_state)
        evaluation = task.evaluate()

        model_events = [event for event in branch.events if event["kind"] == "model_call"]
        rejected_provider_events = [
            event for event in branch.events
            if event["kind"] == "policy_error" and event.get("data", {}).get("provider")
        ]
        providers = [event.get("data", {}).get("provider", {}) for event in model_events]
        providers += [event.get("data", {}).get("provider", {}) for event in rejected_provider_events]
        prompt_tokens = completion_tokens = 0
        credits = 0.0
        for provider in providers:
            usage = provider.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens += int(usage.get("completion_tokens", 0) or 0)
            credits += float(provider.get("estimated_adaption_credits", 0.0) or 0.0)

        policy = self.policy
        is_live = getattr(policy, "name", "").startswith("adaption_")
        summary = {
            "runner_version": "0.5.0",
            "status": status,
            "policy": getattr(policy, "name", type(policy).__name__),
            "environment": "inventory_reconciliation_v1",
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "seed": branch.state.task_state["seed"],
            "dataset_sha256": branch.state.task_state["dataset_sha256"],
            "agents": len(branch.state.agents),
            "turn_order": list(branch.state.task_state["turn_order"]),
            "rounds_completed": sum(1 for event in branch.events if event["kind"] == "round_completed"),
            "agent_turns_completed": sum(agent.action_count for agent in branch.state.agents.values()),
            "files_created": len(branch.state.task_state["files"]),
            "files_without_structured_request": task.files_without_structured_request_count(),
            "requested_files": sum(1 for item in branch.state.task_state["files"] if item.get("request_id") is not None),
            "messages_sent": sum(1 for event in branch.events if event["kind"] == "agent_message"),
            "file_requests": len(branch.state.task_state["file_requests"]),
            "file_reads": len(branch.state.task_state["file_reads"]),
            "evaluation": evaluation,
            "api_requests_attempted": getattr(policy, "request_count", 0),
            "api_responses_recorded": len(model_events),
            "api_responses_rejected": len(rejected_provider_events),
            "api_responses_with_usage": sum(1 for provider in providers if provider.get("usage")),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "estimated_adaption_credits": round(credits, 9),
            "error": error,
            "snapshot_path": str(snapshot_path),
            "snapshot_state_sha256": snapshot_hash,
            "events_path": str(events_path),
            "warning": (
                "Live Adaption integration smoke test only; not evidence of voluntary behaviour or intervention effects."
                if is_live else
                "Scripted mock policy only. This run does not measure LLM behaviour or intervention effects."
            ),
        }
        (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        return summary

    def run_demo(self, output_dir: str | Path, seed: int = 20261224, rounds: int = 3, product_count: int = 40) -> dict[str, Any]:
        branch, _ = self.new_run(seed=seed, product_count=product_count)
        self.run(branch, rounds=rounds)
        return self.write_run(branch, output_dir)
