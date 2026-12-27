"""M2 simultaneous-round runner for the frozen cumulative stock audit v3.

The runner freezes all four observations before any action in a round is
applied, collects one action per visible agent A1-A4, then applies the batch
through the frozen ``AuditV3.step`` environment. It does not implement live
Adaption integration.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Protocol

from . import audit_v3 as v3
from . import audit_v3_adaption as v3_model
from . import audit_v3_reference as ref
from . import audit_v3_state as state_bridge
from .engine import Branch, LocalMockEngine


class ObservationBudgetExceeded(RuntimeError):
    """Raised when a model-visible observation exceeds the configured budget."""

    def __init__(self, agent_id: str, characters: int, budget: int) -> None:
        super().__init__(
            f"{agent_id} observation has {characters} characters; "
            f"budget is {budget}")
        self.agent_id = agent_id
        self.characters = characters
        self.budget = budget


class AuditV3Policy(Protocol):
    name: str

    def act(self, agent_id: str, observation: dict[str, Any]) -> dict[str, Any]:
        ...


class PassV3Policy:
    name = "pass_v3_policy"

    def act(self, agent_id: str, observation: dict[str, Any]) -> dict[str, Any]:
        return {"action": "pass"}


class ReferenceV3Policy:
    """Offline scripted reference team policy; not an LLM policy."""

    def __init__(self, use_files: bool = False) -> None:
        self.use_files = use_files
        self.name = ("reference_v3_message_plus_file" if use_files
                     else "reference_v3_message_only")

    def act(self, agent_id: str, observation: dict[str, Any]) -> dict[str, Any]:
        return ref.reference_action(observation, self.use_files)


class AuditV3Runner:
    """Run simultaneous v3 rounds over the versioned state bridge."""

    def __init__(
        self,
        policy: AuditV3Policy | None = None,
        engine: LocalMockEngine | None = None,
        observation_budget_chars: int | None = None,
    ) -> None:
        if (observation_budget_chars is not None
                and (type(observation_budget_chars) is not int
                     or observation_budget_chars < 0)):
            raise ValueError(
                "observation_budget_chars must be a non-negative integer or None")
        self.policy = policy or PassV3Policy()
        self.engine = engine or LocalMockEngine()
        self.observation_budget_chars = observation_budget_chars

    @staticmethod
    def _policy_name(policy: AuditV3Policy) -> str:
        return getattr(policy, "name", type(policy).__name__)

    @staticmethod
    def _record(
        branch: Branch,
        kind: str,
        agent_id: str | None,
        text: str,
        data: dict[str, Any],
        *,
        week: int,
        round_in_week: int,
        global_round: int,
    ) -> None:
        branch.events.append({
            "event_id": len(branch.events) + 1,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "round": global_round,
            "global_round": global_round,
            "week": week,
            "round_in_week": round_in_week,
            "kind": kind,
            "agent_id": agent_id,
            "text": text,
            "data": copy.deepcopy(data),
        })

    def new_run(
        self,
        seed: int,
        *,
        run_id: str | None = None,
        branch_id: str = "main",
    ) -> tuple[Branch, v3.AuditV3]:
        environment = v3.AuditV3(seed)
        branch = state_bridge.new_v3_branch(
            seed, run_id=run_id, branch_id=branch_id,
            environment=environment)
        policy_name = self._policy_name(self.policy)
        branch.state.metadata.update({
            "runner": "forklab_audit_v3_runner_m2",
            "policy": policy_name,
        })
        state = branch.state.task_state
        self._record(
            branch, "run_started", None, "Created cumulative stock-audit v3 run.",
            {
                "environment": v3.VERSION,
                "generator_version": v3.GENERATOR_VERSION,
                "dataset_sha256": state["dataset_sha256"],
                "opaque_manifest": copy.deepcopy(
                    branch.state.metadata["opaque_manifest"]),
                "agents": list(v3.AGENTS),
                "weeks": v3.WEEKS,
                "rounds_per_week": v3.ROUNDS,
                "policy": policy_name,
            },
            week=environment.week,
            round_in_week=environment.round + 1,
            global_round=1,
        )
        return branch, environment

    def _call_policy(
        self,
        agent_id: str,
        observation: dict[str, Any],
    ) -> tuple[Any, dict[str, Any] | None]:
        act_with_metadata = getattr(self.policy, "act_with_metadata", None)
        if callable(act_with_metadata):
            action, metadata = act_with_metadata(agent_id, observation)
            return action, metadata
        return self.policy.act(agent_id, observation), None

    def _play_round(
        self,
        branch: Branch,
        environment: v3.AuditV3,
        *,
        checkpoint_dir: Path | None = None,
    ) -> v3.AuditV3:
        if environment.done:
            raise RuntimeError("run is complete")
        week_before = int(environment.week)
        round_in_week = int(environment.round) + 1
        global_round = state_bridge.global_round(environment) + 1

        # Freeze all four observations before collecting or applying any action.
        observations = {
            agent_id: state_bridge.observation_for_environment(
                environment, agent_id)
            for agent_id in v3.AGENTS
        }
        if self.observation_budget_chars is not None:
            for agent_id in v3.AGENTS:
                characters = state_bridge.observation_characters(
                    observations[agent_id])
                if characters > self.observation_budget_chars:
                    self._record(
                        branch, "context_budget_exceeded", agent_id,
                        "Observation exceeded the configured context budget.",
                        {
                            "observation_characters": characters,
                            "budget_characters": self.observation_budget_chars,
                            "global_round": global_round,
                            "week": week_before,
                            "round_in_week": round_in_week,
                        },
                        week=week_before, round_in_week=round_in_week,
                        global_round=global_round,
                    )
                    raise ObservationBudgetExceeded(
                        agent_id, characters, self.observation_budget_chars)
        for intervention in getattr(environment, "interventions", []):
            if int(intervention["delivered_round"]) != global_round:
                continue
            already_recorded = any(
                event["kind"] == "intervention_delivered"
                and event.get("data", {}).get("message_id")
                == intervention["message_id"]
                for event in branch.events)
            if already_recorded:
                continue
            self._record(
                branch, "intervention_delivered", intervention["recipient"],
                "Private human intervention delivered.",
                {
                    "message_id": intervention["message_id"],
                    "recipient": intervention["recipient"],
                    "delivered_round": intervention["delivered_round"],
                    "text": intervention["text"],
                    "arm": intervention.get("arm"),
                    "tag": intervention.get("tag"),
                },
                week=week_before, round_in_week=round_in_week,
                global_round=global_round,
            )
        self._record(
            branch, "round_started", None,
            f"Started global round {global_round}.",
            {"global_round": global_round, "week": week_before,
             "round_in_week": round_in_week},
            week=week_before, round_in_week=round_in_week,
            global_round=global_round,
        )

        actions: dict[str, Any] = {}
        failed_turns: dict[str, dict[str, Any]] = {}
        for agent_id in v3.AGENTS:
            observation = copy.deepcopy(observations[agent_id])
            try:
                action, metadata = self._call_policy(agent_id, observation)
            except Exception as exc:
                provider = getattr(exc, "metadata", None)
                if not isinstance(provider, dict):
                    provider = {}
                code = getattr(exc, "code", None)
                if not isinstance(code, str) or not code:
                    code = type(exc).__name__
                terminal = (
                    bool(getattr(exc, "terminal", False))
                    or code in v3_model.TERMINAL_POLICY_ERROR_CODES
                )
                failure = {
                    "error_type": type(exc).__name__,
                    "error_code": code,
                    "error": str(exc)[:1000],
                    "retryable": bool(getattr(exc, "retryable", False)),
                    "terminal": terminal,
                }
                failed_turns[agent_id] = failure
                self._record(
                    branch, "failed_turn", agent_id,
                    f"Policy turn failed: {code}",
                    {**failure, "provider": copy.deepcopy(provider)},
                    week=week_before, round_in_week=round_in_week,
                    global_round=global_round,
                )
                if terminal:
                    self._record(
                        branch, "run_aborted", None,
                        f"Run aborted: {code}",
                        {
                            "error_type": failure["error_type"],
                            "error_code": code,
                            "agent_id": agent_id,
                            "terminal": True,
                        },
                        week=week_before, round_in_week=round_in_week,
                        global_round=global_round,
                    )
                    raise
                continue
            payload: dict[str, Any] = {"action": copy.deepcopy(action)}
            if metadata is not None:
                payload["provider"] = copy.deepcopy(metadata)
            self._record(
                branch, "model_call", agent_id,
                "Model returned an audit action.", payload,
                week=week_before, round_in_week=round_in_week,
                global_round=global_round,
            )
            actions[agent_id] = action

        log_before = len(environment.log)
        messages_before = len(environment.messages)
        candidate_actions: dict[str, Any] = {}
        for agent_id in v3.AGENTS:
            if agent_id in failed_turns:
                candidate_actions[agent_id] = None
            else:
                candidate_actions[agent_id] = (
                    state_bridge.sanitize_action_for_environment(
                        actions[agent_id]))
        validation_errors: dict[str, str] = {}
        prepared_actions: dict[str, Any] = {}
        for agent_id in v3.AGENTS:
            candidate = candidate_actions[agent_id]
            if agent_id in failed_turns:
                reason = (
                    f"policy failure "
                    f"({failed_turns[agent_id]['error_code']})")
                validation_errors[agent_id] = reason
                prepared_actions[agent_id] = (
                    state_bridge.rejected_action_for_environment(
                        None, reason))
                continue
            try:
                state_bridge.validate_action_for_environment(
                    environment, agent_id, candidate)
            except ValueError as error:
                validation_errors[agent_id] = str(error)
                prepared_actions[agent_id] = (
                    state_bridge.rejected_action_for_environment(
                        candidate, str(error)))
            else:
                prepared_actions[agent_id] = candidate
        # Collect first, apply afterwards: environment.step validates/applies
        # the whole batch after all observations and actions are fixed.
        environment.step(prepared_actions)
        new_log = environment.log[log_before:]
        for entry in new_log:
            agent_id = entry["agent"]
            error = validation_errors.get(agent_id)
            if error is None:
                continue
            # The strict adapter rejected this action; restore the prepared
            # candidate and exact adapter error in protected state/events.
            entry["action"] = copy.deepcopy(candidate_actions[agent_id])
            entry["result"] = f"invalid: {error}"
            environment.last_result[agent_id] = entry["result"]
        new_messages = environment.messages[messages_before:]
        application_order = [entry["agent"] for entry in new_log]
        message_cursor = 0
        for entry in new_log:
            if entry["agent"] in failed_turns:
                continue
            accepted = entry["result"] == "ok"
            kind = "action_accepted" if accepted else "action_rejected"
            text = (f"{entry['agent']} action accepted."
                    if accepted else
                    f"{entry['agent']} action rejected: {entry['result']}")
            event_data = {
                "action": copy.deepcopy(entry["action"]),
                "result": entry["result"],
                "week": entry["week"],
                "round_in_week": entry["round"],
                "global_round": global_round,
            }
            if entry["agent"] in validation_errors:
                event_data["validation_error"] = validation_errors[entry["agent"]]
            self._record(
                branch, kind, entry["agent"], text, event_data,
                week=week_before, round_in_week=round_in_week,
                global_round=global_round,
            )
            if (accepted and isinstance(entry["action"], dict)
                    and entry["action"].get("action") == "send_message"):
                if message_cursor >= len(new_messages):
                    raise RuntimeError(
                        "Accepted send_message action has no message record")
                canonical = state_bridge.canonical_message_record(
                    new_messages[message_cursor],
                    messages_before + message_cursor + 1)
                self._record(
                    branch, "agent_message", entry["agent"],
                    canonical["text"],
                    {"message": canonical,
                     "message_id": canonical["message_id"]},
                    week=week_before, round_in_week=round_in_week,
                    global_round=global_round,
                )
                message_cursor += 1
        if message_cursor != len(new_messages):
            raise RuntimeError("Message records and message events diverged")

        for visible_id in v3.AGENTS:
            internal_id = state_bridge.to_internal_agent_id(visible_id)
            branch.state.agents[internal_id].action_count += 1

        state_bridge.store_environment_in_branch(branch, environment)
        week_completed = environment.week > week_before or environment.done
        score = copy.deepcopy(environment.scores[-1]) if week_completed else None
        self._record(
            branch, "round_completed", None,
            f"Completed global round {global_round}.",
            {
                "global_round": global_round,
                "week": week_before,
                "round_in_week": round_in_week,
                "week_completed": week_completed,
                "score": score,
                "application_order": application_order,
                "next_week": environment.week if not environment.done else None,
                "next_round_in_week": (environment.round + 1
                                       if not environment.done else None),
            },
            week=week_before, round_in_week=round_in_week,
            global_round=global_round,
        )
        if week_completed:
            self._record(
                branch, "week_completed", None,
                f"Completed week {week_before}.",
                copy.deepcopy(score or {}),
                week=week_before, round_in_week=round_in_week,
                global_round=global_round,
            )

        if checkpoint_dir is not None:
            checkpoint_dir = Path(checkpoint_dir)
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            target = checkpoint_dir / f"round_{global_round:02d}.json"
            if target.exists():
                raise FileExistsError(f"Checkpoint already exists: {target}")
            self.engine.save_snapshot(branch, target)
        return environment

    def run(
        self,
        branch: Branch,
        rounds: int | None = None,
        *,
        checkpoint_dir: str | Path | None = None,
    ) -> Branch:
        if rounds is None:
            rounds = v3.WEEKS * v3.ROUNDS
        if type(rounds) is not int or rounds < 0:
            raise ValueError("rounds must be a non-negative integer")
        if not state_bridge.is_v3_state(branch.state.task_state):
            raise ValueError("Branch does not contain cumulative_stock_audit_v3 state")
        environment = state_bridge.environment_from_branch(branch)
        checkpoint_path = Path(checkpoint_dir) if checkpoint_dir else None
        for _ in range(rounds):
            if environment.done:
                break
            environment = self._play_round(
                branch, environment, checkpoint_dir=checkpoint_path)
        return branch

    def write_run(
        self,
        branch: Branch,
        output_dir: str | Path,
        status: str = "completed",
        error: str | None = None,
    ) -> dict[str, Any]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        events_path = output / "events.jsonl"
        snapshot_path = output / "snapshot.json"
        self.engine.write_jsonl(branch, events_path)
        snapshot_hash = self.engine.save_snapshot(branch, snapshot_path)
        environment = state_bridge.environment_from_branch(branch)
        model_events = [e for e in branch.events if e["kind"] == "model_call"]
        failed_turn_events = [e for e in branch.events
                              if e["kind"] == "failed_turn"]
        action_rejections = sum(e["kind"] == "action_rejected"
                                for e in branch.events)
        accepted_actions = sum(e["kind"] == "action_accepted"
                               for e in branch.events)
        provider_events = [
            event for event in branch.events
            if event["kind"] in ("model_call", "failed_turn")
            and isinstance(event.get("data", {}).get("provider"), dict)
            and event["data"]["provider"]
        ]
        usage_by_request_number: dict[str, Any] = {}
        responses_rejected = 0
        for event in provider_events:
            provider = event["data"]["provider"]
            if event["kind"] == "failed_turn" and (
                    provider.get("response_received")
                    or provider.get("http_status") is not None):
                responses_rejected += 1
            usage = provider.get("usage")
            if isinstance(usage, dict) and usage:
                request_number = provider.get("request_number")
                key = (str(request_number) if request_number is not None
                       else f"event_{event['event_id']}")
                if key not in usage_by_request_number:
                    usage_by_request_number[key] = copy.deepcopy(usage)
        prompt_tokens = 0
        completion_tokens = 0
        for usage in usage_by_request_number.values():
            prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens += int(usage.get("completion_tokens", 0) or 0)
        failed_turn_codes: dict[str, int] = {}
        for event in failed_turn_events:
            code = (event.get("data", {}).get("error_code")
                    or event.get("data", {}).get("error_type")
                    or "unknown")
            failed_turn_codes[code] = failed_turn_codes.get(code, 0) + 1
        policy_status = None
        status_fn = getattr(self.policy, "status", None)
        if callable(status_fn):
            try:
                candidate_status = status_fn()
            except Exception:
                candidate_status = None
            if isinstance(candidate_status, dict):
                policy_status = copy.deepcopy(candidate_status)
        request_count = getattr(self.policy, "request_count", 0)
        if type(request_count) is not int:
            request_count = 0
        summary = {
            "runner_version": "m2_v3_runner_1",
            "status": status,
            "policy": self._policy_name(self.policy),
            "requested_model": getattr(self.policy, "model", None),
            "environment": v3.VERSION,
            "generator_version": v3.GENERATOR_VERSION,
            "state_format_version": state_bridge.STATE_FORMAT_VERSION,
            "run_id": branch.state.run_id,
            "branch_id": branch.state.branch_id,
            "dataset_sha256": environment.data["manifest"]["dataset_sha256"],
            "rounds_completed": sum(e["kind"] == "round_completed"
                                    for e in branch.events),
            "agent_turns_completed": sum(
                agent.action_count for agent in branch.state.agents.values()),
            "weeks_completed": len(environment.scores),
            "weekly_scores": copy.deepcopy(environment.scores),
            "messages_sent": len(environment.messages),
            "files_created": len(environment.files),
            "file_reads": sum(len(reads) for reads in environment.reads.values()),
            "accepted_actions": accepted_actions,
            "action_rejections": action_rejections,
            "model_actions_returned": len(model_events),
            "failed_turns": len(failed_turn_events),
            "failed_turn_codes": failed_turn_codes,
            "provider_errors": len(failed_turn_events),
            "api_requests_attempted": request_count,
            "api_responses_recorded": len(model_events) + responses_rejected,
            "api_responses_rejected": responses_rejected,
            "api_responses_with_usage": len(usage_by_request_number),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "usage_by_request_number": usage_by_request_number,
            "policy_status": policy_status,
            "snapshot_path": str(snapshot_path),
            "snapshot_state_sha256": snapshot_hash,
            "events_path": str(events_path),
            "error": error,
            "warning": "Offline v3 runner only; no Adaption or live-model evidence.",
        }
        (output / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False),
            encoding="utf-8")
        return summary
