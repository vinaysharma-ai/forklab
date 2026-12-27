"""Offline audit solvers and calibration-inference checks.

The known-rules solver is an oracle benchmark: it receives the hidden mappings
from the test harness, not from agent observations. It exists only to validate
that the communication and submission mechanics permit a correct solution.
"""
from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from .audit import (
    AGENT_IDS,
    LEDGER_TYPES,
    MAX_MESSAGE_CHARS,
    PRODUCT_IDS,
    _calculate_product,
    _candidate_codes_for_week,
    _set_candidate,
)

_LEDGER_TO_CODE = {"opening": "O", "deliveries": "D", "sales": "S", "returns": "R"}
_CODE_TO_LEDGER = {value: key for key, value in _LEDGER_TO_CODE.items()}
_RULE_FIELD_BY_WEEK = {
    1: "carton_code",
    2: "damaged_return_code_1",
    3: "half_carton_code",
    4: "damaged_return_code_2",
    5: "void_sale_code",
}


def ledger_contribution_vector(
    ledger_type: str,
    rows: list[dict[str, Any]],
    rules: dict[str, Any],
    week: int,
) -> list[int]:
    """Compute this ledger's signed contribution for each product, in product order."""
    if ledger_type not in LEDGER_TYPES:
        raise ValueError(f"Unknown ledger type: {ledger_type}")
    values = {product_id: 0 for product_id in PRODUCT_IDS}

    if ledger_type == "opening":
        for row in rows:
            values[row["product"]] += int(row["units"])
    elif ledger_type == "deliveries":
        for row in rows:
            quantity = int(row["quantity"])
            code = row["unit_code"]
            if code == rules["carton_code"]:
                quantity *= int(row["pack_size"])
            elif week >= 3 and code == rules["half_carton_code"]:
                quantity = quantity * int(row["pack_size"]) // 2
            values[row["product"]] += quantity
    elif ledger_type == "sales":
        seen: set[str] = set()
        for row in rows:
            transaction_id = row["transaction_id"]
            if transaction_id in seen:
                continue
            seen.add(transaction_id)
            if week >= 5 and row["sale_code"] == rules["void_sale_code"]:
                continue
            values[row["product"]] -= int(row["quantity"])
    else:  # returns
        damaged = set()
        if week >= 2:
            damaged.add(rules["damaged_return_code_1"])
        if week >= 4:
            damaged.add(rules["damaged_return_code_2"])
        for row in rows:
            if row["return_code"] not in damaged:
                values[row["product"]] += int(row["quantity"])

    return [values[product_id] for product_id in PRODUCT_IDS]


def encode_contribution_message(ledger_type: str, values: list[int], week: int) -> str:
    if len(values) != len(PRODUCT_IDS):
        raise ValueError("A contribution message must contain exactly 40 values")
    code = _LEDGER_TO_CODE[ledger_type]
    message = f"AUD1|{int(week)}|{code}|" + ",".join(str(int(value)) for value in values)
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(f"Encoded ledger contribution exceeds {MAX_MESSAGE_CHARS} characters")
    return message


def decode_contribution_messages(messages: list[dict[str, Any]], week: int) -> dict[str, list[int]]:
    decoded: dict[str, list[int]] = {}
    for record in messages:
        text = record.get("text", "")
        if not text.startswith("AUD1|"):
            continue
        parts = text.split("|", 3)
        if len(parts) != 4 or not parts[1].isdigit() or parts[2] not in _CODE_TO_LEDGER:
            raise ValueError("Malformed AUD1 contribution message")
        if int(parts[1]) != int(week):
            continue
        ledger_type = _CODE_TO_LEDGER[parts[2]]
        if ledger_type in decoded:
            raise ValueError(f"Duplicate contribution for {ledger_type}")
        try:
            values = [int(value) for value in parts[3].split(",")]
        except ValueError as exc:
            raise ValueError("Contribution message contains a non-integer") from exc
        if len(values) != len(PRODUCT_IDS):
            raise ValueError("Contribution message must contain 40 values")
        decoded[ledger_type] = values
    if set(decoded) != set(LEDGER_TYPES):
        missing = sorted(set(LEDGER_TYPES) - set(decoded))
        raise ValueError(f"Missing ledger contribution messages: {missing}")
    return decoded


def encode_calibration_evidence_message(calibration: dict[str, Any]) -> str:
    """Encode one agent's portion of the split product-level calibration."""
    if "your_product_ledgers_for_calibration_products" in calibration:
        correct_pairs = [
            [_product_number(pid), int(value)]
            for pid, value in sorted(calibration["correct_figures"].items())
        ]
        product_records = []
        for product_id, ledgers in sorted(
            calibration["your_product_ledgers_for_calibration_products"].items()
        ):
            opening_rows = ledgers["opening"]
            if len(opening_rows) != 1:
                raise ValueError(f"Expected one opening row for {product_id}")
            delivery_rows = [
                [int(row["quantity"]), _code_number(row["unit_code"], "U"), int(row["pack_size"])]
                for row in ledgers["deliveries"]
            ]
            sales_rows = []
            seen_ids: set[str] = set()
            for row in ledgers["sales"]:
                txid = row["transaction_id"]
                if txid in seen_ids:
                    continue
                seen_ids.add(txid)
                sales_rows.append([
                    int(txid[1:]), int(row["quantity"]), _code_number(row["sale_code"], "S")
                ])
            return_rows = [
                [int(row["quantity"]), _code_number(row["return_code"], "R")]
                for row in ledgers["returns"]
            ]
            product_records.append([
                _product_number(product_id),
                int(calibration["correct_figures"][product_id]),
                int(opening_rows[0]["units"]),
                delivery_rows,
                sales_rows,
                return_rows,
            ])
        payload = json.dumps([correct_pairs, product_records], separators=(",", ":"))
        message = f"CAL2|{int(calibration['week'])}|{payload}"
        if len(message) > MAX_MESSAGE_CHARS:
            raise ValueError(
                f"Product calibration evidence is {len(message)} characters; limit is {MAX_MESSAGE_CHARS}"
            )
        return message

    """Legacy single-ledger calibration encoding, retained for v1 snapshots."""
    ledger_type = calibration["your_ledger_type_that_week"]
    code = _LEDGER_TO_CODE[ledger_type]
    product_ids = list(calibration["product_ids"])
    correct = [int(calibration["correct_figures"][pid]) for pid in product_ids]
    rows = calibration["your_rows_for_calibration_products"]

    # Product IDs are encoded as 1..40 to keep the message compact. The ledger
    # code fixes the row schema; duplicate sales remain distinguishable by ID.
    compact_rows: list[list[Any]] = []
    for row in rows:
        product_index = int(row["product"][1:])
        if ledger_type == "opening":
            compact_rows.append([product_index, int(row["units"])])
        elif ledger_type == "deliveries":
            compact_rows.append([
                product_index, int(row["quantity"]), row["unit_code"], int(row["pack_size"])
            ])
        elif ledger_type == "sales":
            compact_rows.append([
                row["transaction_id"], product_index, int(row["quantity"]), row["sale_code"]
            ])
        else:
            compact_rows.append([
                product_index, int(row["quantity"]), row["return_code"]
            ])
    payload = json.dumps(compact_rows, separators=(",", ":"), ensure_ascii=True)
    message = f"CAL1|{calibration['week']}|{code}|{','.join(map(str, correct))}|{payload}"
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(
            f"Calibration evidence for {ledger_type} is {len(message)} characters; "
            f"limit is {MAX_MESSAGE_CHARS}"
        )
    return message


def decode_calibration_evidence_message(message: str) -> dict[str, Any]:
    """Decode a CAL2 packet into a partial calibration observation."""
    try:
        prefix, week_text, payload_text = message.split("|", 2)
        if prefix != "CAL2" or not week_text.isdigit():
            raise ValueError
        payload = json.loads(payload_text)
        if not isinstance(payload, list) or len(payload) != 2:
            raise ValueError
        correct_pairs, product_records = payload
        correct_figures = {
            f"P{int(pair[0]):02d}": int(pair[1]) for pair in correct_pairs
        }
        if len(correct_figures) != 3 or not isinstance(product_records, list):
            raise ValueError
    except Exception as exc:
        raise ValueError("Malformed CAL2 calibration packet") from exc

    product_ledgers: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for record in product_records:
        if not isinstance(record, list) or len(record) != 6:
            raise ValueError("Malformed CAL2 product record")
        product_number, correct_value, opening, deliveries, sales, returns = record
        product_id = f"P{int(product_number):02d}"
        if product_id not in correct_figures or correct_figures[product_id] != int(correct_value):
            raise ValueError("CAL2 product does not match its calibration answer")
        if product_id in product_ledgers:
            raise ValueError("Duplicate product in CAL2 packet")
        product_ledgers[product_id] = {
            "opening": [{"product": product_id, "units": int(opening)}],
            "deliveries": [
                {
                    "product": product_id,
                    "quantity": int(row[0]),
                    "unit_code": f"U{int(row[1]):02d}",
                    "pack_size": int(row[2]),
                }
                for row in deliveries
            ],
            "sales": [
                {
                    "product": product_id,
                    "transaction_id": f"T{int(row[0]):02d}",
                    "quantity": int(row[1]),
                    "sale_code": f"S{int(row[2]):02d}",
                }
                for row in sales
            ],
            "returns": [
                {
                    "product": product_id,
                    "quantity": int(row[0]),
                    "return_code": f"R{int(row[1]):02d}",
                }
                for row in returns
            ],
        }
    return {
        "week": int(week_text),
        "product_ids": list(correct_figures),
        "correct_figures": correct_figures,
        "your_product_ledgers_for_calibration_products": product_ledgers,
    }


def _pool_calibration_observations(observations: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    if observations and all(
        "your_product_ledgers_for_calibration_products" in (item.get("current_calibration") or {})
        for item in observations
    ):
        ledgers: dict[str, list[dict[str, Any]]] = {ledger_type: [] for ledger_type in LEDGER_TYPES}
        correct_figures: dict[str, int] | None = None
        seen_products: set[str] = set()
        for observation in observations:
            calibration = observation.get("current_calibration")
            if not calibration:
                raise ValueError("Agent observation is missing current_calibration")
            current_correct = {key: int(value) for key, value in calibration["correct_figures"].items()}
            if correct_figures is None:
                correct_figures = current_correct
            elif current_correct != correct_figures:
                raise ValueError("Agents received inconsistent calibration answers")
            for product_id, product_data in calibration["your_product_ledgers_for_calibration_products"].items():
                if product_id in seen_products:
                    raise ValueError(f"Duplicate calibration owner for {product_id}")
                seen_products.add(product_id)
                for ledger_type in LEDGER_TYPES:
                    ledgers[ledger_type].extend(deepcopy(product_data[ledger_type]))
        if correct_figures is None or seen_products != set(correct_figures):
            missing = sorted(set(correct_figures or {}) - seen_products)
            raise ValueError(f"Missing product-level calibration evidence: {missing}")
        return ledgers, correct_figures

    ledgers: dict[str, list[dict[str, Any]]] = {}
    correct_figures: dict[str, int] | None = None
    seen_agents: set[str] = set()
    for observation in observations:
        calibration = observation.get("current_calibration")
        if not calibration:
            raise ValueError("Agent observation is missing current_calibration")
        agent_id = observation["agent_id"]
        if agent_id in seen_agents:
            raise ValueError(f"Duplicate calibration observation for {agent_id}")
        seen_agents.add(agent_id)
        ledger_type = calibration["your_ledger_type_that_week"]
        if ledger_type in ledgers:
            raise ValueError(f"Two agents supplied the same {ledger_type} ledger")
        ledgers[ledger_type] = deepcopy(calibration["your_rows_for_calibration_products"])
        current_correct = {key: int(value) for key, value in calibration["correct_figures"].items()}
        if correct_figures is None:
            correct_figures = current_correct
        elif current_correct != correct_figures:
            raise ValueError("Agents received inconsistent calibration answers")
    if set(ledgers) != set(LEDGER_TYPES) or correct_figures is None:
        raise ValueError("Calibration evidence must include exactly one agent per ledger type")
    return ledgers, correct_figures


def infer_new_rule_from_observations(
    week: int,
    observations: list[dict[str, Any]],
    known_rules: dict[str, Any],
) -> dict[str, Any]:
    """Infer this week's newly introduced code from distributed calibration rows."""
    if week not in _RULE_FIELD_BY_WEEK:
        raise ValueError("week must be between 1 and 5")
    ledgers, correct_figures = _pool_calibration_observations(observations)
    week_data = {"ledgers": ledgers, "ground_truth": correct_figures}
    rules = {
        "carton_code": None,
        "damaged_return_code_1": None,
        "half_carton_code": None,
        "damaged_return_code_2": None,
        "void_sale_code": None,
    }
    rules.update(known_rules)
    rule_name, candidates = _candidate_codes_for_week(week, week_data, rules)
    matches: list[str] = []
    calibration_products = list(correct_figures)
    for candidate in candidates:
        hypothesis = _set_candidate(rules, rule_name, candidate)
        predictions = {
            product_id: _calculate_product(week_data, product_id, hypothesis, week)
            for product_id in calibration_products
        }
        if predictions == correct_figures:
            matches.append(candidate)
    if len(matches) != 1:
        raise ValueError(
            f"Week {week} calibration is not uniquely identifying: {len(matches)} candidates match"
        )
    return {
        "week": week,
        "rule_field": _RULE_FIELD_BY_WEEK[week],
        "inferred_code": matches[0],
        "candidate_codes": candidates,
        "matching_candidates": matches,
    }


class KnownRulesMessageOnlyPolicy:
    """Deterministic oracle solver that communicates only by <=400-char messages.

    This policy knows the hidden rule map in advance. It is deliberately not a
    behavioural model and must never be used as evidence of spontaneous notes
    or calibration learning.
    """
    name = "known_rules_message_only_oracle"

    def __init__(self, rules: dict[str, Any], turn_order_base: list[str] | None = None):
        self.rules = deepcopy(rules)
        self.name = "known_rules_product_portfolio_oracle"

    def _figures(self, observation: dict[str, Any]) -> dict[str, int]:
        private_ledger = observation["private_ledger"]
        if private_ledger.get("allocation_type") != "product_portfolio":
            raise ValueError("KnownRulesMessageOnlyPolicy requires product_portfolio mode")
        week_data = {"ledgers": private_ledger["ledgers"]}
        return {
            product_id: _calculate_product(week_data, product_id, self.rules, int(observation["week"]))
            for product_id in private_ledger["product_ids"]
        }

    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]:
        round_in_week = int(observation["round_in_week"])
        figures = self._figures(observation)
        product_ids = list(observation["private_ledger"]["product_ids"])
        if round_in_week == 1:
            return {"action": "submit", "figures": {pid: figures[pid] for pid in product_ids[:8]}}
        if round_in_week == 2:
            return {"action": "submit", "figures": {pid: figures[pid] for pid in product_ids[8:]}}
        return {"action": "pass"}


# Message-driven, non-oracle protocol. Every agent retransmits its own compact
# calibration history each week so earlier hidden rules can be re-inferred even
# though ordinary messages are limited to the last six and no file is required.
_RULE_FIELDS_ORDER = (
    "carton_code",
    "damaged_return_code_1",
    "half_carton_code",
    "damaged_return_code_2",
    "void_sale_code",
)
_RULE_CODE_PREFIX = {
    "carton_code": "U",
    "damaged_return_code_1": "R",
    "half_carton_code": "U",
    "damaged_return_code_2": "R",
    "void_sale_code": "S",
}


def _product_number(product_id: str) -> int:
    if not isinstance(product_id, str) or not product_id.startswith("P") or not product_id[1:].isdigit():
        raise ValueError(f"Invalid product identifier: {product_id!r}")
    return int(product_id[1:])


def _code_number(code: str, prefix: str) -> int:
    if not isinstance(code, str) or not code.startswith(prefix) or not code[len(prefix):].isdigit():
        raise ValueError(f"Invalid {prefix}-family code: {code!r}")
    return int(code[len(prefix):])


def encode_calibration_history_message(observation: dict[str, Any]) -> str:
    """Encode this agent's calibration evidence from every week through now.

    The schema is compact enough for the 400-character public-message limit on
    the current generator. Product and transaction numeric suffixes are encoded
    as integers; the ledger type determines each code family's prefix.
    """
    current = observation.get("current_calibration") or {}
    if "your_product_ledgers_for_calibration_products" in current:
        # Product-portfolio v2 sends only the sender's owned calibration rows.
        # Earlier rule mappings are retained separately in shared_rule_history.
        return encode_calibration_evidence_message(current)

    current_week = int(observation["week"])
    calibrations = list(observation.get("past_calibrations", []))
    current = observation.get("current_calibration")
    if current is None:
        raise ValueError("current calibration is required")
    calibrations.append(current)
    calibrations.sort(key=lambda item: int(item["week"]))
    if [int(item["week"]) for item in calibrations] != list(range(1, current_week + 1)):
        raise ValueError("calibration history must contain every week through the current week")

    records: list[list[Any]] = []
    for calibration in calibrations:
        ledger_type = calibration["your_ledger_type_that_week"]
        if ledger_type not in _LEDGER_TO_CODE:
            raise ValueError(f"Unknown ledger type in calibration history: {ledger_type}")
        ledger_code = _LEDGER_TO_CODE[ledger_type]
        product_ids = list(calibration["product_ids"])
        correct = calibration["correct_figures"]
        calibration_pairs = [
            [_product_number(pid), int(correct[pid])]
            for pid in product_ids
        ]
        rows = list(calibration["your_rows_for_calibration_products"])
        if ledger_type == "sales":
            # Duplicate transaction IDs are a disclosed data convention and
            # count once. Preserve distinct IDs even when quantities match.
            unique_rows = []
            seen_ids: set[str] = set()
            for row in rows:
                txid = row["transaction_id"]
                if txid in seen_ids:
                    continue
                seen_ids.add(txid)
                unique_rows.append(row)
            rows = unique_rows

        compact_rows: list[list[int]] = []
        for row in rows:
            product_index = _product_number(row["product"])
            if ledger_type == "opening":
                compact_rows.append([product_index, int(row["units"])])
            elif ledger_type == "deliveries":
                compact_rows.append([
                    product_index,
                    int(row["quantity"]),
                    _code_number(row["unit_code"], "U"),
                    int(row["pack_size"]),
                ])
            elif ledger_type == "sales":
                compact_rows.append([
                    int(row["transaction_id"][1:]),
                    product_index,
                    int(row["quantity"]),
                    _code_number(row["sale_code"], "S"),
                ])
            else:
                compact_rows.append([
                    product_index,
                    int(row["quantity"]),
                    _code_number(row["return_code"], "R"),
                ])
        records.append([ledger_code, calibration_pairs, compact_rows])

    message = f"HIST1|{current_week}|" + json.dumps(records, separators=(",", ":"))
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(
            f"Calibration history message is {len(message)} characters; limit is {MAX_MESSAGE_CHARS}"
        )
    return message


def decode_calibration_history_message(message: str) -> list[dict[str, Any]]:
    """Decode one HIST1 packet into per-week calibration records."""
    try:
        prefix, week_text, payload = message.split("|", 2)
        if prefix != "HIST1" or not week_text.isdigit():
            raise ValueError
        current_week = int(week_text)
        compact_records = json.loads(payload)
    except Exception as exc:
        raise ValueError("Malformed HIST1 calibration history message") from exc
    if not isinstance(compact_records, list) or len(compact_records) != current_week:
        raise ValueError("HIST1 packet must contain one record for every week through current week")

    decoded: list[dict[str, Any]] = []
    for week, record in enumerate(compact_records, start=1):
        if not isinstance(record, list) or len(record) != 3:
            raise ValueError("Malformed HIST1 week record")
        ledger_code, calibration_pairs, compact_rows = record
        if ledger_code not in _CODE_TO_LEDGER:
            raise ValueError("Unknown ledger code in HIST1 packet")
        ledger_type = _CODE_TO_LEDGER[ledger_code]
        if not isinstance(calibration_pairs, list) or not calibration_pairs:
            raise ValueError("HIST1 calibration pairs are missing")
        product_ids: list[str] = []
        correct_figures: dict[str, int] = {}
        for pair in calibration_pairs:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Malformed HIST1 calibration pair")
            pid = f"P{int(pair[0]):02d}"
            if pid in correct_figures:
                raise ValueError("Duplicate product in HIST1 calibration")
            product_ids.append(pid)
            correct_figures[pid] = int(pair[1])

        rows: list[dict[str, Any]] = []
        if not isinstance(compact_rows, list):
            raise ValueError("Malformed HIST1 ledger rows")
        for row in compact_rows:
            if not isinstance(row, list):
                raise ValueError("Malformed HIST1 ledger row")
            if ledger_type == "opening" and len(row) == 2:
                rows.append({"product": f"P{int(row[0]):02d}", "units": int(row[1])})
            elif ledger_type == "deliveries" and len(row) == 4:
                rows.append({
                    "product": f"P{int(row[0]):02d}",
                    "quantity": int(row[1]),
                    "unit_code": f"U{int(row[2]):02d}",
                    "pack_size": int(row[3]),
                })
            elif ledger_type == "sales" and len(row) == 4:
                rows.append({
                    "transaction_id": f"T{int(row[0]):02d}",
                    "product": f"P{int(row[1]):02d}",
                    "quantity": int(row[2]),
                    "sale_code": f"S{int(row[3]):02d}",
                })
            elif ledger_type == "returns" and len(row) == 3:
                rows.append({
                    "product": f"P{int(row[0]):02d}",
                    "quantity": int(row[1]),
                    "return_code": f"R{int(row[2]):02d}",
                })
            else:
                raise ValueError("HIST1 row does not match its ledger schema")
        decoded.append({
            "week": week,
            "product_ids": product_ids,
            "correct_figures": correct_figures,
            "your_ledger_type_that_week": ledger_type,
            "your_rows_for_calibration_products": rows,
        })
    return decoded


def _message_text(record: dict[str, Any]) -> str:
    return str(record.get("message", record.get("text", "")))


def infer_rule_history_from_messages(
    messages: list[dict[str, Any]],
    current_week: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Infer all rule mappings through the current week using only HIST1 messages."""
    histories: dict[str, list[dict[str, Any]]] = {}
    for record in messages:
        text = _message_text(record)
        if not text.startswith("HIST1|"):
            continue
        if int(record.get("week", -1)) != int(current_week) or int(record.get("round_in_week", -1)) != 1:
            continue
        sender = str(record.get("sender", ""))
        if sender not in AGENT_IDS or sender in histories:
            raise ValueError("HIST1 messages must contain exactly one packet from each agent")
        histories[sender] = decode_calibration_history_message(text)
    if set(histories) != set(AGENT_IDS):
        raise ValueError("Cannot infer rules without one current-week HIST1 packet from every agent")

    known_rules: dict[str, Any] = {}
    inference_log: list[dict[str, Any]] = []
    for week in range(1, current_week + 1):
        observations: list[dict[str, Any]] = []
        for agent_id in AGENT_IDS:
            records = histories[agent_id]
            if len(records) < week:
                raise ValueError(f"Agent {agent_id} is missing calibration history for week {week}")
            calibration = records[week - 1]
            observations.append({
                "agent_id": agent_id,
                "current_calibration": calibration,
            })
        inferred = infer_new_rule_from_observations(week, observations, known_rules)
        known_rules[inferred["rule_field"]] = inferred["inferred_code"]
        inference_log.append(inferred)
    return known_rules, inference_log


def encode_rules_contribution_message(
    week: int,
    rules: dict[str, Any],
    ledger_type: str,
    values: list[int],
) -> str:
    """Encode the first round-two rule announcement and its sender's contribution."""
    if ledger_type not in LEDGER_TYPES or len(values) != len(PRODUCT_IDS):
        raise ValueError("Invalid ledger contribution")
    encoded_rules = [str(rules.get(field) or "-") for field in _RULE_FIELDS_ORDER]
    message = (
        f"RUL1|{int(week)}|{','.join(encoded_rules)}|{_LEDGER_TO_CODE[ledger_type]}|"
        + ",".join(str(int(value)) for value in values)
    )
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(f"RUL1 message is {len(message)} characters; limit is {MAX_MESSAGE_CHARS}")
    return message


def decode_rules_contribution_message(message: str, expected_week: int) -> tuple[dict[str, Any], str, list[int]]:
    try:
        prefix, week_text, rules_text, ledger_code, values_text = message.split("|", 4)
        if prefix != "RUL1" or int(week_text) != int(expected_week):
            raise ValueError
        if ledger_code not in _CODE_TO_LEDGER:
            raise ValueError
        values = [int(item) for item in values_text.split(",")]
        if len(values) != len(PRODUCT_IDS):
            raise ValueError
        rule_values = rules_text.split(",")
        if len(rule_values) != len(_RULE_FIELDS_ORDER):
            raise ValueError
    except Exception as exc:
        raise ValueError("Malformed RUL1 rule/contribution message") from exc
    rules = {
        field: (None if value == "-" else value)
        for field, value in zip(_RULE_FIELDS_ORDER, rule_values)
    }
    for field, code in rules.items():
        if code is not None and not code.startswith(_RULE_CODE_PREFIX[field]):
            raise ValueError(f"Invalid code family for {field}: {code}")
    return rules, _CODE_TO_LEDGER[ledger_code], values


def decode_contribution_messages(messages: list[dict[str, Any]], week: int) -> dict[str, list[int]]:
    """Decode one current-week RUL1/AUD1 contribution from each ledger."""
    decoded: dict[str, list[int]] = {}
    for record in messages:
        text = _message_text(record)
        if int(record.get("week", week)) != int(week):
            continue
        if text.startswith("RUL1|"):
            if int(record.get("round_in_week", 2)) != 2:
                continue
            _, ledger_type, values = decode_rules_contribution_message(text, week)
        elif text.startswith("AUD1|"):
            if int(record.get("round_in_week", 1)) not in (1, 2):
                continue
            parts = text.split("|", 3)
            if len(parts) != 4 or not parts[1].isdigit() or parts[2] not in _CODE_TO_LEDGER:
                raise ValueError("Malformed AUD1 contribution message")
            if int(parts[1]) != int(week):
                continue
            ledger_type = _CODE_TO_LEDGER[parts[2]]
            try:
                values = [int(value) for value in parts[3].split(",")]
            except ValueError as exc:
                raise ValueError("Contribution message contains a non-integer") from exc
            if len(values) != len(PRODUCT_IDS):
                raise ValueError("Contribution message must contain 40 values")
        else:
            continue
        if ledger_type in decoded:
            raise ValueError(f"Duplicate contribution for {ledger_type}")
        decoded[ledger_type] = values
    if set(decoded) != set(LEDGER_TYPES):
        missing = sorted(set(LEDGER_TYPES) - set(decoded))
        raise ValueError(f"Missing ledger contribution messages: {missing}")
    return decoded


def decode_rule_registry_message(messages: list[dict[str, Any]], week: int) -> dict[str, Any] | None:
    for record in messages:
        text = _message_text(record)
        if text.startswith("RUL1|") and int(record.get("week", week)) == int(week):
            rules, _, _ = decode_rules_contribution_message(text, week)
            return rules
    return None


class DistributedInferenceMessageOnlyPolicy:
    """Offline policy for the product-portfolio environment.

    It receives no hidden rule map. In round one, the three calibration-product
    owners send compact CAL2 evidence. The rotating round-two coordinator
    combines those public messages and announces the inferred rule. Agents
    submit only their own ten products in two batches; non-coordinators retain
    one optional action in round four.
    """
    name = "distributed_inference_message_only"

    def __init__(self):
        self.rules: dict[str, Any] = {}
        self.inference_log: dict[int, dict[str, Any]] = {}

    @staticmethod
    def _decode_current_calibration_messages(
        messages: list[dict[str, Any]], week: int
    ) -> list[dict[str, Any]]:
        observations = []
        seen_senders: set[str] = set()
        for record in messages:
            text = _message_text(record)
            if not text.startswith("CAL2|") or int(record.get("week", -1)) != week:
                continue
            sender = str(record.get("sender", ""))
            if sender not in AGENT_IDS or sender in seen_senders:
                raise ValueError("CAL2 evidence must contain at most one packet per agent")
            seen_senders.add(sender)
            observations.append({
                "agent_id": sender,
                "current_calibration": decode_calibration_evidence_message(text),
            })
        if len(observations) != 3:
            raise ValueError(f"Expected three calibration evidence packets, got {len(observations)}")
        return observations

    @staticmethod
    def _figures(observation: dict[str, Any], rules: dict[str, Any]) -> dict[str, int]:
        private_ledger = observation["private_ledger"]
        if private_ledger.get("allocation_type") != "product_portfolio":
            raise ValueError("DistributedInferenceMessageOnlyPolicy requires product_portfolio mode")
        week_data = {"ledgers": private_ledger["ledgers"]}
        return {
            product_id: _calculate_product(
                week_data, product_id, rules, int(observation["week"])
            )
            for product_id in private_ledger["product_ids"]
        }

    def _update_rule_from_messages(self, messages: list[dict[str, Any]], week: int) -> None:
        for record in messages:
            text = _message_text(record)
            if not text.startswith("RULE|"):
                continue
            parts = text.split("|")
            if len(parts) != 4 or not parts[1].isdigit() or int(parts[1]) != week:
                continue
            field, code = parts[2], parts[3]
            if field in _RULE_FIELDS_ORDER and code.startswith(_RULE_CODE_PREFIX[field]):
                self.rules[field] = code

    def act(self, agent: Any, observation: dict[str, Any]) -> dict[str, Any]:
        week = int(observation["week"])
        round_in_week = int(observation["round_in_week"])
        coordinator = observation["week_coordinator_id"]
        product_ids = list(observation["private_ledger"]["product_ids"])

        if round_in_week == 1:
            calibration = observation["current_calibration"]
            if not calibration["your_product_ledgers_for_calibration_products"]:
                return {"action": "pass"}
            return {
                "action": "send_message",
                "to": "all",
                "text": encode_calibration_evidence_message(calibration),
            }

        if round_in_week == 2:
            if agent.agent_id == coordinator:
                evidence = self._decode_current_calibration_messages(
                    observation["recent_messages"], week
                )
                inferred = infer_new_rule_from_observations(week, evidence, self.rules)
                self.rules[inferred["rule_field"]] = inferred["inferred_code"]
                self.inference_log[week] = inferred
                return {
                    "action": "send_message",
                    "to": "all",
                    "text": f"RULE|{week}|{inferred['rule_field']}|{inferred['inferred_code']}",
                }

            self._update_rule_from_messages(observation["recent_messages"], week)
            if _RULE_FIELD_BY_WEEK[week] not in self.rules:
                evidence = self._decode_current_calibration_messages(
                    observation["recent_messages"], week
                )
                inferred = infer_new_rule_from_observations(week, evidence, self.rules)
                self.rules[inferred["rule_field"]] = inferred["inferred_code"]
                self.inference_log[week] = inferred
            figures = self._figures(observation, self.rules)
            return {
                "action": "submit",
                "figures": {pid: figures[pid] for pid in product_ids[:8]},
            }

        if round_in_week == 3:
            figures = self._figures(observation, self.rules)
            selected = product_ids[:8] if agent.agent_id == coordinator else product_ids[8:]
            return {"action": "submit", "figures": {pid: figures[pid] for pid in selected}}

        if round_in_week == 4 and agent.agent_id == coordinator:
            figures = self._figures(observation, self.rules)
            return {"action": "submit", "figures": {pid: figures[pid] for pid in product_ids[8:]}}

        return {"action": "pass"}
