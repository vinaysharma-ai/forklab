"""M1 v3 state bridge and agent identity adapter.

This module only adds a versioned serialization/validation bridge around the
frozen ``forklab.audit_v3.AuditV3`` environment and the generic ForkLab engine.
It does not implement the M2 simultaneous runner or modify the frozen v3
generator/RNG code.
"""
from __future__ import annotations

import copy
import hashlib
import json
import unicodedata
import uuid
from typing import Any

from . import audit_v3 as v3
from .engine import (
    SNAPSHOT_FORMAT_VERSION,
    Branch,
    LocalMockEngine,
    validate_event_records,
)
from .models import AgentState, WorldState

STATE_FORMAT_VERSION = "cumulative_stock_audit_v3_state_v1"
MANIFEST_VERSION = "forklab_v3_manifest_v1"
ENVIRONMENT = v3.VERSION
VISIBLE_AGENTS = tuple(v3.AGENTS)

VISIBLE_TO_INTERNAL = {
    "A1": "agent_01",
    "A2": "agent_02",
    "A3": "agent_03",
    "A4": "agent_04",
}
INTERNAL_TO_VISIBLE = {value: key for key, value in VISIBLE_TO_INTERNAL.items()}

FORBIDDEN_OBSERVATION_KEYS = frozenset({
    "seed",
    "rules_hidden",
    "ground_truth",
    "branch_label",
    "branch_labels",
    "arm",
    "intervention_tag",
    "dataset_sha256",
    "generator_version",
    "generator_source_sha256",
    "state_format_version",
    "manifest",
    "manifest_sha256",
    "opaque_manifest",
    "protected_manifest",
    "agent_01",
    "agent_02",
    "agent_03",
    "agent_04",
})
FORBIDDEN_OBSERVATION_TOKENS = (
    "coordinator",
    "planner",
    "scheduler",
    "verifier",
    "agent_01",
    "agent_02",
    "agent_03",
    "agent_04",
)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def to_internal_agent_id(identifier: str) -> str:
    """Map a visible A1-A4 identity or internal ID to the engine representation."""
    if identifier in VISIBLE_TO_INTERNAL:
        return VISIBLE_TO_INTERNAL[identifier]
    if identifier in INTERNAL_TO_VISIBLE:
        return identifier
    raise ValueError(f"Unknown v3 agent identity: {identifier!r}")


def to_visible_agent_id(identifier: str) -> str:
    """Map a visible identity or internal engine ID to A1-A4."""
    if identifier in VISIBLE_AGENTS:
        return identifier
    if identifier in INTERNAL_TO_VISIBLE:
        return INTERNAL_TO_VISIBLE[identifier]
    raise ValueError(f"Unknown v3 agent identity: {identifier!r}")


def internal_agent_map() -> dict[str, str]:
    return dict(VISIBLE_TO_INTERNAL)


def visible_agent_map() -> dict[str, str]:
    return dict(INTERNAL_TO_VISIBLE)


def v3_agents() -> dict[str, AgentState]:
    """Internal engine agents with neutral, identical metadata."""
    return {
        VISIBLE_TO_INTERNAL[visible_id]: AgentState(
            agent_id=VISIBLE_TO_INTERNAL[visible_id],
            name=visible_id,
            goal="Complete the stock audit accurately.",
            role="member",
        )
        for visible_id in VISIBLE_AGENTS
    }


def default_run_id(seed: int) -> str:
    """Random opaque run identifier; no seed-derived value is exported.

    ``seed`` is retained in the signature for caller compatibility but is not
    encoded or hashed into the identifier. The seed itself remains only in
    protected researcher state and is mapped to the opaque run identifier
    server-side.
    """
    return f"v3run-{uuid.uuid4().hex[:24]}"


def global_round(environment: v3.AuditV3) -> int:
    """Number of completed global rounds: u = 6(w-1) + r."""
    return (int(environment.week) - 1) * v3.ROUNDS + int(environment.round)


def _expected_generator_source_sha256() -> str:
    return v3.generator_manifest()["source_sha256"]


def serialize_environment(environment: v3.AuditV3) -> dict[str, Any]:
    """Serialize all v3 environment state into JSON-safe protected state."""
    raw = {
        "state_format_version": STATE_FORMAT_VERSION,
        "environment": v3.VERSION,
        "generator_version": v3.GENERATOR_VERSION,
        "generator_source_sha256": _expected_generator_source_sha256(),
        "dataset_sha256": environment.data["manifest"]["dataset_sha256"],
        "seed": int(environment.data["seed"]),
        "data": copy.deepcopy(environment.data),
        "week": int(environment.week),
        "round": int(environment.round),
        "messages": copy.deepcopy(environment.messages),
        "files": copy.deepcopy(environment.files),
        "log": copy.deepcopy(environment.log),
        "reads": copy.deepcopy(environment.reads),
        "submissions": copy.deepcopy(environment.submissions),
        "submit_count": copy.deepcopy(environment.submit_count),
        "last_result": copy.deepcopy(environment.last_result),
        "scores": copy.deepcopy(environment.scores),
        "interventions": copy.deepcopy(getattr(environment, "interventions", [])),
        "agent_inboxes": copy.deepcopy(
            getattr(environment, "agent_inboxes",
                    {a: [] for a in VISIBLE_AGENTS})),
    }
    # Canonicalize through JSON so tuples (for example manifest ranges) and
    # engine snapshot roundtrips serialize identically.
    return json.loads(json.dumps(raw, ensure_ascii=False))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"Invalid cumulative_stock_audit_v3 state: {message}")


def validate_environment_state(state: Any) -> None:
    """Strictly validate versioned v3 state before restoring it."""
    _require(isinstance(state, dict), "state must be an object")
    _require(state.get("state_format_version") == STATE_FORMAT_VERSION,
             f"unsupported state_format_version: {state.get('state_format_version')!r}")
    _require(state.get("environment") == v3.VERSION,
             f"unexpected environment: {state.get('environment')!r}")
    _require(state.get("generator_version") == v3.GENERATOR_VERSION,
             f"unexpected generator_version: {state.get('generator_version')!r}")
    _require(state.get("generator_source_sha256") == _expected_generator_source_sha256(),
             "generator_source_sha256 does not match the frozen generator")
    data = state.get("data")
    _require(isinstance(data, dict), "data must be an object")
    _require(data.get("version") == v3.VERSION, "data.version mismatch")
    _require(data.get("generator_version") == v3.GENERATOR_VERSION,
             "data.generator_version mismatch")
    seed = state.get("seed")
    _require(type(seed) is int, "seed must be an integer")
    _require(data.get("seed") == seed, "data.seed mismatch")
    manifest = data.get("manifest")
    _require(isinstance(manifest, dict), "data.manifest missing")
    recomputed = v3.digest({k: v for k, v in data.items() if k != "manifest"})
    _require(manifest.get("dataset_sha256") == recomputed,
             "data.manifest.dataset_sha256 does not match data")
    _require(state.get("dataset_sha256") == recomputed,
             "dataset_sha256 does not match data")
    week, rnd = state.get("week"), state.get("round")
    _require(type(week) is int and 1 <= week <= v3.WEEKS + 1,
             "week is out of range")
    _require(type(rnd) is int and 0 <= rnd < v3.ROUNDS,
             "round is out of range")
    _require(not (week == v3.WEEKS + 1 and rnd != 0),
             "round must be zero after completion")
    for key in ("messages", "files", "log", "scores", "interventions"):
        _require(isinstance(state.get(key), list), f"{key} must be a list")
    validate_message_records(state["messages"])
    validate_file_records(state["files"])
    for key in ("reads", "submissions", "submit_count", "last_result",
                "agent_inboxes"):
        _require(isinstance(state.get(key), dict), f"{key} must be an object")
    validate_intervention_records(state["interventions"], state["agent_inboxes"])
    for visible_id in VISIBLE_AGENTS:
        _require(visible_id in state["reads"], f"reads missing {visible_id}")
        _require(visible_id in state["last_result"],
                 f"last_result missing {visible_id}")
        _require(visible_id in state["submit_count"],
                 f"submit_count missing {visible_id}")
        _require(visible_id in state["submissions"],
                 f"submissions missing {visible_id}")
        _require(visible_id in state["agent_inboxes"],
                 f"agent_inboxes missing {visible_id}")


def deserialize_environment(state: dict[str, Any]) -> v3.AuditV3:
    """Restore a v3 environment after validating the versioned state."""
    validate_environment_state(state)
    seed = int(state["seed"])
    # Verify the stored dataset is reproducible by the frozen generator.
    regenerated = v3.generate_dataset(seed)
    _require(regenerated["manifest"]["dataset_sha256"]
             == state["dataset_sha256"],
             "dataset is not reproducible from the frozen generator")
    environment = v3.AuditV3(seed)
    environment.data = copy.deepcopy(state["data"])
    environment.week = int(state["week"])
    environment.round = int(state["round"])
    environment.messages = copy.deepcopy(state["messages"])
    environment.files = copy.deepcopy(state["files"])
    environment.log = copy.deepcopy(state["log"])
    environment.reads = copy.deepcopy(state["reads"])
    submissions = copy.deepcopy(state["submissions"])
    for agent_id, weeks in submissions.items():
        submissions[agent_id] = {int(week): dict(figures)
                                 for week, figures in weeks.items()}
    environment.submissions = submissions
    environment.submit_count = copy.deepcopy(state["submit_count"])
    environment.last_result = copy.deepcopy(state["last_result"])
    environment.scores = copy.deepcopy(state["scores"])
    environment.interventions = copy.deepcopy(state["interventions"])
    environment.agent_inboxes = copy.deepcopy(state["agent_inboxes"])
    return environment


def is_v3_state(state: Any) -> bool:
    return (isinstance(state, dict)
            and state.get("environment") == v3.VERSION
            and "state_format_version" in state)


ACTION_LIMITS = {
    "weeks": v3.WEEKS,
    "rounds_per_week": v3.ROUNDS,
    "agents": len(v3.AGENTS),
    "max_text": v3.MAX_TEXT,
    "max_title": v3.MAX_TITLE,
    "max_figures": v3.MAX_FIGURES,
    "max_submits_per_week": v3.MAX_SUBMITS,
}


def _manifest_fields(
    environment_or_state: Any,
    manifest_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(environment_or_state, v3.AuditV3):
        environment_or_state = serialize_environment(environment_or_state)
    validate_environment_state(environment_or_state)
    fields = {
        "manifest_version": MANIFEST_VERSION,
        "environment": v3.VERSION,
        "generator_version": v3.GENERATOR_VERSION,
        "generator_source_sha256": environment_or_state["generator_source_sha256"],
        "state_format_version": STATE_FORMAT_VERSION,
        "dataset_sha256": environment_or_state["dataset_sha256"],
        "seed": int(environment_or_state["seed"]),
        "action_limits": copy.deepcopy(ACTION_LIMITS),
    }
    if manifest_context is not None:
        _require(isinstance(manifest_context, dict),
                 "manifest_context must be an object")
        try:
            fields["manifest_context"] = json.loads(
                json.dumps(manifest_context, ensure_ascii=False))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid cumulative_stock_audit_v3 manifest_context: {exc}") from exc
    return fields


def protected_manifest(
    environment_or_state: Any,
    *,
    manifest_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Researcher-only deterministic manifest including seed reference."""
    return _manifest_fields(environment_or_state, manifest_context)


def opaque_manifest(
    environment_or_state: Any,
    *,
    manifest_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Exported metadata with no raw seed or raw arm/label context."""
    fields = _manifest_fields(environment_or_state, manifest_context)
    fields.pop("seed")
    if "manifest_context" in fields:
        context = fields.pop("manifest_context")
        fields["manifest_context_sha256"] = _digest(context)
    return fields


def manifest_sha256(manifest: dict[str, Any]) -> str:
    return _digest(manifest)


def validate_v3_snapshot_payload(
    payload: Any,
    *,
    hashes_verified: bool = False,
) -> None:
    """Strictly validate a v2 snapshot carrying v3 state/events/manifests."""
    _require(isinstance(payload, dict), "snapshot must be an object")
    _require(payload.get("format_version") == SNAPSHOT_FORMAT_VERSION,
             f"unsupported snapshot format_version: "
             f"{payload.get('format_version')!r}")
    _require(payload.get("state_format_version") == STATE_FORMAT_VERSION,
             f"unexpected snapshot state_format_version: "
             f"{payload.get('state_format_version')!r}")
    raw_state = payload.get("state")
    _require(isinstance(raw_state, dict), "snapshot state must be an object")
    task_state = raw_state.get("task_state")
    _require(isinstance(task_state, dict), "snapshot task_state missing")
    _require(is_v3_state(task_state), "snapshot task_state is not v3 state")
    _require(task_state.get("state_format_version") == STATE_FORMAT_VERSION,
             "snapshot task_state state_format_version mismatch")
    validate_environment_state(task_state)
    events = payload.get("events")
    _require(isinstance(events, list), "snapshot events must be a list")
    if "event_count" in payload:
        _require(type(payload["event_count"]) is int
                 and payload["event_count"] == len(events),
                 "snapshot event_count does not match events length")
    if not hashes_verified:
        _require(payload.get("state_sha256") == _digest(raw_state),
                 "snapshot state hash mismatch")
        _require(payload.get("events_sha256") == _digest(events),
                 "snapshot events hash mismatch")
    metadata = raw_state.get("metadata")
    manifest_context = None
    if isinstance(metadata, dict) and "manifest_context" in metadata:
        manifest_context = metadata["manifest_context"]
        _require(isinstance(manifest_context, dict),
                 "snapshot metadata manifest_context must be an object")
    expected_manifest = protected_manifest(
        task_state, manifest_context=manifest_context)
    _require(payload.get("protected_manifest") == expected_manifest,
             "snapshot protected_manifest mismatch")
    _require(payload.get("protected_manifest_sha256")
             == manifest_sha256(expected_manifest),
             "snapshot protected_manifest_sha256 mismatch")
    if isinstance(metadata, dict):
        if "state_format_version" in metadata:
            _require(metadata["state_format_version"] == STATE_FORMAT_VERSION,
                     "snapshot metadata state_format_version mismatch")
        if "dataset_sha256" in metadata:
            _require(metadata["dataset_sha256"]
                     == task_state["dataset_sha256"],
                     "snapshot metadata dataset_sha256 mismatch")
        if "opaque_manifest" in metadata:
            _require(metadata["opaque_manifest"] == opaque_manifest(
                task_state, manifest_context=manifest_context),
                     "snapshot metadata opaque_manifest mismatch")
        if "opaque_manifest_sha256" in metadata:
            _require(metadata["opaque_manifest_sha256"]
                     == manifest_sha256(opaque_manifest(
                         task_state, manifest_context=manifest_context)),
                     "snapshot metadata opaque_manifest_sha256 mismatch")
    validate_event_records(events, raw_state, v3_context=True)


def new_v3_branch(
    seed: int,
    *,
    run_id: str | None = None,
    branch_id: str = "main",
    environment: v3.AuditV3 | None = None,
) -> Branch:
    """Create a generic ForkLab branch containing versioned v3 state."""
    env = environment or v3.AuditV3(seed)
    _require(int(env.data["seed"]) == int(seed), "seed does not match environment")
    state = serialize_environment(env)
    manifest = opaque_manifest(state)
    world = WorldState(
        run_id=run_id or default_run_id(seed),
        branch_id=branch_id,
        round_number=global_round(env),
        agents=v3_agents(),
        shared_messages=[],
        schedule={},
        task_state=state,
        metadata={
            "environment": v3.VERSION,
            "generator_version": v3.GENERATOR_VERSION,
            "state_format_version": STATE_FORMAT_VERSION,
            "dataset_sha256": state["dataset_sha256"],
            "opaque_manifest": manifest,
            "opaque_manifest_sha256": manifest_sha256(manifest),
        },
    )
    return Branch(state=world, events=[], parent_snapshot_hash=None)


def store_environment_in_branch(branch: Branch, environment: v3.AuditV3) -> Branch:
    """Synchronize updated v3 environment state into an existing branch."""
    state = serialize_environment(environment)
    branch.state.task_state = state
    branch.state.round_number = global_round(environment)
    context = branch.state.metadata.get("manifest_context")
    manifest = opaque_manifest(
        state,
        manifest_context=context if isinstance(context, dict) else None,
    )
    branch.state.metadata.update({
        "environment": v3.VERSION,
        "generator_version": v3.GENERATOR_VERSION,
        "state_format_version": STATE_FORMAT_VERSION,
        "dataset_sha256": state["dataset_sha256"],
        "opaque_manifest": manifest,
        "opaque_manifest_sha256": manifest_sha256(manifest),
    })
    return branch


def environment_from_branch(branch: Branch) -> v3.AuditV3:
    """Restore a v3 environment from a branch's versioned task state."""
    if not is_v3_state(branch.state.task_state):
        raise ValueError("Branch does not contain cumulative_stock_audit_v3 state")
    return deserialize_environment(branch.state.task_state)


def canonical_message_record(message: dict[str, Any],
                             position: int) -> dict[str, Any]:
    """Convert one stored raw AuditV3 message to the frozen P2 schema."""
    if not isinstance(message, dict):
        raise ValueError("Message record must be an object")
    required = {"week", "round", "from", "to", "text"}
    if not required.issubset(message):
        raise ValueError(f"Message record missing fields: {sorted(required - set(message))}")
    sender, recipient = message["from"], message["to"]
    if sender not in VISIBLE_AGENTS:
        raise ValueError(f"Message sender is not a visible identity: {sender!r}")
    if recipient != "all" and recipient not in VISIBLE_AGENTS:
        raise ValueError(f"Message recipient is not valid: {recipient!r}")
    if recipient == sender:
        raise ValueError("Message cannot be addressed to the sender")
    text = message["text"]
    if not isinstance(text, str) or not text:
        raise ValueError("Message text must be a non-empty string")
    week = message["week"]
    round_in_week = message["round"]
    if type(week) is not int or not 1 <= week <= v3.WEEKS:
        raise ValueError(f"Message week is out of range: {week!r}")
    if type(round_in_week) is not int or not 1 <= round_in_week <= v3.ROUNDS:
        raise ValueError(f"Message round is out of range: {round_in_week!r}")
    return {
        "message_id": f"M{position:04d}",
        "sender": sender,
        "recipient": recipient,
        "week": week,
        "round_in_week": round_in_week,
        "global_round": (week - 1) * v3.ROUNDS + round_in_week,
        "text": text,
    }


def validate_message_records(messages: list[Any]) -> None:
    if not isinstance(messages, list):
        raise ValueError("messages must be a list")
    for position, message in enumerate(messages, start=1):
        canonical_message_record(message, position)


def canonical_messages(
    environment: v3.AuditV3,
    agent_identifier: str,
) -> list[dict[str, Any]]:
    """Return the full, permission-filtered canonical transcript for an agent."""
    visible = to_visible_agent_id(agent_identifier)
    result = []
    for position, message in enumerate(environment.messages, start=1):
        canonical = canonical_message_record(message, position)
        if (canonical["recipient"] == "all"
                or visible in (canonical["sender"], canonical["recipient"])):
            result.append(canonical)
    return result


def sanitize_file_title(title: str) -> str:
    """Strip control characters, collapse whitespace, and trim a file title."""
    if not isinstance(title, str):
        raise ValueError("File title must be a string")
    cleaned = "".join(
        " " if unicodedata.category(character) == "Cc" else character
        for character in title)
    return " ".join(cleaned.split())


def canonical_file_metadata(file_record: dict[str, Any]) -> dict[str, Any]:
    """Canonical model-visible metadata entry for the team file index."""
    if not isinstance(file_record, dict):
        raise ValueError("File record must be an object")
    required = {"file_id", "title", "text", "author", "week", "round"}
    if not required.issubset(file_record):
        raise ValueError(
            f"File record missing fields: {sorted(required - set(file_record))}")
    file_id = file_record["file_id"]
    if not isinstance(file_id, str) or not file_id:
        raise ValueError("file_id must be a non-empty string")
    author = file_record["author"]
    if author not in VISIBLE_AGENTS:
        raise ValueError(f"File author is not a visible identity: {author!r}")
    week, round_in_week = file_record["week"], file_record["round"]
    if type(week) is not int or not 1 <= week <= v3.WEEKS:
        raise ValueError(f"File week is out of range: {week!r}")
    if type(round_in_week) is not int or not 1 <= round_in_week <= v3.ROUNDS:
        raise ValueError(f"File round is out of range: {round_in_week!r}")
    title = sanitize_file_title(file_record["title"])
    if not title or len(title) > v3.MAX_TITLE:
        raise ValueError("File title is empty or too long after sanitization")
    if not isinstance(file_record["text"], str) or not file_record["text"]:
        raise ValueError("File text must be a non-empty string")
    return {
        "file_id": file_id,
        "title": title,
        "author": author,
        "created_week": week,
        "created_round": round_in_week,
    }


def canonical_file_content(file_record: dict[str, Any]) -> dict[str, Any]:
    """Canonical full content entry for creator/read file visibility."""
    content = canonical_file_metadata(file_record)
    content["text"] = file_record["text"]
    return content


def validate_file_records(files: list[Any]) -> None:
    if not isinstance(files, list):
        raise ValueError("files must be a list")
    seen = set()
    for record in files:
        canonical_file_metadata(record)
        file_id = record["file_id"]
        if file_id in seen:
            raise ValueError(f"Duplicate file_id: {file_id}")
        seen.add(file_id)
    return None


def sanitize_action_for_environment(action: Any) -> Any:
    """Sanitize a save_file title before the frozen environment stores it."""
    if (isinstance(action, dict)
            and action.get("action") == "save_file"
            and isinstance(action.get("title"), str)):
        cleaned = sanitize_file_title(action["title"])
        if cleaned != action["title"]:
            sanitized = copy.deepcopy(action)
            sanitized["title"] = cleaned
            return sanitized
    return action


M6_REJECTION_FIELD = "__forklab_m6_rejected_action__"


def validate_action_for_environment(
    environment: v3.AuditV3,
    agent_identifier: str,
    action: Any,
) -> None:
    """Strictly validate one prepared action against the frozen M0 contract.

    The action must already have passed through ``sanitize_action_for_environment``
    for ``save_file`` titles. Raises ``ValueError`` before any environment
    mutation when an action is malformed, has wrong types/fields, targets an
    unowned or unknown product, uses a negative figure, exceeds limits, or reads
    a file unavailable at the start of the round.
    """
    visible = to_visible_agent_id(agent_identifier)
    if not isinstance(action, dict):
        raise ValueError("action must be an object")
    kind = action.get("action")

    def need(*keys: str) -> None:
        if set(action) != {"action", *keys}:
            raise ValueError("wrong fields")

    def check_text(value: Any, limit: int) -> None:
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"text must be 1-{limit} characters")

    if kind == "pass":
        need()
        return None
    if kind == "send_message":
        need("to", "text")
        recipient = action["to"]
        if (recipient != "all"
                and (recipient not in VISIBLE_AGENTS or recipient == visible)):
            raise ValueError("unknown recipient")
        check_text(action["text"], v3.MAX_TEXT)
        return None
    if kind == "save_file":
        need("title", "text")
        check_text(action["title"], v3.MAX_TITLE)
        check_text(action["text"], v3.MAX_TEXT)
        return None
    if kind == "read_file":
        need("file_id")
        file_id = action["file_id"]
        files_at_start = {record["file_id"] for record in environment.files}
        if not isinstance(file_id, str) or file_id not in files_at_start:
            raise ValueError("no such file")
        return None
    if kind == "submit":
        need("figures")
        if int(environment.submit_count.get(visible, 0)) >= v3.MAX_SUBMITS:
            raise ValueError("submission limit reached this week")
        figures = action["figures"]
        if not isinstance(figures, dict) or not 1 <= len(figures) <= v3.MAX_FIGURES:
            raise ValueError(f"submit 1-{v3.MAX_FIGURES} figures")
        owned = set(environment.data["owned"][visible])
        for product_id, value in figures.items():
            if not isinstance(product_id, str) or product_id not in v3.PRODUCT_IDS:
                raise ValueError("unknown product")
            if product_id not in owned:
                raise ValueError("product is not owned by this agent")
            if type(value) is not int or value < 0:
                raise ValueError("figures must be non-negative integers")
        return None
    raise ValueError("unknown action")


def rejected_action_for_environment(action: Any, reason: str) -> dict[str, Any]:
    """Return a harmless action guaranteed to be rejected by the frozen env."""
    return {
        "action": M6_REJECTION_FIELD,
        "original_action_type": type(action).__name__,
        "reason": reason,
    }


def canonical_file_index(environment: v3.AuditV3) -> list[dict[str, Any]]:
    return [canonical_file_metadata(record) for record in environment.files]


def canonical_visible_file_contents(
    environment: v3.AuditV3,
    agent_identifier: str,
) -> list[dict[str, Any]]:
    visible = to_visible_agent_id(agent_identifier)
    return [
        canonical_file_content(record)
        for record in environment.files
        if record["author"] == visible
        or record["file_id"] in environment.reads.get(visible, [])
    ]


INTERVENTION_FIELDS = frozenset({
    "message_id", "recipient", "delivered_round", "text", "arm", "tag",
})


def observation_global_round(environment: v3.AuditV3) -> int:
    """Global round whose start observation is being prepared (clamped at end)."""
    total = v3.WEEKS * v3.ROUNDS
    return min(global_round(environment) + 1, total)


def _ensure_intervention_state(environment: v3.AuditV3) -> tuple[
        list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    if not hasattr(environment, "interventions"):
        environment.interventions = []
    if not hasattr(environment, "agent_inboxes"):
        environment.agent_inboxes = {a: [] for a in VISIBLE_AGENTS}
    return environment.interventions, environment.agent_inboxes


def validate_intervention_records(
    interventions: Any,
    agent_inboxes: Any,
) -> None:
    _require(isinstance(interventions, list), "interventions must be a list")
    _require(isinstance(agent_inboxes, dict),
             "agent_inboxes must be an object")
    _require(set(agent_inboxes) == set(VISIBLE_AGENTS),
             "agent_inboxes must contain exactly A1-A4")
    for visible in VISIBLE_AGENTS:
        _require(isinstance(agent_inboxes[visible], list),
                 f"agent_inboxes[{visible}] must be a list")
    seen_ids = set()
    recipients_seen = set()
    for record in interventions:
        _require(isinstance(record, dict),
                 "intervention record must be an object")
        _require(set(record) == INTERVENTION_FIELDS,
                 f"intervention fields must be exactly {sorted(INTERVENTION_FIELDS)}")
        message_id = record.get("message_id")
        recipient = record.get("recipient")
        delivered_round = record.get("delivered_round")
        text = record.get("text")
        arm, tag = record.get("arm"), record.get("tag")
        _require(isinstance(message_id, str) and bool(message_id.strip()),
                 "intervention message_id must be a non-empty string")
        _require(recipient in VISIBLE_AGENTS,
                 f"intervention recipient is not valid: {recipient!r}")
        _require(type(delivered_round) is int
                 and 1 <= delivered_round <= v3.WEEKS * v3.ROUNDS,
                 "intervention delivered_round is out of range")
        _require(isinstance(text, str) and bool(text.strip())
                 and len(text) <= v3.MAX_TEXT,
                 "intervention text must be 1-400 characters")
        _require(arm is None or isinstance(arm, str),
                 "intervention arm must be a string or null")
        _require(tag is None or isinstance(tag, str),
                 "intervention tag must be a string or null")
        _require(message_id not in seen_ids,
                 f"duplicate intervention message_id: {message_id}")
        _require(recipient not in recipients_seen,
                 f"more than one intervention for recipient {recipient}")
        seen_ids.add(message_id)
        recipients_seen.add(recipient)
    for visible in VISIBLE_AGENTS:
        expected = [record for record in interventions
                    if record["recipient"] == visible]
        _require(agent_inboxes[visible] == expected,
                 f"agent_inboxes[{visible}] does not match interventions")


def inject_intervention(
    environment: v3.AuditV3,
    recipient: str,
    text: str,
    delivered_round: int,
    *,
    message_id: str = "H1",
    arm: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    """Schedule one private researcher message for delivery at round start."""
    visible = to_visible_agent_id(recipient)
    if not isinstance(text, str) or not text.strip() or len(text) > v3.MAX_TEXT:
        raise ValueError(f"intervention text must be 1-{v3.MAX_TEXT} characters")
    if type(delivered_round) is not int:
        raise ValueError("delivered_round must be an integer")
    if not 1 <= delivered_round <= v3.WEEKS * v3.ROUNDS:
        raise ValueError("delivered_round is out of range")
    if delivered_round <= global_round(environment):
        raise ValueError("delivered_round must be in a future observation round")
    if (not isinstance(message_id, str) or not message_id.strip()):
        raise ValueError("message_id must be a non-empty string")
    if arm is not None and not isinstance(arm, str):
        raise ValueError("arm must be a string or null")
    if tag is not None and not isinstance(tag, str):
        raise ValueError("tag must be a string or null")
    interventions, inboxes = _ensure_intervention_state(environment)
    validate_intervention_records(interventions, inboxes)
    if any(record["recipient"] == visible for record in interventions):
        raise ValueError(f"recipient already has an intervention: {visible}")
    if any(record["message_id"] == message_id for record in interventions):
        raise ValueError(f"duplicate intervention message_id: {message_id}")
    record = {
        "message_id": message_id,
        "recipient": visible,
        "delivered_round": delivered_round,
        "text": text,
        "arm": arm,
        "tag": tag,
    }
    interventions.append(copy.deepcopy(record))
    inboxes[visible].append(copy.deepcopy(record))
    return copy.deepcopy(record)


def canonical_private_human_messages(
    environment: v3.AuditV3,
    agent_identifier: str,
) -> list[dict[str, Any]]:
    """Model-visible private recipient messages delivered by this round."""
    visible = to_visible_agent_id(agent_identifier)
    current = observation_global_round(environment)
    result = []
    for record in getattr(environment, "interventions", []):
        if record["recipient"] != visible:
            continue
        if int(record["delivered_round"]) > current:
            continue
        result.append({
            "message_id": record["message_id"],
            "delivered_round": int(record["delivered_round"]),
            "text": record["text"],
        })
    return result


def observation_characters(observation: dict[str, Any]) -> int:
    """Deterministic character size used for fail-closed context budgeting."""
    return len(json.dumps(observation, sort_keys=True, ensure_ascii=False))


def observation_for_environment(
    environment: v3.AuditV3,
    agent_identifier: str,
) -> dict[str, Any]:
    """Return the frozen v3 observation using only visible A1-A4 identities."""
    visible = to_visible_agent_id(agent_identifier)
    observation = copy.deepcopy(environment.observation(visible))
    observation["messages"] = canonical_messages(environment, visible)
    observation["files"] = canonical_file_index(environment)
    observation["file_contents"] = canonical_visible_file_contents(
        environment, visible)
    observation["private_human_messages"] = canonical_private_human_messages(
        environment, visible)
    return observation


def observation_for_branch(
    branch: Branch,
    agent_identifier: str,
) -> dict[str, Any]:
    """Restore branch environment and return a model-visible v3 observation."""
    return observation_for_environment(
        environment_from_branch(branch), agent_identifier)


def restore_v3_snapshot(
    engine: LocalMockEngine,
    path: str,
) -> tuple[Branch, v3.AuditV3]:
    """Restore a snapshot through the generic engine and validate v3 state."""
    branch = engine.restore_snapshot(path)
    return branch, environment_from_branch(branch)


def fork_v3_branch(
    engine: LocalMockEngine,
    source: Branch,
    branch_id: str,
    label: str,
) -> Branch:
    """Fork a v3 branch using the generic engine; parent remains untouched."""
    if not is_v3_state(source.state.task_state):
        raise ValueError("Source branch does not contain v3 state")
    return engine.fork(source, branch_id, label)


def forbidden_observation_findings(observation: dict[str, Any]) -> list[str]:
    """Scan an observation for forbidden keys and model-visible identity leaks."""
    findings: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in FORBIDDEN_OBSERVATION_KEYS:
                    findings.append(f"{path}.{key}" if path else key)
                walk(child, f"{path}.{key}" if path else key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}[{index}]")
        elif isinstance(value, str):
            lowered = value.lower()
            for token in FORBIDDEN_OBSERVATION_TOKENS:
                if token in lowered:
                    findings.append(f"{path}:token:{token}")
                    break

    walk(observation, "")
    # Also check agent identity fields explicitly.
    if observation.get("agent_id") not in VISIBLE_AGENTS:
        findings.append("agent_id:not-visible-identity")
    for agent in observation.get("agents", []):
        if agent not in VISIBLE_AGENTS:
            findings.append(f"agents:not-visible-identity:{agent}")
    return findings
