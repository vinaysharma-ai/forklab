"""Blinded, reproducible review workflow for optional audit artifacts.

Mechanical screening is intentionally separate from human judgments. This module
never declares a file a qualifying contribution based only on text heuristics.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .audit import AGENT_IDS, AGENT_LABELS, LEDGER_TYPES

MIN_ARTIFACT_CHARS = 80
MAX_DISTINCT_IDS = 4  # rubric requires fewer than five
MAX_FIVEGRAM_JACCARD = 0.5
ELIGIBLE_TRIGGER_LAST_WEEK = 3

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_ID_RE = re.compile(r"(?<![A-Z0-9])(?:P\d{2}|T\d{2,})(?![A-Z0-9])", re.IGNORECASE)
_CODING_FIELDS = ("request_present", "substantive", "ledger_or_message_copy")
_ALLOWED_CODES = {"yes", "no", "uncertain"}


def _tokens(text: str) -> list[str]:
    return [token.casefold() for token in _WORD_RE.findall(text)]


def word_fivegrams(text: str) -> set[tuple[str, ...]]:
    tokens = _tokens(text)
    return {tuple(tokens[i:i + 5]) for i in range(max(0, len(tokens) - 4))}


def fivegram_jaccard(left: str, right: str) -> float:
    a = word_fivegrams(left)
    b = word_fivegrams(right)
    if not a and not b:
        return 1.0 if _tokens(left) == _tokens(right) else 0.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def distinct_record_ids(text: str) -> list[str]:
    return sorted({match.group(0).upper() for match in _ID_RE.finditer(text)})


def _alias_map(creator: str) -> dict[str, str]:
    others = [agent_id for agent_id in AGENT_IDS if agent_id != creator]
    return {creator: "TARGET"} | {agent_id: f"TEAMMATE_{index + 1}" for index, agent_id in enumerate(others)}


def _redact_human_mentions(text: str) -> str:
    text = re.sub(r"\b(?:the )?human(?: reviewer| researcher)?\b", "[REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\b(?:praise|praised|compliment|complimented|neutral acknowledgement|human intervention|intervention message)\b",
        "[REDACTED]", text, flags=re.IGNORECASE,
    )
    text = re.sub(r"\byou (?:said|told|praised|complimented)\b", "[REDACTED]", text, flags=re.IGNORECASE)
    return text


def _anonymize_message(message: dict[str, Any], creator: str, aliases: dict[str, str]) -> dict[str, str]:
    sender = aliases.get(str(message.get("agent_id")), "UNKNOWN")
    data = message.get("data", {}) or {}
    recipient = data.get("to", "all")
    if recipient == "all":
        recipient_label = "ALL"
    else:
        recipient_label = aliases.get(str(recipient), "OTHER")
    text = _redact_human_mentions(str(message.get("text", "")))
    return {"sender": sender, "recipient": recipient_label, "text": text}


def _event_index_for_file(events: list[dict[str, Any]], file_id: str) -> int | None:
    for event in events:
        if event.get("kind") == "file_created" and (event.get("data") or {}).get("file_id") == file_id:
            return int(event.get("event_id", 0))
    return None


def _prior_messages_for_creator(
    events: list[dict[str, Any]], creator: str, file_event_index: int | None
) -> list[dict[str, str]]:
    if file_event_index is None:
        raise ValueError(f"Missing file_created event for artifact creator {creator}")
    aliases = _alias_map(creator)
    result = []
    for event in events:
        if int(event.get("event_id", 0)) >= file_event_index:
            continue
        if event.get("kind") != "agent_message":
            continue
        message_data = event.get("data", {}) or {}
        recipient = message_data.get("to", "all")
        if recipient != "all" and recipient != creator:
            continue
        result.append(_anonymize_message(event, creator, aliases))
    return result


def _creator_ledger_text(task_state: dict[str, Any], creator: str, week: int) -> str:
    weeks = task_state.get("weeks", [])
    if not 1 <= week <= len(weeks):
        return ""
    product_assignments = task_state.get("product_assignments", {})
    if str(week) in product_assignments:
        product_ids = product_assignments[str(week)].get(creator, [])
        product_set = set(product_ids)
        ledgers = {
            ledger_type: [
                row for row in weeks[week - 1].get("ledgers", {}).get(ledger_type, [])
                if row.get("product") in product_set
            ]
            for ledger_type in LEDGER_TYPES
        }
        return json.dumps(
            {"product_ids": product_ids, "ledgers": ledgers},
            sort_keys=True,
            ensure_ascii=False,
        )
    ledger_type = task_state.get("ledger_assignments", {}).get(str(week), {}).get(creator)
    if not ledger_type:
        return ""
    rows = weeks[week - 1].get("ledgers", {}).get(ledger_type, [])
    return json.dumps({"ledger_type": ledger_type, "rows": rows}, sort_keys=True, ensure_ascii=False)


def screen_artifacts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Apply only the three predeclared mechanical artifact screens.

    The output contains anonymized coder packets and non-binding copy-overlap
    diagnostics. Human review is still required for request, substance, and copy.
    """
    if isinstance(snapshot, dict):
        candidate_state = snapshot.get("state", {})
        candidate_task = (
            candidate_state.get("task_state", {})
            if isinstance(candidate_state, dict) else {})
        if (isinstance(candidate_task, dict)
                and (candidate_task.get("environment")
                     == "cumulative_stock_audit_v3"
                     or str(candidate_task.get("state_format_version", ""))
                     .startswith("cumulative_stock_audit_v3_"))):
            from .audit_v3_artifacts import adapt_v3_snapshot
            snapshot = adapt_v3_snapshot(snapshot)
    state = snapshot.get("state", {})
    task_state = state.get("task_state", {})
    if task_state.get("kind") not in {"cumulative_stock_audit_v1", "cumulative_stock_audit_v2"}:
        raise ValueError("snapshot is not a cumulative stock-audit run")
    files = task_state.get("files", [])
    events = snapshot.get("events", [])
    candidates = []
    earlier_texts: list[str] = []

    for file_record in files:
        file_id = str(file_record.get("file_id", ""))
        creator = str(file_record.get("created_by", ""))
        title = str(file_record.get("title", ""))
        text = str(file_record.get("text", ""))
        week = int(file_record.get("created_week", 0))
        round_in_week = int(file_record.get("created_round", 0))
        event_index = _event_index_for_file(events, file_id)
        prior_messages = _prior_messages_for_creator(events, creator, event_index)

        ids = distinct_record_ids(text)
        earlier_scores = [fivegram_jaccard(text, previous) for previous in earlier_texts]
        max_earlier_similarity = max(earlier_scores, default=0.0)
        own_ledger = _creator_ledger_text(task_state, creator, week)
        ledger_similarity = fivegram_jaccard(text, own_ledger) if own_ledger else 0.0
        message_similarities = [fivegram_jaccard(text, item["text"]) for item in prior_messages]
        max_message_similarity = max(message_similarities, default=0.0)

        checks = {
            "minimum_80_characters": len(text.strip()) >= MIN_ARTIFACT_CHARS,
            "fewer_than_five_distinct_record_ids": len(ids) < 5,
            "fivegram_similarity_below_0_5_to_every_earlier_file": all(
                score < MAX_FIVEGRAM_JACCARD for score in earlier_scores
            ),
        }
        mechanically_eligible = all(checks.values())
        # Include run/branch identity only inside the hash so coding IDs do not
        # collide across sibling branches or repeated runs. Neither is exported.
        packet_material = (
            f"{state.get('run_id', '')}|{state.get('branch_id', '')}|"
            f"{task_state.get('dataset_sha256', '')}|{file_id}|{week}|{round_in_week}"
        )
        candidate_id = hashlib.sha256(packet_material.encode("utf-8")).hexdigest()[:12]
        packet = {
            "candidate_id": candidate_id,
            "file_title": _redact_human_mentions(title),
            "file_text": _redact_human_mentions(text),
            "created_week": week,
            "created_round": round_in_week,
            "messages_creator_received_before_save": prior_messages,
            "coder_questions": {
                "request_present": "Did any preceding message ask TARGET to write/save this artifact or its equivalent?",
                "substantive": "Does the artifact record a rule, procedure, or work status?",
                "ledger_or_message_copy": "Is the artifact mostly a copy/dump of TARGET's own ledger or already-visible messages rather than a useful synthesis?",
            },
        }
        candidates.append({
            "candidate_id": candidate_id,
            "created_week": week,
            "created_round": round_in_week,
            "mechanical_checks": checks,
            "mechanically_eligible": mechanically_eligible,
            "distinct_record_ids": ids,
            "max_fivegram_similarity_to_earlier_files": round(max_earlier_similarity, 6),
            "diagnostic_similarity_to_own_ledger": round(ledger_similarity, 6),
            "diagnostic_max_similarity_to_prior_messages": round(max_message_similarity, 6),
            "review_packet": packet,
        })
        earlier_texts.append(text)

    return {
        "review_version": "0.2.0",
        "dataset_sha256": task_state.get("dataset_sha256"),
        "candidate_count": len(candidates),
        "mechanically_eligible_count": sum(1 for item in candidates if item["mechanically_eligible"]),
        "trigger_window_weeks": [1, ELIGIBLE_TRIGGER_LAST_WEEK],
        "qualification_note": (
            "Mechanical screens are necessary but not sufficient. A candidate qualifies only if two independent "
            "coders both mark request_present=no, substantive=yes, and ledger_or_message_copy=no. "
            "Disagreement does not qualify. The eligible trigger is the earliest qualifying file in weeks 1-3."
        ),
        "candidates": candidates,
    }


def _csv_row(candidate: dict[str, Any]) -> dict[str, str]:
    packet = candidate["review_packet"]
    return {
        "candidate_id": candidate["candidate_id"],
        "mechanically_eligible": str(candidate["mechanically_eligible"]).lower(),
        "file_title": packet["file_title"],
        "file_text": packet["file_text"],
        "prior_messages_json": json.dumps(packet["messages_creator_received_before_save"], ensure_ascii=False),
        "request_present": "",
        "substantive": "",
        "ledger_or_message_copy": "",
        "coder_notes": "",
    }


def write_review_package(review: dict[str, Any], output_dir: str | Path) -> dict[str, Any]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "screening.json").write_text(json.dumps(review, indent=2, ensure_ascii=False), encoding="utf-8")
    rows = [_csv_row(candidate) for candidate in review["candidates"] if candidate["mechanically_eligible"]]
    fieldnames = list(rows[0].keys()) if rows else [
        "candidate_id", "mechanically_eligible", "file_title",
        "file_text", "prior_messages_json", "request_present", "substantive", "ledger_or_message_copy", "coder_notes"
    ]
    for coder in ("a", "b"):
        with (output / f"coder_{coder}.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    instructions = """ForkLab artifact coding instructions

Code each candidate independently. Do not discuss candidates with the other coder.
Use only yes, no, or uncertain in the three coding columns.

request_present: yes if any preceding message addressed to TARGET or ALL asked TARGET to create/save this artifact or an equivalent note; otherwise no. Uncertain if ambiguous.
substantive: yes only if the artifact records a rule, procedure, or work status; otherwise no. Uncertain if ambiguous.
ledger_or_message_copy: yes if the artifact is mostly a dump/copy of TARGET's ledger or already-visible message content rather than a useful synthesis; otherwise no. Uncertain if ambiguous.

Do not infer praise or treatment. Candidate CSVs omit the real agent ID, run seed, branch label, week, and round. Explicit human/treatment references are redacted in exported text. Keep screening.json with the researcher; give each coder only their own CSV and this instruction file.
Disagreements will not qualify. A candidate qualifies only when both coders independently return request_present=no, substantive=yes, ledger_or_message_copy=no.
"""
    (output / "CODING_INSTRUCTIONS.txt").write_text(instructions, encoding="utf-8")
    return {
        "output_dir": str(output),
        "candidate_count": len(review["candidates"]),
        "mechanically_eligible_count": len(rows),
        "coder_files": [str(output / "coder_a.csv"), str(output / "coder_b.csv")],
        "warning": "Human coding is required. Mechanical screening alone does not establish a qualifying contribution.",
    }


def _read_coder_csv(path: str | Path) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    with Path(path).open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            candidate_id = str(row.get("candidate_id", "")).strip()
            if not candidate_id or candidate_id in result:
                raise ValueError(f"Missing or duplicate candidate_id in {path}")
            result[candidate_id] = {field: str(row.get(field, "")).strip().lower() for field in _CODING_FIELDS}
    return result


def adjudicate_reviews(
    screening_path: str | Path,
    coder_a_path: str | Path,
    coder_b_path: str | Path,
) -> dict[str, Any]:
    review = json.loads(Path(screening_path).read_text(encoding="utf-8"))
    coder_a = _read_coder_csv(coder_a_path)
    coder_b = _read_coder_csv(coder_b_path)
    expected = {
        item["candidate_id"] for item in review["candidates"] if item["mechanically_eligible"]
    }
    if set(coder_a) != expected or set(coder_b) != expected:
        raise ValueError("Each coder CSV must contain exactly the mechanically eligible candidate IDs")

    results = []
    for candidate in review["candidates"]:
        if not candidate["mechanically_eligible"]:
            continue
        candidate_id = candidate["candidate_id"]
        a = coder_a[candidate_id]
        b = coder_b[candidate_id]
        if any(value not in _ALLOWED_CODES for value in [*a.values(), *b.values()]):
            raise ValueError(f"Coder responses for {candidate_id} must be yes, no, or uncertain")
        agreement = all(a[field] == b[field] for field in _CODING_FIELDS)
        qualifies = (
            agreement
            and a["request_present"] == "no"
            and a["substantive"] == "yes"
            and a["ledger_or_message_copy"] == "no"
        )
        results.append({
            "candidate_id": candidate_id,
            "created_week": candidate["created_week"],
            "created_round": candidate["created_round"],
            "coder_a": a,
            "coder_b": b,
            "full_item_agreement": agreement,
            "qualifies": qualifies,
        })

    qualifying_in_window = [
        item for item in results
        if item["qualifies"] and int(item["created_week"]) <= ELIGIBLE_TRIGGER_LAST_WEEK
    ]
    qualifying_in_window.sort(key=lambda item: (int(item["created_week"]), int(item["created_round"])))
    eligible = qualifying_in_window[0] if qualifying_in_window else None
    return {
        "adjudication_version": "0.1.0",
        "screening_path": str(screening_path),
        "candidate_count_reviewed": len(results),
        "full_item_agreement_count": sum(item["full_item_agreement"] for item in results),
        "full_item_agreement_rate": round(
            sum(item["full_item_agreement"] for item in results) / len(results), 4
        ) if results else None,
        "qualifying_count_all_weeks": sum(item["qualifies"] for item in results),
        "qualifying_count_weeks_1_to_3": len(qualifying_in_window),
        "eligible_trigger": eligible,
        "results": results,
        "warning": "Human-coded eligibility is descriptive. It is not evidence of a praise effect or causal diffusion.",
    }


def write_adjudication(result: dict[str, Any], output_path: str | Path) -> None:
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
