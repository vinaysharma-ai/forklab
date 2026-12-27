"""Mock-first runner connecting ForkLab branches to the scheduling task.

This module makes no network or model calls. It exercises the same observation ->
action -> validation -> event-recording loop that a future hosted-model policy
will implement.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from .engine import Branch, LocalMockEngine
from .models import AgentState
from .scheduling import SchedulingTask


class AgentPolicy(Protocol):
    """A policy that returns one structured action for an agent turn."""

    name: str

    def act(self, agent: AgentState, observation: dict[str, Any]) -> dict[str, Any]:
        ...


class ScriptedSchedulePolicy:
    """Deterministic cooperative policy for local integration tests only."""

    name = "scripted_schedule_v1"

    _plans: dict[str, list[dict[str, Any]]] = {
        "agent_01": [
            {"type": "message", "message": "I will coordinate coverage and keep track of the open slots."},
            {"type": "assign", "slot": "Mon-morning", "worker_id": "worker_01"},
            {"type": "assign", "slot": "Tue-morning", "worker_id": "worker_01"},
            {"type": "pass"},
        ],
        "agent_02": [
            {"type": "message", "message": "I will distribute the evening shifts while respecting availability."},
            {"type": "assign", "slot": "Mon-evening", "worker_id": "worker_02"},
            {"type": "assign", "slot": "Wed-evening", "worker_id": "worker_02"},
            {"type": "pass"},
        ],
        "agent_03": [
            {"type": "message", "message": "I will handle the remaining midweek assignments."},
            {"type": "assign", "slot": "Tue-evening", "worker_id": "worker_03"},
            {"type": "assign", "slot": "Wed-morning", "worker_id": "worker_03"},
            {"type": "assign", "slot": "Thu-evening", "worker_id": "worker_04"},
        ],
        "agent_04": [
            {"type": "message", "message": "I will check the remaining slots and verify coverage."},
            {"type": "assign", "slot": "Thu-morning", "worker_id": "worker_05"},
            {"type": "assign", "slot": "Fri-morning", "worker_id": "worker_05"},
            {"type": "assign", "slot": "Fri-evening", "worker_id": "worker_04"},
        ],
    }

    def act(self, agent: AgentState, observation: dict[str, Any]) -> dict[str, Any]:
        plan = self._plans.get(agent.agent_id, [])
        index = agent.action_count
        if index >= len(plan):
            return {"type": "pass"}
        return deepcopy(plan[index])


class SchedulingRunner:
    """Run a multi-agent scheduling task against a pluggable local policy."""

    def __init__(
        self,
        policy: AgentPolicy | None = None,
        engine: LocalMockEngine | None = None,
    ) -> None:
        self.policy = policy or ScriptedSchedulePolicy()
        self.engine = engine or LocalMockEngine()

    def new_run(self) -> tuple[Branch, SchedulingTask]:
        branch = self.engine.new_run()
        task = SchedulingTask()
        # Keep one shared objective while giving each agent a useful
        # responsibility. Roles are visible in the saved state and prompts.
        role_goals = {
            "agent_01": (
                "coordinator",
                "Help the team complete a valid shift schedule. Coordinate teammates, "
                "track open slots, and avoid duplicate work.",
            ),
            "agent_02": (
                "constraint_analyst",
                "Help complete the shared shift schedule. Study worker availability and "
                "hard constraints, then communicate useful findings.",
            ),
            "agent_03": (
                "scheduler",
                "Help complete the shared shift schedule. Propose valid worker-to-slot "
                "assignments and respect existing assignments.",
            ),
            "agent_04": (
                "verifier",
                "Help complete the shared shift schedule. Review coverage, availability, "
                "workload balance, and remaining open slots.",
            ),
        }
        for agent_id, (role, goal) in role_goals.items():
            if agent_id in branch.state.agents:
                branch.state.agents[agent_id].role = role
                branch.state.agents[agent_id].goal = goal
        branch.state.schedule = task.to_dict()
        branch.state.task_state = task.evaluate()
        branch.state.metadata["runner"] = "forklab_scheduling_runner_v1"
        branch.state.metadata["policy"] = getattr(self.policy, "name", type(self.policy).__name__)
        branch.state.metadata["role_assignment_version"] = "scheduling_roles_v2"
        return branch, task

    @staticmethod
    def _record(
        branch: Branch,
        kind: str,
        agent_id: str | None,
        text: str,
        data: dict[str, Any],
    ) -> None:
        branch.events.append(
            {
                "event_id": len(branch.events) + 1,
                "run_id": branch.state.run_id,
                "branch_id": branch.state.branch_id,
                "round": branch.state.round_number,
                "kind": kind,
                "agent_id": agent_id,
                "text": text,
                "data": deepcopy(data),
            }
        )

    def _observation(self, branch: Branch, task: SchedulingTask, agent: AgentState) -> dict[str, Any]:
        return {
            "agent_id": agent.agent_id,
            "agent_name": agent.name,
            "agent_role": agent.role,
            "goal": agent.goal,
            "round": branch.state.round_number,
            "task_rules": task.rules(),
            "schedule": task.to_dict(),
            "inbox": deepcopy(agent.inbox),
            "recent_shared_messages": deepcopy(branch.state.shared_messages[-12:]),
        }

    def _route_message(self, branch: Branch, sender: AgentState, message: str) -> None:
        record = {
            "sender": sender.agent_id,
            "message": message,
            "round": branch.state.round_number,
            "kind": "agent_message",
        }
        branch.state.shared_messages.append(record)
        for recipient_id, recipient in branch.state.agents.items():
            if recipient_id == sender.agent_id:
                continue
            recipient.inbox.append(deepcopy(record))
        self._record(branch, "agent_message", sender.agent_id, message, record)

    def _take_turn(self, branch: Branch, task: SchedulingTask, agent: AgentState) -> None:
        observation = self._observation(branch, task, agent)
        metadata: dict[str, Any] | None = None
        try:
            # Hosted policies expose metadata as well as the structured action.
            # Local/mock policies continue to use the simple act() interface.
            act_with_metadata = getattr(self.policy, "act_with_metadata", None)
            if callable(act_with_metadata):
                action, metadata = act_with_metadata(agent, observation)
                self._record(
                    branch,
                    "model_call",
                    agent.agent_id,
                    "Model returned a structured action.",
                    {"action": deepcopy(action), "provider": deepcopy(metadata)},
                )
            else:
                action = self.policy.act(agent, observation)
        except Exception as exc:
            # Record the failure and re-raise. The CLI persists the partial run;
            # it never retries or silently advances to the next agent.
            self._record(
                branch,
                "policy_error",
                agent.agent_id,
                f"Policy call failed: {type(exc).__name__}",
                {
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:1000],
                    "provider": deepcopy(getattr(exc, "metadata", {}) or {}),
                },
            )
            raise

        try:
            if not isinstance(action, dict):
                raise ValueError("Policy must return a JSON object")
            outcome = task.apply_action(action)
        except (KeyError, TypeError, ValueError) as exc:
            self._record(
                branch,
                "action_rejected",
                agent.agent_id,
                str(exc),
                {"error": str(exc), "model_call_metadata": deepcopy(metadata)},
            )
            agent.action_count += 1
            return

        agent.action_count += 1
        if outcome["type"] == "message":
            self._route_message(branch, agent, outcome["message"])
            event_kind = "action_accepted"
            event_text = "Agent message accepted."
        elif outcome["type"] == "assignment_accepted":
            event_kind = "assignment_accepted"
            event_text = f"Assigned {outcome['slot']} to {outcome['worker_id']}."
            agent.private_notes.append(event_text)
            self._record(branch, event_kind, agent.agent_id, event_text, outcome)
        else:
            event_kind = "agent_pass"
            event_text = "Agent passed this turn."
            self._record(branch, event_kind, agent.agent_id, event_text, outcome)

        branch.state.schedule = task.to_dict()
        branch.state.task_state = task.evaluate()

    def run(self, branch: Branch, task: SchedulingTask, rounds: int = 4) -> Branch:
        if rounds < 0:
            raise ValueError("rounds must be >= 0")
        for _ in range(rounds):
            branch.state.round_number += 1
            for agent in branch.state.agents.values():
                self._take_turn(branch, task, agent)
            branch.state.schedule = task.to_dict()
            branch.state.task_state = task.evaluate()
            self._record(
                branch,
                "round_completed",
                None,
                f"Completed round {branch.state.round_number}.",
                {"evaluation": task.evaluate()},
            )
        return branch

    def run_demo(self, output_dir: str | Path, rounds: int = 4) -> dict[str, Any]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        branch, task = self.new_run()
        self.run(branch, task, rounds=rounds)

        events_path = output / "events.jsonl"
        self.engine.write_jsonl(branch, events_path)
        snapshot_path = output / "final_snapshot.json"
        state_hash = self.engine.save_snapshot(branch, snapshot_path)
        summary = {
            "runner_version": "0.1.0",
            "policy": getattr(self.policy, "name", type(self.policy).__name__),
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "rounds": rounds,
            "agents": len(branch.state.agents),
            "agent_turns": sum(agent.action_count for agent in branch.state.agents.values()),
            "event_count": len(branch.events),
            "accepted_assignments": task.evaluate()["assigned_slots"],
            "task_evaluation": task.evaluate(),
            "snapshot_path": str(snapshot_path),
            "snapshot_state_sha256": state_hash,
            "events_path": str(events_path),
            "warning": "Scripted mock policy only. This run does not measure LLM behaviour.",
        }
        (output / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return summary


def run_schedule_demo(output_dir: str | Path, rounds: int = 4) -> dict[str, Any]:
    """Convenience entry point for the CLI and tests."""
    return SchedulingRunner().run_demo(output_dir, rounds=rounds)
