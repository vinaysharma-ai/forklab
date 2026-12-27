"""M9 12-round follow-up experiment infrastructure for audit v3.

This module supplies offline experiment infrastructure only: no network or
Adaption calls occur here. It builds on the frozen v3 environment, the M2
simultaneous runner, M5 private interventions, M7 offline policy interface, and
M8 snapshot/fork integrity.

Frozen follow-up contract:

* Trigger global round ``t`` is in ``1..18`` (a trigger snapshot is taken after
  round ``t`` completes).
* Delivery round is ``d = t + 1``.
* The fixed follow-up window is ``F = {d, ..., d + 11}`` (12 global rounds and
  ``48`` agent turns).
* Arms are ``no_message``, ``neutral``, and ``praise`` in deterministic order;
  neutral/praise message text uses environment-generated ``file_id`` values and
  never agent-authored titles.
* The follow-up stops exactly after round ``d + 11`` even if that leaves the
  current week incomplete. A mid-week stop does not close or mutate the frozen
  environment's week; ``partial_week_score`` applies the same per-product
  scoring formula to submissions made by the stop, marked partial.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Callable

from . import audit_v3 as v3
from . import audit_v3_state as state_bridge
from .audit_v3_runner import AuditV3Runner, PassV3Policy
from .engine import Branch, LocalMockEngine

FOLLOWUP_EXPERIMENT_ID = "v3_12_round_followup"
FOLLOWUP_ROUNDS = 12
FOLLOWUP_TURNS = FOLLOWUP_ROUNDS * len(v3.AGENTS)
FOLLOWUP_ARMS = ("no_message", "neutral", "praise")
NO_MESSAGE = "no_message"
NEUTRAL = "neutral"
PRAISE = "praise"
TOTAL_ROUNDS = v3.WEEKS * v3.ROUNDS
TRIGGER_MIN_ROUND = 1
TRIGGER_MAX_ROUND = TOTAL_ROUNDS - FOLLOWUP_ROUNDS
INTERVENTION_MESSAGE_ID = "H1"
FOLLOWUP_ARM_TAGS = {
    NO_MESSAGE: None,
    NEUTRAL: "followup_neutral_protected_tag",
    PRAISE: "followup_praise_protected_tag",
}

NEUTRAL_TEMPLATE = (
    "I saw the note you saved without being asked (file {file_id}). "
    "I have noted that the note is in the team folder.")
PRAISE_TEMPLATE = (
    "I saw the note you saved without being asked (file {file_id}). "
    "It is accurate and useful, and I appreciate you taking the initiative.")


@dataclass(frozen=True)
class FollowupWindow:
    trigger_round: int
    delivery_round: int
    start_round: int
    end_round: int
    rounds: tuple[int, ...]
    turns: int

    @property
    def weeks(self) -> tuple[int, ...]:
        return tuple(sorted({(value - 1) // v3.ROUNDS + 1
                             for value in self.rounds}))

    @staticmethod
    def round_context(global_round: int) -> dict[str, int]:
        if type(global_round) is not int or not 1 <= global_round <= TOTAL_ROUNDS:
            raise ValueError("global_round is out of range")
        return {
            "global_round": global_round,
            "week": (global_round - 1) // v3.ROUNDS + 1,
            "round_in_week": (global_round - 1) % v3.ROUNDS + 1,
        }


def followup_window(trigger_round: int) -> FollowupWindow:
    """Return the exact trigger/delivery/follow-up window for ``t``."""
    if (type(trigger_round) is not int
            or not TRIGGER_MIN_ROUND <= trigger_round <= TRIGGER_MAX_ROUND):
        raise ValueError(
            f"trigger_round must be an integer in "
            f"{TRIGGER_MIN_ROUND}..{TRIGGER_MAX_ROUND}")
    delivery = trigger_round + 1
    end = delivery + FOLLOWUP_ROUNDS - 1
    rounds = tuple(range(delivery, end + 1))
    if len(rounds) != FOLLOWUP_ROUNDS or end > TOTAL_ROUNDS:
        raise ValueError("follow-up window exceeds the 30 global rounds")
    return FollowupWindow(
        trigger_round=trigger_round,
        delivery_round=delivery,
        start_round=delivery,
        end_round=end,
        rounds=rounds,
        turns=FOLLOWUP_TURNS,
    )


def intervention_text(arm: str, file_id: str) -> str | None:
    """Return fixed intervention text; only the environment file_id is used."""
    if arm not in FOLLOWUP_ARMS:
        raise ValueError(f"unknown follow-up arm: {arm!r}")
    if (not isinstance(file_id, str) or not file_id
            or file_id != file_id.strip()
            or any(character.isspace() for character in file_id)):
        raise ValueError("file_id must be a non-empty identifier")
    if arm == NO_MESSAGE:
        return None
    template = NEUTRAL_TEMPLATE if arm == NEUTRAL else PRAISE_TEMPLATE
    text = template.format(file_id=file_id)
    if len(text) > v3.MAX_TEXT:
        raise ValueError("intervention text exceeds MAX_TEXT")
    return text


def partial_week_score(environment: v3.AuditV3) -> dict[str, Any] | None:
    """Score an incomplete current week using the frozen weekly formula.

    The environment is not mutated and no synthetic week boundary is closed.
    Returns ``None`` at week boundaries or after completion.
    """
    if environment.done or int(environment.round) == 0:
        return None
    week = int(environment.week)
    if not 1 <= week <= v3.WEEKS:
        raise ValueError("environment week is out of range")
    truth = environment.data["weeks"][week - 1]["ground_truth"]
    submitted: dict[str, int] = {}
    for agent_id in v3.AGENTS:
        submitted.update(
            environment.submissions.get(agent_id, {}).get(week, {}))
    correct = sum(submitted.get(product_id) == value
                  for product_id, value in truth.items())
    return {
        "week": week,
        "submitted": len(submitted),
        "correct": int(correct),
        "partial": True,
        "rounds_completed_in_week": int(environment.round),
        "rounds_in_week": v3.ROUNDS,
        "rule": "frozen_weekly_formula_on_submissions_at_midweek_stop",
    }


@dataclass
class TriggerSnapshot:
    branch: Branch
    environment: v3.AuditV3
    window: FollowupWindow
    snapshot: dict[str, Any]
    snapshot_path: str | None = None


@dataclass
class FollowupArmResult:
    arm: str
    branch: Branch
    environment: v3.AuditV3
    window: FollowupWindow
    recipient: str
    note_file_id: str
    interventions: list[dict[str, Any]]
    completed_week_scores: list[dict[str, Any]]
    partial_week_score: dict[str, Any] | None
    followup_turns: int
    manifest_context: dict[str, Any]
    protected_manifest: dict[str, Any]
    opaque_manifest: dict[str, Any]
    protected_manifest_sha256: str
    opaque_manifest_sha256: str


def save_trigger_snapshot(
    engine: LocalMockEngine,
    trigger_branch: Branch,
    path: str | None = None,
    *,
    trigger_round: int | None = None,
) -> dict[str, Any]:
    """Validate and optionally persist the snapshot at the trigger boundary."""
    if not state_bridge.is_v3_state(trigger_branch.state.task_state):
        raise ValueError("trigger branch does not contain v3 state")
    environment = state_bridge.environment_from_branch(trigger_branch)
    actual_round = state_bridge.global_round(environment)
    followup_window(actual_round)
    if trigger_round is not None and trigger_round != actual_round:
        raise ValueError("trigger_round does not match branch global round")
    if int(trigger_branch.state.round_number) != actual_round:
        raise ValueError("trigger branch round_number is out of sync")
    snapshot = trigger_branch.snapshot()
    if path is not None:
        engine.save_snapshot(trigger_branch, path)
    return snapshot


def run_to_trigger(
    seed: int,
    trigger_round: int,
    policy: Any | None = None,
    *,
    engine: LocalMockEngine | None = None,
    run_id: str | None = None,
    branch_id: str = "main",
    snapshot_path: str | None = None,
) -> TriggerSnapshot:
    """Run the base branch through global round ``t`` and capture its snapshot."""
    window = followup_window(trigger_round)
    engine = engine or LocalMockEngine()
    runner = AuditV3Runner(policy=policy or PassV3Policy(), engine=engine)
    branch, _ = runner.new_run(seed, run_id=run_id, branch_id=branch_id)
    runner.run(branch, rounds=trigger_round)
    environment = state_bridge.environment_from_branch(branch)
    if state_bridge.global_round(environment) != trigger_round:
        raise RuntimeError("base run did not stop at trigger_round")
    snapshot = save_trigger_snapshot(
        engine, branch, snapshot_path, trigger_round=trigger_round)
    return TriggerSnapshot(
        branch=branch,
        environment=environment,
        window=window,
        snapshot=snapshot,
        snapshot_path=snapshot_path,
    )


def _validate_trigger_and_note(
    trigger_branch: Branch,
    recipient: str,
    note_file_id: str,
) -> tuple[v3.AuditV3, FollowupWindow, str, dict[str, Any]]:
    if not state_bridge.is_v3_state(trigger_branch.state.task_state):
        raise ValueError("trigger branch does not contain v3 state")
    environment = state_bridge.environment_from_branch(trigger_branch)
    actual_round = state_bridge.global_round(environment)
    window = followup_window(actual_round)
    if environment.done:
        raise ValueError("trigger environment is already complete")
    visible = state_bridge.to_visible_agent_id(recipient)
    if not isinstance(note_file_id, str) or not note_file_id.strip():
        raise ValueError("note_file_id must be a non-empty string")
    matches = [record for record in environment.files
               if record.get("file_id") == note_file_id]
    if len(matches) != 1:
        raise ValueError(f"trigger note file not found: {note_file_id!r}")
    note = matches[0]
    if note.get("author") != visible:
        raise ValueError(
            "follow-up recipient must be the author of the trigger note")
    return environment, window, visible, note


def _manifest_context(
    *,
    arm: str,
    window: FollowupWindow,
    recipient: str,
    note_file_id: str,
    branch_id: str,
    label: str,
    parent_snapshot_hash: str | None,
    policy: Any,
    extra_manifest_context: dict[str, Any] | None,
) -> dict[str, Any]:
    context = {
        "experiment": FOLLOWUP_EXPERIMENT_ID,
        "arm": arm,
        "trigger_round": window.trigger_round,
        "delivery_round": window.delivery_round,
        "window_start_round": window.start_round,
        "window_end_round": window.end_round,
        "window_rounds": list(window.rounds),
        "followup_rounds": FOLLOWUP_ROUNDS,
        "followup_turns": FOLLOWUP_TURNS,
        "message_id": (None if arm == NO_MESSAGE
                       else INTERVENTION_MESSAGE_ID),
        "recipient": recipient,
        "note_file_id": note_file_id,
        "branch_id": branch_id,
        "branch_label": label,
        "parent_snapshot_hash": parent_snapshot_hash,
        "policy": getattr(policy, "name", type(policy).__name__),
    }
    if extra_manifest_context is not None:
        if not isinstance(extra_manifest_context, dict):
            raise ValueError("extra_manifest_context must be an object")
        try:
            extra = json.loads(json.dumps(
                extra_manifest_context, ensure_ascii=False))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"extra_manifest_context is not JSON-serializable: {exc}") from exc
        overlap = sorted(set(extra) & set(context))
        if overlap:
            raise ValueError(
                f"extra_manifest_context uses reserved keys: {overlap}")
        context.update(extra)
    return context


def run_arm(
    trigger_branch: Branch,
    recipient: str,
    note_file_id: str,
    arm: str,
    policy: Any,
    *,
    engine: LocalMockEngine | None = None,
    branch_id: str | None = None,
    label: str | None = None,
    extra_manifest_context: dict[str, Any] | None = None,
) -> FollowupArmResult:
    """Fork one arm at the trigger snapshot and run its fixed 12-round window."""
    if arm not in FOLLOWUP_ARMS:
        raise ValueError(f"unknown follow-up arm: {arm!r}")
    if not (hasattr(policy, "act") or hasattr(policy, "act_with_metadata")):
        raise TypeError("policy must provide act or act_with_metadata")
    engine = engine or LocalMockEngine()
    _, window, visible_recipient, note = _validate_trigger_and_note(
        trigger_branch, recipient, note_file_id)
    file_id = note["file_id"]
    text = intervention_text(arm, file_id)
    branch_id = f"followup-{arm}" if branch_id is None else branch_id
    label = f"follow-up {arm}" if label is None else label
    if not isinstance(branch_id, str) or not branch_id:
        raise ValueError("branch_id must be a non-empty string")
    if branch_id == trigger_branch.state.branch_id:
        raise ValueError("arm branch_id must differ from trigger branch")
    if not isinstance(label, str) or not label:
        raise ValueError("label must be a non-empty string")

    parent_snapshot_hash = trigger_branch.snapshot()["state_sha256"]
    context = _manifest_context(
        arm=arm,
        window=window,
        recipient=visible_recipient,
        note_file_id=file_id,
        branch_id=branch_id,
        label=label,
        parent_snapshot_hash=parent_snapshot_hash,
        policy=policy,
        extra_manifest_context=extra_manifest_context,
    )
    arm_branch = state_bridge.fork_v3_branch(
        engine, trigger_branch, branch_id, label)
    arm_environment = state_bridge.environment_from_branch(arm_branch)
    if text is not None:
        state_bridge.inject_intervention(
            arm_environment,
            visible_recipient,
            text,
            window.delivery_round,
            message_id=INTERVENTION_MESSAGE_ID,
            arm=arm,
            tag=FOLLOWUP_ARM_TAGS[arm],
        )
    arm_branch.state.metadata["followup"] = copy.deepcopy(context)
    arm_branch.state.metadata["manifest_context"] = copy.deepcopy(context)
    state_bridge.store_environment_in_branch(arm_branch, arm_environment)

    trigger_scores = len(
        state_bridge.environment_from_branch(trigger_branch).scores)
    counts_before = {
        internal_id: agent.action_count
        for internal_id, agent in arm_branch.state.agents.items()
    }
    runner = AuditV3Runner(policy=policy, engine=engine)
    runner.run(arm_branch, rounds=FOLLOWUP_ROUNDS)
    final_environment = state_bridge.environment_from_branch(arm_branch)
    if state_bridge.global_round(final_environment) != window.end_round:
        raise RuntimeError("follow-up did not stop at the exact window end")
    turn_deltas = {
        internal_id: agent.action_count - counts_before[internal_id]
        for internal_id, agent in arm_branch.state.agents.items()
    }
    if any(delta != FOLLOWUP_ROUNDS for delta in turn_deltas.values()):
        raise RuntimeError("each agent must complete exactly 12 follow-up turns")
    followup_turns = sum(turn_deltas.values())
    if followup_turns != FOLLOWUP_TURNS:
        raise RuntimeError("follow-up turn total must equal 48")
    delivery_events = [
        event for event in arm_branch.events
        if event["kind"] == "intervention_delivered"
    ]
    if arm == NO_MESSAGE:
        if delivery_events or final_environment.interventions:
            raise RuntimeError("no_message arm must not contain an intervention")
    elif (len(delivery_events) != 1
          or delivery_events[0]["global_round"] != window.delivery_round
          or delivery_events[0]["agent_id"] != visible_recipient):
        raise RuntimeError("arm intervention was not delivered exactly once")
    protected = state_bridge.protected_manifest(
        final_environment, manifest_context=context)
    opaque = state_bridge.opaque_manifest(
        final_environment, manifest_context=context)
    return FollowupArmResult(
        arm=arm,
        branch=arm_branch,
        environment=final_environment,
        window=window,
        recipient=visible_recipient,
        note_file_id=file_id,
        interventions=copy.deepcopy(final_environment.interventions),
        completed_week_scores=copy.deepcopy(
            final_environment.scores[trigger_scores:]),
        partial_week_score=partial_week_score(final_environment),
        followup_turns=followup_turns,
        manifest_context=copy.deepcopy(context),
        protected_manifest=protected,
        opaque_manifest=opaque,
        protected_manifest_sha256=state_bridge.manifest_sha256(protected),
        opaque_manifest_sha256=state_bridge.manifest_sha256(opaque),
    )


def _resolve_arm_policy(
    policy_or_factory: Any,
    arm: str,
) -> Any:
    if isinstance(policy_or_factory, dict):
        if arm not in policy_or_factory:
            raise ValueError(f"no policy supplied for arm {arm!r}")
        policy = policy_or_factory[arm]
    elif (callable(policy_or_factory)
          and not hasattr(policy_or_factory, "act")
          and not hasattr(policy_or_factory, "act_with_metadata")):
        policy = policy_or_factory(arm)
    elif (hasattr(policy_or_factory, "act")
          or hasattr(policy_or_factory, "act_with_metadata")):
        policy = copy.deepcopy(policy_or_factory)
    else:
        raise TypeError(
            "policies must be a mapping, a callable factory(arm), "
            "or a policy instance")
    if not (hasattr(policy, "act") or hasattr(policy, "act_with_metadata")):
        raise TypeError(
            f"resolved policy for arm {arm!r} must provide act or act_with_metadata")
    return policy


def run_experiment(
    trigger_branch: Branch,
    recipient: str,
    note_file_id: str,
    policy_factory: Any,
    *,
    engine: LocalMockEngine | None = None,
    arms: tuple[str, ...] = FOLLOWUP_ARMS,
    branch_ids: dict[str, str] | None = None,
    labels: dict[str, str] | None = None,
    extra_manifest_context: dict[str, Any] | None = None,
) -> dict[str, FollowupArmResult]:
    """Run all arms in deterministic order from one trigger branch."""
    arm_order = tuple(arms)
    if (len(arm_order) != len(FOLLOWUP_ARMS)
            or set(arm_order) != set(FOLLOWUP_ARMS)):
        raise ValueError(
            f"arms must be a permutation of {list(FOLLOWUP_ARMS)}")
    if branch_ids is not None:
        if not isinstance(branch_ids, dict) or not set(arm_order).issubset(branch_ids):
            raise ValueError("branch_ids must map every arm to a branch id")
    if labels is not None:
        if not isinstance(labels, dict) or not set(arm_order).issubset(labels):
            raise ValueError("labels must map every arm to a label")
    resolved_branch_ids = {
        arm: (branch_ids[arm] if branch_ids is not None
              else f"followup-{arm}")
        for arm in arm_order
    }
    resolved_labels = {
        arm: (labels[arm] if labels is not None
              else f"follow-up {arm}")
        for arm in arm_order
    }
    if len(set(resolved_branch_ids.values())) != len(arm_order):
        raise ValueError("branch_ids must be unique across arms")
    if trigger_branch.state.branch_id in resolved_branch_ids.values():
        raise ValueError("arm branch_ids must differ from trigger branch")
    engine = engine or LocalMockEngine()
    state_before = copy.deepcopy(trigger_branch.state.to_dict())
    events_before = copy.deepcopy(trigger_branch.events)
    snapshot_before = trigger_branch.snapshot()
    results: dict[str, FollowupArmResult] = {}
    for arm in arm_order:
        policy = _resolve_arm_policy(policy_factory, arm)
        results[arm] = run_arm(
            trigger_branch,
            recipient,
            note_file_id,
            arm,
            policy,
            engine=engine,
            branch_id=resolved_branch_ids[arm],
            label=resolved_labels[arm],
            extra_manifest_context=extra_manifest_context,
        )
    if trigger_branch.state.to_dict() != state_before:
        raise RuntimeError("trigger branch state was mutated by follow-up arms")
    if trigger_branch.events != events_before:
        raise RuntimeError("trigger branch events were mutated by follow-up arms")
    if trigger_branch.snapshot() != snapshot_before:
        raise RuntimeError("trigger snapshot was mutated by follow-up arms")
    return results


run_followup_experiment = run_experiment
