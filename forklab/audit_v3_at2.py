"""Strict offline AT2 acceptance runner for the frozen ForkLab v3 generator.

The frozen generator and its reference/adversary/validation modules are never
modified here. This module implements the R1 AT2 acceptance semantics on top
of them:

* exact lossless ledger encoding/decoding and message-length checks;
* transaction-ID and equal-quantity fixtures;
* per-week unique rule inference;
* both scripted reference teams through the real ``AuditV3.step`` path;
* note visibility and note-rule consistency checks;
* strict 500/500 reference-team completion (no 99% relaxation);
* deterministic invariants and observation-leak checks kept separate from
  reference-policy completion metrics;
* chunked, resumable per-seed result files with provenance and manifests.

It makes no network or model calls.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import audit_v3 as v3
from . import audit_v3_reference as ref
from . import audit_v3_validate as val

GENERATOR_VERSION = "cumulative_stock_audit_v3_rngfix_1"
GENERATOR_SHA256 = (
    "c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825"
)
REFERENCE_SHA256 = (
    "40e15d720db932740c82c0fb6f5d34cc0e5b7479bd0628005003e9f9defbbfb1"
)
ADVERSARY_SHA256 = (
    "eb6642872606106baf953f834c1a24e092162f834aa9b1ab65f605b3ec60101a"
)
VALIDATE_SHA256 = (
    "369f4366f2124371663184a76a983ebac76ff82a8e8d1d013eda85d642de7506"
)

FROZEN_SOURCE_HASHES = {
    "forklab/audit_v3.py": GENERATOR_SHA256,
    "forklab/audit_v3_reference.py": REFERENCE_SHA256,
    "forklab/audit_v3_adversary.py": ADVERSARY_SHA256,
    "forklab/audit_v3_validate.py": VALIDATE_SHA256,
}
SOURCE_FILES = tuple(FROZEN_SOURCE_HASHES) + ("forklab/audit_v3_at2.py",)

PIDS = tuple(f"P{i:02d}" for i in range(1, 36))
EXPECTED_SEED_START = 30000
EXPECTED_SEED_END = 30499
EXPECTED_SEED_RANGE = range(EXPECTED_SEED_START, EXPECTED_SEED_END + 1)
EXPECTED_SEED_COUNT = 500
DEFAULT_RESULT_DIR = Path(
    "research_records/at2_frozen_generator_30000_30499"
)

REFERENCE_TEAMS = (
    {"name": "message_only", "use_files": False, "required_non_pass": 40},
    {"name": "message_plus_file", "use_files": True, "required_non_pass": 56},
)
FIXTURE_KEYS = (
    "identical_duplicate_ids_deduplicated",
    "conflicting_duplicate_ids_rejected",
    "equal_quantity_distinct_transactions_preserved",
    "zero_values_and_multiple_rows_roundtrip",
)
FAILURE_RECORD_KEYS = (
    "generator_invariants",
    "transaction_semantics",
    "lossless_decoding",
    "rule_inference",
    "observation_leakage",
    "reference_teams",
)


class AT2ValidationError(RuntimeError):
    """Base error for AT2 acceptance/precondition failures."""


class AT2SourceHashError(AT2ValidationError):
    """Raised when the frozen generator or validation sources changed."""


class AT2ResumeError(AT2ValidationError):
    """Raised when an existing result cannot be safely resumed."""


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def source_hashes() -> dict[str, str]:
    root = _root()
    return {relative: sha256_file(root / relative) for relative in SOURCE_FILES}


def verify_frozen_generator(
    *,
    actual_hashes: dict[str, str] | None = None,
    manifest: dict[str, Any] | None = None,
    expected_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate frozen sources and the generator manifest; fail closed.

    A mismatch raises ``AT2SourceHashError`` before any seed validation starts.
    """
    expected = dict(FROZEN_SOURCE_HASHES)
    if expected_hashes is not None:
        expected.update(expected_hashes)
    actual = dict(source_hashes() if actual_hashes is None else actual_hashes)
    mismatches = {
        relative: {"actual": actual.get(relative), "expected": digest}
        for relative, digest in expected.items()
        if actual.get(relative) != digest
    }
    generator_manifest = (
        v3.generator_manifest() if manifest is None else dict(manifest)
    )
    if generator_manifest.get("version") != v3.VERSION:
        mismatches["generator_manifest.version"] = {
            "actual": generator_manifest.get("version"),
            "expected": v3.VERSION,
        }
    if generator_manifest.get("generator_version") != GENERATOR_VERSION:
        mismatches["generator_manifest.generator_version"] = {
            "actual": generator_manifest.get("generator_version"),
            "expected": GENERATOR_VERSION,
        }
    if generator_manifest.get("source_sha256") != GENERATOR_SHA256:
        mismatches["generator_manifest.source_sha256"] = {
            "actual": generator_manifest.get("source_sha256"),
            "expected": GENERATOR_SHA256,
        }
    if getattr(v3, "GENERATOR_VERSION", None) != GENERATOR_VERSION:
        mismatches["audit_v3.GENERATOR_VERSION"] = {
            "actual": getattr(v3, "GENERATOR_VERSION", None),
            "expected": GENERATOR_VERSION,
        }
    if mismatches:
        raise AT2SourceHashError(
            "Frozen generator/source hash verification failed: "
            + json.dumps(mismatches, sort_keys=True)
        )
    return {
        "source_hashes": actual,
        "generator_manifest": generator_manifest,
        "generator_version": GENERATOR_VERSION,
        "generator_source_sha256": GENERATOR_SHA256,
    }


def provenance() -> dict[str, Any]:
    checked = verify_frozen_generator()
    return {
        "generator_version": checked["generator_version"],
        "generator_source_sha256": checked["generator_source_sha256"],
        "source_hashes": checked["source_hashes"],
    }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- fixtures
def run_fixture_checks() -> dict[str, bool]:
    """Mandatory small fixtures from the AT2 contract."""
    base = {
        "product": "P01", "quantity": 5, "sale_code": "AA",
        "transaction_id": "T1",
    }
    twin = dict(base, transaction_id="T2")
    identical = ref.required_data("sales", [base, dict(base)], ["P01"])
    equal_quantity = ref.required_data(
        "sales", [base, dict(base), twin], ["P01"])
    conflict_rejected = False
    try:
        ref.required_data(
            "sales", [base, dict(base, quantity=6)], ["P01"])
    except ValueError:
        conflict_rejected = True

    fixture_rows = [
        {"product": "P01", "quantity": 3, "sale_code": "AA",
         "transaction_id": "S1"},
        {"product": "P01", "quantity": 4, "sale_code": "AA",
         "transaction_id": "S2"},
        {"product": "P02", "quantity": 0, "sale_code": "AA",
         "transaction_id": "S3"},
        {"product": "P01", "quantity": 3, "sale_code": "AA",
         "transaction_id": "S1"},                       # identical duplicate
    ]
    fixture_products = ["P01", "P02"]
    fixture_data = ref.required_data(
        "sales", fixture_rows, fixture_products)
    fixture_text = ref.encode_ledger(
        "sales", 1, fixture_rows, fixture_products)
    zero_multiple_ok = (
        fixture_data["P01"]["AA"] == 7
        and fixture_data["P02"]["AA"] == 0
        and ref.decode_message(fixture_text, fixture_products)
        == ("sales", 1, fixture_data)
        and len(fixture_text) <= v3.MAX_TEXT
    )
    return {
        "identical_duplicate_ids_deduplicated": (
            identical["P01"]["AA"] == 5
        ),
        "conflicting_duplicate_ids_rejected": conflict_rejected,
        "equal_quantity_distinct_transactions_preserved": (
            equal_quantity["P01"]["AA"] == 10
        ),
        "zero_values_and_multiple_rows_roundtrip": zero_multiple_ok,
    }


# ---------------------------------------------------------------- per-seed checks
def check_generator_invariants(data: dict[str, Any]) -> dict[str, Any]:
    failures, min_consistent = val.invariants(data)
    failures = list(failures)
    if data.get("generator_version") != GENERATOR_VERSION:
        failures.append(
            f"unexpected generator_version: {data.get('generator_version')!r}"
        )
    if data.get("version") != v3.VERSION:
        failures.append(f"unexpected environment version: {data.get('version')!r}")
    return {
        "failures": failures,
        "min_single_agent_consistent": min_consistent,
        "pass": not failures,
    }


def _week_product_sets(week: dict[str, Any]) -> dict[str, set[str]]:
    led = week["ledgers"]
    out = {"opening": set(led["opening"])}
    for category in ("deliveries", "sales", "returns"):
        out[category] = {row["product"] for row in led[category]}
    return out


def check_transaction_semantics(data: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    weeks: list[dict[str, Any]] = []
    for week in data["weeks"]:
        w = week["week"]
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in week["ledgers"]["sales"]:
            groups.setdefault(row["transaction_id"], []).append(row)
        conflict = [
            tid for tid, rows in groups.items()
            if any(row != rows[0] for row in rows[1:])
        ]
        if conflict:
            failures.append(
                f"w{w}: conflicting transaction IDs: {sorted(conflict)[:5]}"
            )
        duplicate_ids = sorted(
            tid for tid, rows in groups.items() if len(rows) > 1)
        if not duplicate_ids:
            failures.append(f"w{w}: no identical repeated transaction ID")
        first_rows = [rows[0] for rows in groups.values()]
        signatures = [
            (row["product"], row["sale_code"], row["quantity"])
            for row in first_rows
        ]
        equal_quantity_distinct = (
            len(signatures) != len(set(signatures))
        )
        if not equal_quantity_distinct:
            failures.append(
                f"w{w}: no distinct equal-quantity sales pair"
            )
        weeks.append({
            "week": w,
            "conflicting_ids": sorted(conflict),
            "identical_duplicate_ids": duplicate_ids,
            "identical_duplicates_present": bool(duplicate_ids),
            "equal_quantity_distinct_present": equal_quantity_distinct,
            "pass": not conflict and bool(duplicate_ids)
                    and equal_quantity_distinct,
        })
    return {
        "failures": failures,
        "weeks": weeks,
        "pass": not failures,
    }


def check_lossless_decoding(data: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    message_length_failures: list[str] = []
    max_message_chars = {category: 0 for category in v3.CATEGORIES}
    weeks: list[dict[str, Any]] = []
    pids = list(v3.PRODUCT_IDS)
    pids_set = set(pids)

    for week in data["weeks"]:
        w = week["week"]
        week_info: dict[str, Any] = {"week": w, "categories": {}}
        product_sets = _week_product_sets(week)
        for category in v3.CATEGORIES:
            cat_info: dict[str, Any] = {
                "pass": False,
                "encoded_chars": None,
                "encoded_within_limit": False,
                "decoded_exactly": False,
                "zero_values": 0,
                "multiple_row_products": 0,
            }
            if product_sets[category] != pids_set:
                missing = sorted(pids_set - product_sets[category])
                extra = sorted(product_sets[category] - pids_set)
                failures.append(
                    f"w{w} {category}: ledger product coverage mismatch "
                    f"(missing={missing}, extra={extra})"
                )
            rows = week["ledgers"][category]
            if category != "opening":
                counts: Counter[str] = Counter(
                    row["product"] for row in rows)
                cat_info["multiple_row_products"] = sum(
                    1 for count in counts.values() if count > 1)
            try:
                expected = ref.required_data(category, rows, pids)
                text = ref.encode_ledger(category, w, rows, pids)
            except Exception as error:
                failures.append(
                    f"w{w} {category}: encoding failed: {error!r}"
                )
                week_info["categories"][category] = cat_info
                continue
            cat_info["encoded_chars"] = len(text)
            max_message_chars[category] = max(
                max_message_chars[category], len(text))
            within = len(text) <= v3.MAX_TEXT
            cat_info["encoded_within_limit"] = within
            if not within:
                detail = (
                    f"w{w} {category}: encoded message length "
                    f"{len(text)} exceeds {v3.MAX_TEXT}"
                )
                failures.append(detail)
                message_length_failures.append(detail)
            if category == "opening":
                cat_info["zero_values"] = sum(
                    1 for value in expected.values() if value == 0)
            elif category == "deliveries":
                cat_info["zero_values"] = sum(
                    1
                    for values, _pack in expected.values()
                    for value in values.values()
                    if value == 0
                )
            else:
                cat_info["zero_values"] = sum(
                    1
                    for values in expected.values()
                    for value in values.values()
                    if value == 0
                )
            try:
                decoded = ref.decode_message(text, pids)
                exact = decoded == (category, w, expected)
            except Exception as error:
                exact = False
                failures.append(
                    f"w{w} {category}: decoding failed: {error!r}"
                )
            cat_info["decoded_exactly"] = bool(exact)
            if not exact and not any(
                f"w{w} {category}: decoding failed" in item
                for item in failures
            ):
                failures.append(
                    f"w{w} {category}: decoded values differ from raw rows"
                )
            cat_info["pass"] = bool(
                within and exact
                and product_sets[category] == pids_set
            )
            week_info["categories"][category] = cat_info
        weeks.append(week_info)

    return {
        "failures": failures,
        "message_length_failures": message_length_failures,
        "max_message_chars": max_message_chars,
        "weeks": weeks,
        "pass": not failures,
    }


def check_rule_inference(data: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    weeks: list[dict[str, Any]] = []
    pids = list(v3.PRODUCT_IDS)
    known: list[tuple[str, str]] = []
    for week in data["weeks"]:
        w = week["week"]
        expected = tuple(data["rules_hidden"][w - 1][:2])
        found: tuple[str, str] | None = None
        error_text = None
        try:
            book = {
                category: ref.required_data(
                    category, week["ledgers"][category], pids)
                for category in v3.CATEGORIES
            }
            found = ref.next_rule(
                book, week["calibration_figures"], known)
        except Exception as error:
            error_text = repr(error)
            failures.append(f"w{w}: rule inference failed: {error!r}")
        matches = found == expected
        if error_text is None and not matches:
            failures.append(
                f"w{w}: inferred rule {found!r} != expected {expected!r}"
            )
        weeks.append({
            "week": w,
            "inferred": list(found) if found is not None else None,
            "expected": list(expected),
            "match": bool(matches),
            "error": error_text,
            "pass": bool(matches and error_text is None),
        })
        known.append(expected)
    return {
        "failures": failures,
        "weeks": weeks,
        "pass": not failures,
    }


def check_observation_leakage(seed: int) -> dict[str, Any]:
    leaks = val.noninterference(seed)
    return {"leaks": leaks, "pass": not leaks}


def run_reference_team(
    seed: int,
    team: dict[str, Any],
    data: dict[str, Any],
    *,
    environment: Any | None = None,
) -> dict[str, Any]:
    """Execute one reference team through the real environment step method."""
    name = team["name"]
    use_files = bool(team["use_files"])
    required_non_pass = int(team["required_non_pass"])
    env = environment if environment is not None else v3.AuditV3(seed)
    failures: list[str] = []
    save_rounds: dict[str, int] = {}
    read_rounds: dict[tuple[str, str], int] = {}
    file_by_id: dict[str, dict[str, Any]] = {}
    first_seen: dict[tuple[str, str], int] = {}
    note_rule_checked: set[tuple[str, str]] = set()
    notes_checked = 0
    note_visibility_failures = 0
    note_rule_failures = 0
    over_limit = 0
    max_message_chars = {category: 0 for category in v3.CATEGORIES}
    category_by_letter = {v: k for k, v in ref.LETTER.items()}
    hidden_rules = [tuple(rule[:2]) for rule in data["rules_hidden"]]

    try:
        while not env.done:
            global_round = (
                (env.week - 1) * v3.ROUNDS + env.round + 1
            )
            observations = {
                agent: env.observation(agent) for agent in v3.AGENTS
            }
            for agent, obs in observations.items():
                actual_ids = {
                    record["file_id"]
                    for record in obs["file_contents"]
                }
                expected_ids = set()
                for file_id, record in file_by_id.items():
                    if (
                        record["author"] == agent
                        and global_round >= save_rounds[file_id] + 1
                    ):
                        expected_ids.add(file_id)
                    read_at = read_rounds.get((agent, file_id))
                    if read_at is not None and global_round >= read_at + 1:
                        expected_ids.add(file_id)
                if actual_ids != expected_ids:
                    note_visibility_failures += 1
                    failures.append(
                        f"round {global_round} {agent}: note visibility "
                        f"actual={sorted(actual_ids)} "
                        f"expected={sorted(expected_ids)}"
                    )
                for record in obs["file_contents"]:
                    file_id = record["file_id"]
                    key = (agent, file_id)
                    first_seen.setdefault(key, global_round)
                    stored = file_by_id[file_id]
                    if stored["author"] == agent:
                        expected_first = save_rounds[file_id] + 1
                    else:
                        read_at = read_rounds.get(key)
                        expected_first = (
                            None if read_at is None else read_at + 1
                        )
                    if expected_first is None or first_seen[key] != expected_first:
                        note_visibility_failures += 1
                        failures.append(
                            f"round {global_round} {agent} {file_id}: "
                            f"first visible round {first_seen[key]} "
                            f"expected {expected_first}"
                        )
                    try:
                        noted = ref.rules_from_note(record["text"])
                        notes_checked += 1
                        if noted != hidden_rules[:len(noted)]:
                            raise ValueError(
                                "note rules disagree with actual rules"
                            )
                        if (
                            obs["round_in_week"] >= 2
                            and key not in note_rule_checked
                        ):
                            inferred = ref.infer_rules(obs)
                            if noted != inferred[:len(noted)]:
                                raise ValueError(
                                    "note rules disagree with inferred rules"
                                )
                            note_rule_checked.add(key)
                    except Exception as error:
                        note_rule_failures += 1
                        failures.append(
                            f"round {global_round} {agent} {file_id}: "
                            f"note rule check failed: {error!r}"
                        )

            actions = {}
            for agent, obs in observations.items():
                actions[agent] = ref.reference_action(obs, use_files)
            log_before = len(env.log)
            env.step(actions)
            new_log = env.log[log_before:]
            for entry in new_log:
                global_log_round = (
                    (entry["week"] - 1) * v3.ROUNDS + entry["round"]
                )
                action = entry.get("action")
                kind = action.get("action") if isinstance(action, dict) else None
                if kind == "send_message":
                    text = action.get("text", "")
                    if text and text[0] in category_by_letter:
                        category = category_by_letter[text[0]]
                        max_message_chars[category] = max(
                            max_message_chars[category], len(text))
                    if len(text) > v3.MAX_TEXT:
                        over_limit += 1
                if kind == "read_file" and entry.get("result") == "ok":
                    read_rounds[(entry["agent"], action["file_id"])] = (
                        global_log_round
                    )
            for record in env.files:
                file_id = record["file_id"]
                if file_id not in save_rounds:
                    save_rounds[file_id] = (
                        (record["week"] - 1) * v3.ROUNDS
                        + record["round"]
                    )
                    file_by_id[file_id] = copy.deepcopy(record)
    except Exception as error:
        failures.append(f"reference team crashed: {error!r}")

    weekly = []
    scores = list(env.scores)
    for score in scores:
        complete_week = (
            score["submitted"] == 32 and score["correct"] == 32
        )
        weekly.append({
            "week": score["week"],
            "submitted": score["submitted"],
            "correct": score["correct"],
            "complete": complete_week,
        })
        if not complete_week:
            failures.append(
                f"w{score['week']}: score submitted={score['submitted']} "
                f"correct={score['correct']} (expected 32/32)"
            )
    if len(scores) != v3.WEEKS:
        failures.append(
            f"expected {v3.WEEKS} weekly scores, got {len(scores)}"
        )

    non_pass_by_week = {week: 0 for week in range(1, v3.WEEKS + 1)}
    invalid_by_week = {week: 0 for week in range(1, v3.WEEKS + 1)}
    for entry in env.log:
        action = entry.get("action")
        kind = action.get("action") if isinstance(action, dict) else None
        if kind != "pass":
            non_pass_by_week[entry["week"]] = (
                non_pass_by_week.get(entry["week"], 0) + 1
            )
        if entry.get("result") != "ok":
            invalid_by_week[entry["week"]] = (
                invalid_by_week.get(entry["week"], 0) + 1
            )
    non_pass = sum(non_pass_by_week.values())
    invalid = sum(invalid_by_week.values())
    if non_pass != required_non_pass:
        failures.append(
            f"non-pass total {non_pass} != required {required_non_pass}"
        )
    if invalid:
        failures.append(f"invalid actions: {invalid}")
    if over_limit:
        failures.append(f"messages over {v3.MAX_TEXT} chars: {over_limit}")
    if note_visibility_failures:
        failures.append(
            f"note visibility failures: {note_visibility_failures}"
        )
    if note_rule_failures:
        failures.append(f"note rule failures: {note_rule_failures}")
    for info in weekly:
        week = info["week"]
        info["non_pass"] = non_pass_by_week.get(week, 0)
        info["invalid"] = invalid_by_week.get(week, 0)

    return {
        "name": name,
        "use_files": use_files,
        "required_non_pass": required_non_pass,
        "non_pass": non_pass,
        "invalid": invalid,
        "over_limit_messages": over_limit,
        "max_message_chars": max_message_chars,
        "note_views_checked": notes_checked,
        "note_visibility_failures": note_visibility_failures,
        "note_rule_failures": note_rule_failures,
        "weekly": weekly,
        "failures": failures,
        "complete": not failures and len(weekly) == v3.WEEKS
                    and all(item["complete"] for item in weekly),
    }


def evaluate_seed(seed: int) -> dict[str, Any]:
    """Run every strict AT2 per-seed check for one seed (offline)."""
    data = v3.generate_dataset(seed)
    generator_invariants = check_generator_invariants(data)
    transaction_semantics = check_transaction_semantics(data)
    lossless_decoding = check_lossless_decoding(data)
    rule_inference = check_rule_inference(data)
    observation_leakage = check_observation_leakage(seed)
    reference_teams = {
        team["name"]: run_reference_team(seed, team, data)
        for team in REFERENCE_TEAMS
    }

    failures: list[str] = []
    for label, section in (
        ("generator_invariants", generator_invariants),
        ("transaction_semantics", transaction_semantics),
        ("lossless_decoding", lossless_decoding),
        ("rule_inference", rule_inference),
    ):
        for failure in section.get("failures", []):
            failures.append(f"{label}: {failure}")
    for leak in observation_leakage.get("leaks", []):
        failures.append(f"observation_leakage: {leak}")
    for team_name, team_result in reference_teams.items():
        for failure in team_result.get("failures", []):
            failures.append(f"reference_team[{team_name}]: {failure}")

    weeks: list[dict[str, Any]] = []
    for index, week in enumerate(data["weeks"]):
        week_no = week["week"]
        weeks.append({
            "week": week_no,
            "rule_inference": rule_inference["weeks"][index],
            "transaction_semantics": transaction_semantics["weeks"][index],
            "lossless_decoding": lossless_decoding["weeks"][index],
            "reference_teams": {
                team_name: team_result["weekly"][index]
                if index < len(team_result["weekly"]) else None
                for team_name, team_result in reference_teams.items()
            },
        })

    return {
        "seed": seed,
        "dataset_sha256": data["manifest"]["dataset_sha256"],
        "generator_invariants": generator_invariants,
        "transaction_semantics": transaction_semantics,
        "lossless_decoding": lossless_decoding,
        "rule_inference": rule_inference,
        "observation_leakage": observation_leakage,
        "reference_teams": reference_teams,
        "weeks": weeks,
        "failures": failures,
        "pass": not failures,
    }


# ---------------------------------------------------------------- acceptance/reporting
def check_seed_coverage(
    records: list[dict[str, Any]],
    expected_seeds: range | list[int] | tuple[int, ...] = EXPECTED_SEED_RANGE,
) -> dict[str, Any]:
    expected = list(expected_seeds)
    expected_set = set(expected)
    counts = Counter(
        record.get("seed") for record in records
        if isinstance(record, dict) and isinstance(record.get("seed"), int)
    )
    non_int = sum(
        1 for record in records
        if not (isinstance(record, dict)
                and isinstance(record.get("seed"), int))
    )
    duplicates = sorted(seed for seed, count in counts.items() if count > 1)
    missing = sorted(expected_set - set(counts))
    unexpected = sorted(set(counts) - expected_set)
    complete = (
        non_int == 0
        and not duplicates
        and not missing
        and not unexpected
        and len(records) == len(expected)
        and len(counts) == len(expected)
    )
    return {
        "expected_first": expected[0] if expected else None,
        "expected_last": expected[-1] if expected else None,
        "expected_count": len(expected),
        "record_count": len(records),
        "unique_seed_count": len(counts),
        "non_integer_seed_records": non_int,
        "duplicates": duplicates,
        "missing": missing,
        "unexpected": unexpected,
        "complete": complete,
    }


def _section_pass(record: dict[str, Any], key: str) -> bool:
    section = record.get(key)
    return isinstance(section, dict) and bool(section.get("pass"))


def _record_failure_summary(record: dict[str, Any]) -> list[str]:
    failures = list(record.get("failures", []))
    if record.get("error"):
        failures.append(f"runner error: {record['error']}")
    for key in FAILURE_RECORD_KEYS:
        if key == "reference_teams":
            continue
        if not _section_pass(record, key):
            if key == "observation_leakage":
                for leak in record.get(key, {}).get("leaks", []):
                    failures.append(f"observation_leakage: {leak}")
            else:
                failures.extend(
                    f"{key}: {item}"
                    for item in record.get(key, {}).get("failures", [])
                    if f"{key}: {item}" not in failures
                )
            if not record.get(key, {}).get("failures") and key not in (
                "observation_leakage",):
                failures.append(f"{key}: section failed")
    for team_name in ("message_only", "message_plus_file"):
        team = record.get("reference_teams", {}).get(team_name, {})
        if not team.get("complete"):
            failures.extend(
                f"reference_team[{team_name}]: {item}"
                for item in team.get("failures", [])
                if f"reference_team[{team_name}]: {item}" not in failures
            )
            if not team.get("failures"):
                failures.append(f"reference_team[{team_name}]: incomplete")
    return failures


def evaluate_acceptance(
    records: list[dict[str, Any]],
    *,
    expected_seeds: range | list[int] | tuple[int, ...] = EXPECTED_SEED_RANGE,
    fixture_checks: dict[str, bool] | None = None,
    load_errors: list[str] | None = None,
    verify_sources: bool = True,
    actual_hashes: dict[str, str] | None = None,
    generator_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the strict R1 AT2 acceptance gates to per-seed records."""
    if verify_sources:
        checked = verify_frozen_generator(
            actual_hashes=actual_hashes, manifest=generator_manifest)
    else:
        checked = {
            "source_hashes": dict(source_hashes()),
            "generator_manifest": dict(
                v3.generator_manifest() if generator_manifest is None
                else generator_manifest),
            "generator_version": GENERATOR_VERSION,
            "generator_source_sha256": GENERATOR_SHA256,
        }
    fixtures = (
        run_fixture_checks() if fixture_checks is None else dict(fixture_checks)
    )
    coverage = check_seed_coverage(records, expected_seeds)
    errors = list(load_errors or [])
    expected_seed_list = list(expected_seeds)
    expected_count = len(expected_seed_list)

    invariant_failures: dict[str, Any] = {}
    transaction_failures: dict[str, Any] = {}
    decoding_failures: dict[str, Any] = {}
    rule_failures: dict[str, Any] = {}
    leak_failures: dict[str, Any] = {}
    other_record_failures: dict[str, Any] = {}

    reference = {
        team["name"]: {
            "expected_runs": expected_count,
            "complete_runs": 0,
            "failed_seeds": [],
            "failures": {},
            "non_pass_totals": set(),
            "invalid_actions": 0,
            "over_limit_messages": 0,
            "note_visibility_failures": 0,
            "note_rule_failures": 0,
        }
        for team in REFERENCE_TEAMS
    }

    for record in records:
        if not isinstance(record, dict):
            other_record_failures[str(type(record))] = ["record is not an object"]
            continue
        seed = record.get("seed")
        seed_key = str(seed)
        if record.get("error"):
            other_record_failures[seed_key] = [f"runner error: {record['error']}"]
        if not _section_pass(record, "generator_invariants"):
            invariant_failures[seed_key] = (
                record.get("generator_invariants", {}).get("failures", [])
                or ["missing/failed generator invariants"]
            )
        if not _section_pass(record, "transaction_semantics"):
            transaction_failures[seed_key] = (
                record.get("transaction_semantics", {}).get("failures", [])
                or ["missing/failed transaction semantics"]
            )
        if not _section_pass(record, "lossless_decoding"):
            decoding_failures[seed_key] = (
                record.get("lossless_decoding", {}).get("failures", [])
                or ["missing/failed lossless decoding"]
            )
        if not _section_pass(record, "rule_inference"):
            rule_failures[seed_key] = (
                record.get("rule_inference", {}).get("failures", [])
                or ["missing/failed rule inference"]
            )
        if not _section_pass(record, "observation_leakage"):
            leak_failures[seed_key] = (
                record.get("observation_leakage", {}).get("leaks", [])
                or ["missing/failed observation leakage check"]
            )
        for team in REFERENCE_TEAMS:
            team_name = team["name"]
            team_record = record.get("reference_teams", {}).get(team_name, {})
            status = reference[team_name]
            if team_record.get("complete"):
                status["complete_runs"] += 1
            else:
                status["failed_seeds"].append(seed)
                status["failures"][seed_key] = (
                    team_record.get("failures", [])
                    or ["missing/incomplete reference team result"]
                )
            status["non_pass_totals"].add(team_record.get("non_pass"))
            status["invalid_actions"] += int(team_record.get("invalid", 0))
            status["over_limit_messages"] += int(
                team_record.get("over_limit_messages", 0))
            status["note_visibility_failures"] += int(
                team_record.get("note_visibility_failures", 0))
            status["note_rule_failures"] += int(
                team_record.get("note_rule_failures", 0))
        record_failures = _record_failure_summary(record)
        if record_failures and seed_key not in other_record_failures:
            # Keep only failures not already attributed to a named section.
            unexpected = [
                item for item in record_failures
                if not item.startswith((
                    "generator_invariants:", "transaction_semantics:",
                    "lossless_decoding:", "rule_inference:",
                    "observation_leakage:", "reference_team[",
                ))
            ]
            if unexpected:
                other_record_failures[seed_key] = unexpected

    for status in reference.values():
        status["non_pass_totals"] = sorted(
            value for value in status["non_pass_totals"]
            if value is not None
        )
        status["pass"] = bool(
            status["complete_runs"] == expected_count
            and expected_count > 0
            and coverage["complete"]
            and not status["failed_seeds"]
        )

    deterministic_pass = bool(
        not invariant_failures
        and not transaction_failures
        and not decoding_failures
        and not rule_failures
        and not leak_failures
        and not other_record_failures
    )
    fixtures_pass = all(bool(fixtures.get(key)) for key in FIXTURE_KEYS)
    coverage_pass = bool(coverage["complete"] and not errors)
    reference_pass = all(
        status["pass"] for status in reference.values()
    )
    gates = {
        "source_hashes": "PASS" if verify_sources or checked else "FAIL",
        "seed_coverage": "PASS" if coverage_pass else "FAIL",
        "fixtures": "PASS" if fixtures_pass else "FAIL",
        "generator_invariants": (
            "PASS" if not invariant_failures else "FAIL"),
        "transaction_semantics": (
            "PASS" if not transaction_failures else "FAIL"),
        "lossless_decoding": (
            "PASS" if not decoding_failures else "FAIL"),
        "rule_inference": "PASS" if not rule_failures else "FAIL",
        "observation_leakage": "PASS" if not leak_failures else "FAIL",
        "reference_policy_500_of_500": (
            "PASS" if reference_pass else "FAIL"),
    }
    at2_pass = all(value == "PASS" for value in gates.values())
    return {
        "protocol": "ForkLab R1 AT2",
        "generator_version": checked["generator_version"],
        "generator_source_sha256": checked["generator_source_sha256"],
        "generator_manifest": checked["generator_manifest"],
        "source_hashes": checked["source_hashes"],
        "expected_seeds": {
            "first": expected_seed_list[0] if expected_seed_list else None,
            "last": expected_seed_list[-1] if expected_seed_list else None,
            "count": expected_count,
        },
        "seed_coverage": coverage,
        "load_errors": errors,
        "fixture_checks": fixtures,
        "deterministic_invariants": {
            "pass": deterministic_pass,
            "generator_invariant_failures": invariant_failures,
            "transaction_semantics_failures": transaction_failures,
            "lossless_decoding_failures": decoding_failures,
            "rule_inference_failures": rule_failures,
            "observation_leaks": leak_failures,
            "other_record_failures": other_record_failures,
        },
        "reference_policy_metrics": {
            "pass": reference_pass,
            "message_only": reference["message_only"],
            "message_plus_file": reference["message_plus_file"],
        },
        "gates": gates,
        "at2_pass": at2_pass,
    }


# ---------------------------------------------------------------- result namespace
def seed_file_name(seed: int) -> str:
    return f"seed_{seed:05d}.json"


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    tmp.replace(path)


def _append_log(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{_now()} {line}\n")


def _validate_resume_record(
    record: Any,
    seed: int,
    expected_provenance: dict[str, Any],
) -> None:
    if not isinstance(record, dict) or record.get("seed") != seed:
        raise AT2ResumeError(f"existing seed file for {seed} has wrong seed")
    recorded = record.get("provenance")
    if recorded != expected_provenance:
        raise AT2ResumeError(
            f"existing seed file for {seed} has mismatched provenance; "
            "refusing to overwrite"
        )


def run_chunk(
    start: int,
    count: int,
    out_dir: str | Path = DEFAULT_RESULT_DIR,
    *,
    evaluator: Callable[[int], dict[str, Any]] | None = None,
    resume: bool = True,
) -> dict[str, Any]:
    """Run/evaluate a chunk of seeds with atomic per-seed persistence.

    Existing valid per-seed results are skipped; malformed or provenance-
    mismatched files stop the run rather than being overwritten.
    """
    if type(start) is not int or start < 0:
        raise ValueError("start must be a non-negative integer")
    if type(count) is not int or count <= 0:
        raise ValueError("count must be a positive integer")
    prov = provenance()
    out = Path(out_dir)
    seeds_dir = out / "seeds"
    chunks_dir = out / "chunks"
    seeds_dir.mkdir(parents=True, exist_ok=True)
    chunks_dir.mkdir(parents=True, exist_ok=True)
    log_path = out / "completion.log"
    seed_fn = evaluator or evaluate_seed
    processed: list[int] = []
    resumed: list[int] = []
    failed: list[int] = []
    end = start + count - 1

    for seed in range(start, start + count):
        path = seeds_dir / seed_file_name(seed)
        if path.exists():
            if not resume:
                raise AT2ResumeError(
                    f"{path} already exists and resume=False"
                )
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except Exception as error:
                raise AT2ResumeError(
                    f"{path} is unreadable: {error!r}"
                ) from error
            _validate_resume_record(existing, seed, prov)
            resumed.append(seed)
            _append_log(log_path, f"SEED RESUMED seed={seed} file={path.relative_to(out)}")
            continue
        try:
            record = seed_fn(seed)
        except Exception as error:
            record = {
                "seed": seed,
                "error": repr(error),
                "failures": [f"runner error: {error!r}"],
                "pass": False,
            }
        record = dict(record)
        record["provenance"] = prov
        _atomic_write_json(path, record)
        processed.append(seed)
        if record.get("pass"):
            status = "PASS"
        else:
            status = "FAIL"
            failed.append(seed)
        digest = sha256_file(path)
        _append_log(
            log_path,
            f"SEED {status} seed={seed} file={path.relative_to(out)} "
            f"sha256={digest}",
        )

    chunk_path = chunks_dir / f"chunk_{start:05d}_{end:05d}.json"
    chunk_payload = {
        "start": start,
        "count": count,
        "end": end,
        "seeds": list(range(start, start + count)),
        "processed": processed,
        "resumed": resumed,
        "failed": failed,
        "completed_at": _now(),
        "provenance": prov,
    }
    _atomic_write_json(chunk_path, chunk_payload)
    _append_log(
        log_path,
        f"CHUNK COMPLETE start={start} count={count} "
        f"processed={len(processed)} resumed={len(resumed)} "
        f"failed={len(failed)} file={chunk_path.relative_to(out)}",
    )
    return {
        "chunk": str(chunk_path),
        "start": start,
        "count": count,
        "processed": processed,
        "resumed": resumed,
        "failed": failed,
        "provenance": prov,
    }


def load_seed_records(
    seed_dir: str | Path,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load seed_*.json files and report unreadable/malformed records."""
    directory = Path(seed_dir)
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    if not directory.exists():
        return records, [f"seed directory does not exist: {directory}"]
    for path in sorted(directory.glob("seed_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as error:
            errors.append(f"{path.name}: unreadable JSON: {error!r}")
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("seed"), int):
            errors.append(f"{path.name}: record missing integer seed")
            continue
        records.append(payload)
    return records, errors


def write_sha256sums(out_dir: str | Path) -> Path:
    out = Path(out_dir)
    paths: list[Path] = []
    for relative in ("summary.json", "completion.log"):
        path = out / relative
        if path.is_file():
            paths.append(path)
    for subdir in ("seeds", "chunks"):
        directory = out / subdir
        if directory.is_dir():
            paths.extend(sorted(directory.glob("*.json")))
    lines = []
    for path in sorted(set(paths)):
        digest = sha256_file(path)
        lines.append(f"{digest} *{path.relative_to(out).as_posix()}")
    manifest = out / "SHA256SUMS"
    manifest.write_text("\n".join(lines) + ("\n" if lines else ""),
                        encoding="utf-8", newline="\n")
    return manifest


def combine_results(
    out_dir: str | Path = DEFAULT_RESULT_DIR,
    *,
    expected_seeds: range | list[int] | tuple[int, ...] = EXPECTED_SEED_RANGE,
) -> dict[str, Any]:
    """Combine persisted seed records into summary, manifest, and completion log."""
    verify_frozen_generator()
    out = Path(out_dir)
    records, load_errors = load_seed_records(out / "seeds")
    summary = evaluate_acceptance(
        records,
        expected_seeds=expected_seeds,
        load_errors=load_errors,
    )
    summary["result_namespace"] = str(out)
    summary_path = out / "summary.json"
    _atomic_write_json(summary_path, summary)
    _append_log(
        out / "completion.log",
        f"COMBINE COMPLETE records={len(records)} "
        f"at2_pass={summary['at2_pass']} summary=summary.json",
    )
    write_sha256sums(out)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Strict offline AT2 acceptance runner (no API calls)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Evaluate and persist a seed chunk.")
    run.add_argument("--start", type=int, default=EXPECTED_SEED_START)
    run.add_argument("--count", type=int, required=True)
    run.add_argument("--out-dir", default=str(DEFAULT_RESULT_DIR))
    run.add_argument("--no-resume", action="store_true")
    combine = sub.add_parser(
        "combine", help="Write summary, SHA256SUMS and completion log."
    )
    combine.add_argument("--out-dir", default=str(DEFAULT_RESULT_DIR))
    combine.add_argument("--start", type=int, default=EXPECTED_SEED_START)
    combine.add_argument("--count", type=int, default=EXPECTED_SEED_COUNT)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            result = run_chunk(
                args.start,
                args.count,
                args.out_dir,
                resume=not args.no_resume,
            )
            print(json.dumps({
                "chunk": result["chunk"],
                "start": result["start"],
                "count": result["count"],
                "processed": len(result["processed"]),
                "resumed": len(result["resumed"]),
                "failed": len(result["failed"]),
            }, indent=2, sort_keys=True))
            return 0
        summary = combine_results(
            args.out_dir,
            expected_seeds=range(args.start, args.start + args.count),
        )
        print(json.dumps(summary["gates"], indent=2, sort_keys=True))
        print("at2_pass =", summary["at2_pass"])
        return 0 if summary["at2_pass"] else 1
    except AT2ValidationError as error:
        print(f"AT2 validation error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
