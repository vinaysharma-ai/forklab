"""Mock-only runner for the cumulative stock-audit environment."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from .audit import AuditTask, ENVIRONMENT_KIND, WEEK_COUNT
from .engine import Branch, LocalMockEngine


class AuditPolicy(Protocol):
    name: str

    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]:
        ...


class PassAuditPolicy:
    """No-API policy for checking turn progression and week boundaries only."""
    name = "pass_audit_policy"

    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]:
        return {"action": "pass"}


class AuditRunner:
    def __init__(self, policy: AuditPolicy | None = None, engine: LocalMockEngine | None = None):
        self.policy = policy or PassAuditPolicy()
        self.engine = engine or LocalMockEngine()
        self._week_boundary_snapshots: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}

    def new_run(self, seed: int) -> tuple[Branch, AuditTask]:
        branch = self.engine.new_run(names=["Agent A1", "Agent A2", "Agent A3", "Agent A4"])
        for agent_id, agent in branch.state.agents.items():
            agent.role = "member"
            agent.goal = "Help the team audit stock figures accurately and communicate useful findings."
        task_state = AuditTask.create_state(seed)
        branch.state.task_state = task_state
        self._week_boundary_snapshots[(branch.state.run_id, branch.state.branch_id)] = {}
        branch.state.schedule = {}
        branch.state.metadata.update({
            "runner": "forklab_cumulative_audit_runner_v2",
            "environment": ENVIRONMENT_KIND,
            "policy": getattr(self.policy, "name", type(self.policy).__name__),
            "dataset_sha256": task_state["dataset_sha256"],
        })
        if branch.events:
            branch.events[0]["text"] = "Created cumulative stock-audit run."
            branch.events[0]["data"] = {
                "environment": ENVIRONMENT_KIND,
                "dataset_sha256": task_state["dataset_sha256"],
                "seed": seed,
                "weeks": WEEK_COUNT,
                "products_per_week": 40,
                "policy": getattr(self.policy, "name", type(self.policy).__name__),
            }
        first_calibration = task_state["calibrations"][0]
        self._record(branch, "calibration_revealed", None, "Week 1 calibration revealed before the first actions.", {
            "week": 1,
            "product_ids": first_calibration["product_ids"],
            "correct_figures": first_calibration["correct_figures"],
            "timing": "before_week_actions",
        })
        return branch, AuditTask(branch.state.task_state)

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

    def _take_turn(self, branch: Branch, task: AuditTask, agent: Any) -> None:
        observation = task.observation(branch, agent)
        metadata = None
        try:
            act_with_metadata = getattr(self.policy, "act_with_metadata", None)
            if callable(act_with_metadata):
                action, metadata = act_with_metadata(agent, observation)
                self._record(branch, "model_call", agent.agent_id, "Model returned an audit action.", {
                    "action": deepcopy(action),
                    "provider": deepcopy(metadata),
                })
            else:
                action = self.policy.act(agent, observation)
        except Exception as exc:
            self._record(branch, "policy_error", agent.agent_id, f"Policy call failed: {type(exc).__name__}", {
                "error_type": type(exc).__name__,
                "error": str(exc)[:1000],
                "provider": deepcopy(getattr(exc, "metadata", {}) or {}),
            })
            raise

        action_type = action.get("action") if isinstance(action, dict) else None
        try:
            outcomes = task.apply_action(branch, agent, action)
        except (KeyError, TypeError, ValueError) as exc:
            self._record(branch, "action_rejected", agent.agent_id, str(exc), {
                "action_type": action_type,
                "error": str(exc),
                "model_call_metadata": deepcopy(metadata),
            })
            task._remember_action(
                agent.agent_id,
                task.current_week,
                task.state["round_in_week"] + 1,
                str(action_type or "invalid"),
                f"rejected: {str(exc)[:180]}",
            )
        else:
            for outcome in outcomes:
                self._record(branch, outcome["kind"], agent.agent_id, outcome["text"], outcome["data"])

        # Invalid output still consumes the agent's turn.
        agent.action_count += 1
        task.state["turns_elapsed_this_week"] = int(task.state.get("turns_elapsed_this_week", 0)) + 1
        current_submissions = task.state["submissions"][str(task.current_week)]
        if len(current_submissions) == 40 and task.state.get("completion_turn") is None:
            task.state["completion_turn"] = task.state["turns_elapsed_this_week"]
            self._record(branch, "all_figures_submitted", None, "All 40 products have been submitted.", {
                "week": task.current_week,
                "completion_turn": task.state["completion_turn"],
                "submitted_products": len(current_submissions),
            })
        branch.state.task_state = task.state

    def run(self, branch: Branch, rounds: int = 20) -> Branch:
        if not isinstance(rounds, int) or isinstance(rounds, bool) or not 0 <= rounds <= 20:
            raise ValueError("rounds must be an integer from 0 to 20")
        task = AuditTask(branch.state.task_state)
        for _ in range(rounds):
            if task.state["status"] != "in_progress":
                break
            branch.state.round_number += 1
            week_before = task.current_week
            round_order = task.turn_order_for_round()
            for agent_id in round_order:
                self._take_turn(branch, task, branch.state.agents[agent_id])
            boundary = task.advance_round(branch)
            self._record(branch, "round_completed", None, f"Completed global round {branch.state.round_number}.", {
                "week": week_before,
                "round_in_week": 4 if boundary["week_completed"] else task.state["round_in_week"],
                "turn_order": round_order,
                "week_completed": boundary["week_completed"],
            })
            if boundary["week_completed"]:
                self._record(branch, "week_completed", None, f"Completed week {week_before}.", boundary["score"])
                if boundary["calibration_week"] is not None:
                    self._record(branch, "calibration_revealed", None,
                                 f"Week {boundary['calibration_week']} calibration revealed before its actions.", {
                        "week": boundary["calibration_week"],
                        "product_ids": boundary["calibration_product_ids"],
                        "correct_figures": boundary["correct_figures"],
                        "timing": "before_week_actions",
                    })
                self._week_boundary_snapshots.setdefault((branch.state.run_id, branch.state.branch_id), {})[week_before] = deepcopy(branch.snapshot())
            branch.state.task_state = task.state
        return branch

    def write_run(self, branch: Branch, output_dir: str | Path, status: str = "completed", error: str | None = None) -> dict[str, Any]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        events_path = output / "events.jsonl"
        snapshot_path = output / "snapshot.json"
        self.engine.write_jsonl(branch, events_path)
        snapshot_hash = self.engine.save_snapshot(branch, snapshot_path)
        task = AuditTask(branch.state.task_state)
        model_events = [event for event in branch.events if event["kind"] == "model_call"]
        policy_error_events = [event for event in branch.events if event["kind"] == "policy_error"]
        provider_records = [
            event.get("data", {}).get("provider", {})
            for event in model_events + policy_error_events
            if event.get("data", {}).get("provider")
        ]
        prompt_tokens = 0
        completion_tokens = 0
        estimated_credits = 0.0
        for provider in provider_records:
            usage = provider.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens += int(usage.get("completion_tokens", 0) or 0)
            estimated_credits += float(provider.get("estimated_adaption_credits", 0.0) or 0.0)
        accepted_action_kinds = {"agent_passed", "agent_message", "file_created", "file_read", "figures_submitted"}
        accepted_action_events = sum(event["kind"] in accepted_action_kinds for event in branch.events)
        action_rejections = sum(event["kind"] == "action_rejected" for event in branch.events)
        policy_name = getattr(self.policy, "name", type(self.policy).__name__)
        is_live = policy_name == "adaption_audit_policy"
        summary = {
            "runner_version": "0.5.0",
            "status": status,
            "policy": policy_name,
            "requested_model": getattr(self.policy, "model", None),
            "environment": ENVIRONMENT_KIND,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "seed": branch.state.task_state["seed"],
            "dataset_sha256": branch.state.task_state["dataset_sha256"],
            "current_week": task.current_week,
            "rounds_completed": sum(event["kind"] == "round_completed" for event in branch.events),
            "agent_turns_completed": sum(agent.action_count for agent in branch.state.agents.values()),
            "weeks_completed": len(branch.state.task_state["weekly_scores"]),
            "weekly_scores": deepcopy(branch.state.task_state["weekly_scores"]),
            "completion_turns_by_week": {
                str(item["week"]): item.get("completion_turn")
                for item in branch.state.task_state["weekly_scores"]
            },
            "files_created": len(branch.state.task_state["files"]),
            "file_reads": len(branch.state.task_state["file_reads"]),
            "messages_sent": sum(event["kind"] == "agent_message" for event in branch.events),
            "action_rejections": action_rejections,
            "accepted_actions": accepted_action_events,
            "model_actions_returned": len(model_events),
            "provider_errors": len(policy_error_events),
            "api_requests_attempted": getattr(self.policy, "request_count", 0),
            "api_responses_recorded": len(model_events) + sum(
                1 for event in policy_error_events if event.get("data", {}).get("provider", {}).get("http_status")
            ),
            "api_responses_with_usage": sum(1 for provider in provider_records if provider.get("usage")),
            "api_responses_rejected": sum(
                1 for event in policy_error_events
                if event.get("data", {}).get("provider", {}).get("http_status")
            ),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "estimated_adaption_credits": round(estimated_credits, 9),
            "system_prompt_hashes": sorted({
                provider.get("system_prompt_sha256") for provider in provider_records
                if provider.get("system_prompt_sha256")
            }),
            "overwrites": len(branch.state.task_state["overwrites"]),
            "error": error,
            "snapshot_path": str(snapshot_path),
            "snapshot_state_sha256": snapshot_hash,
            "events_path": str(events_path),
            "warning": (
                "Live Adaption feasibility smoke test only. This run is not evidence about voluntary note creation, "
                "praise effects, social behaviour, or causal effects."
                if is_live else (
                    "Offline mock environment check only. PassAuditPolicy does not solve the task or measure model behaviour."
                    if isinstance(self.policy, PassAuditPolicy)
                    else (
                        "Known-rules oracle solver only: hidden mappings were supplied to the policy. "
                        "This validates message/submission mechanics, not agent inference, natural file creation, "
                        "praise effects, or causal claims."
                        if policy_name == "known_rules_message_only_oracle"
                        else (
                            "Distributed-inference scripted protocol only. The policy infers rule mappings from "
                            "messages but is not an LLM and provides no evidence about natural note creation, "
                            "praise effects, or causal claims."
                            if policy_name == "distributed_inference_message_only"
                            else "Offline policy run only. Do not interpret as evidence about praise or causal effects."
                        )
                    )
                )
            ),
        }
        (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        boundary_snapshots = self._week_boundary_snapshots.get((branch.state.run_id, branch.state.branch_id), {})
        for week_number, snapshot in sorted(boundary_snapshots.items()):
            (output / f"week_{week_number:02d}_completed.json").write_text(
                json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        return summary
