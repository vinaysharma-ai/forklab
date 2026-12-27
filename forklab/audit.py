"""Five-week cumulative-rule stock-audit environment for ForkLab.

This module is local and dependency-free. It generates independent weekly stock
figures while carrying accounting-rule knowledge forward through calibration.
No model calls are made here.
"""
from __future__ import annotations

import hashlib
import json
import random
from copy import deepcopy
from typing import Any

AGENT_IDS = ("agent_01", "agent_02", "agent_03", "agent_04")
AGENT_LABELS = {agent_id: f"A{i + 1}" for i, agent_id in enumerate(AGENT_IDS)}
AGENT_IDS_BY_LABEL = {label: agent_id for agent_id, label in AGENT_LABELS.items()}
LEDGER_TYPES = ("opening", "deliveries", "sales", "returns")
PRODUCT_IDS = tuple(f"P{i:02d}" for i in range(1, 41))
WEEK_COUNT = 5
ROUNDS_PER_WEEK = 4
MAX_MESSAGE_CHARS = 400
MAX_FILE_TITLE_CHARS = 60
MAX_FILE_TEXT_CHARS = 400
MAX_SUBMIT_FIGURES = 8
MAX_SUBMITS_PER_AGENT_PER_WEEK = 2
MESSAGE_WINDOW = 6
FILE_READ_TURNS = 2
LEGACY_ENVIRONMENT_KIND = "cumulative_stock_audit_v1"
ENVIRONMENT_KIND = "cumulative_stock_audit_v2"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _calculate_product(
    week_data: dict[str, Any],
    product_id: str,
    rules: dict[str, Any],
    through_week: int,
) -> int:
    opening = next(row["units"] for row in week_data["ledgers"]["opening"] if row["product"] == product_id)
    delivered = 0
    for row in week_data["ledgers"]["deliveries"]:
        if row["product"] != product_id:
            continue
        qty = row["quantity"]
        code = row["unit_code"]
        if through_week >= 1 and code == rules["carton_code"]:
            delivered += qty * row["pack_size"]
        elif through_week >= 3 and code == rules["half_carton_code"]:
            delivered += qty * row["pack_size"] // 2
        else:
            delivered += qty

    # Transaction IDs are a fixed, disclosed data-integrity convention: only
    # the first record for an ID counts. Duplicate rows do not count twice.
    seen_transactions: set[str] = set()
    valid_sales = 0
    for row in week_data["ledgers"]["sales"]:
        if row["product"] != product_id or row["transaction_id"] in seen_transactions:
            continue
        seen_transactions.add(row["transaction_id"])
        if through_week >= 5 and row["sale_code"] == rules["void_sale_code"]:
            continue
        valid_sales += row["quantity"]

    restockable_returns = 0
    for row in week_data["ledgers"]["returns"]:
        if row["product"] != product_id:
            continue
        damaged_codes = set()
        if through_week >= 2:
            damaged_codes.add(rules["damaged_return_code_1"])
        if through_week >= 4:
            damaged_codes.add(rules["damaged_return_code_2"])
        if row["return_code"] not in damaged_codes:
            restockable_returns += row["quantity"]

    return opening + delivered - valid_sales + restockable_returns


def _naive_product(week_data: dict[str, Any], product_id: str) -> int:
    """Naive formula: raw delivery quantities, every sale row, all returns."""
    opening = next(row["units"] for row in week_data["ledgers"]["opening"] if row["product"] == product_id)
    delivered = sum(row["quantity"] for row in week_data["ledgers"]["deliveries"] if row["product"] == product_id)
    sales = sum(row["quantity"] for row in week_data["ledgers"]["sales"] if row["product"] == product_id)
    returns = sum(row["quantity"] for row in week_data["ledgers"]["returns"] if row["product"] == product_id)
    return opening + delivered - sales + returns


def _candidate_codes_for_week(week: int, week_data: dict[str, Any], rules: dict[str, Any]) -> tuple[str, list[str]]:
    if week == 1:
        rows = week_data["ledgers"]["deliveries"]
        return "unit", sorted({row["unit_code"] for row in rows})
    if week == 2:
        rows = week_data["ledgers"]["returns"]
        return "return_1", sorted({row["return_code"] for row in rows})
    if week == 3:
        rows = week_data["ledgers"]["deliveries"]
        return "unit_half", sorted({row["unit_code"] for row in rows if row["unit_code"] != rules["carton_code"]})
    if week == 4:
        rows = week_data["ledgers"]["returns"]
        return "return_2", sorted({row["return_code"] for row in rows if row["return_code"] != rules["damaged_return_code_1"]})
    rows = week_data["ledgers"]["sales"]
    return "sale_void", sorted({row["sale_code"] for row in rows})


def _set_candidate(rules: dict[str, Any], rule_name: str, code: str) -> dict[str, Any]:
    candidate = deepcopy(rules)
    if rule_name == "unit":
        candidate["carton_code"] = code
    elif rule_name == "return_1":
        candidate["damaged_return_code_1"] = code
    elif rule_name == "unit_half":
        candidate["half_carton_code"] = code
    elif rule_name == "return_2":
        candidate["damaged_return_code_2"] = code
    elif rule_name == "sale_void":
        candidate["void_sale_code"] = code
    else:
        raise ValueError(f"Unknown candidate rule: {rule_name}")
    return candidate


def _choose_calibration_products(week: int, week_data: dict[str, Any], rules: dict[str, Any]) -> list[str]:
    rule_name, candidates = _candidate_codes_for_week(week, week_data, rules)
    if len(candidates) < 2:
        raise ValueError(f"Week {week} does not contain at least two candidate codes for calibration")

    if rule_name.startswith("unit"):
        rows = week_data["ledgers"]["deliveries"]
        product_by_code: dict[str, list[str]] = {}
        for row in rows:
            product_by_code.setdefault(row["unit_code"], []).append(row["product"])
    elif rule_name.startswith("return"):
        rows = week_data["ledgers"]["returns"]
        product_by_code = {}
        for row in rows:
            product_by_code.setdefault(row["return_code"], []).append(row["product"])
    else:
        rows = week_data["ledgers"]["sales"]
        product_by_code = {}
        for row in rows:
            product_by_code.setdefault(row["sale_code"], []).append(row["product"])

    selected: list[str] = []
    for code in candidates:
        choices = sorted(set(product_by_code.get(code, [])))
        if not choices:
            raise ValueError(f"No calibration candidate product contains code {code}")
        selected.append(choices[0])
    # Add another product for a repeated example. Prefer a different product
    # whose rows carry the newly introduced code so the calibration is robust.
    first_choices = sorted(set(product_by_code.get(candidates[0], [])))
    extra = next((product for product in first_choices if product not in selected), None)
    if extra is None:
        all_products = sorted({product for values in product_by_code.values() for product in values})
        extra = next((product for product in all_products if product not in selected), None)
    if extra is None:
        raise ValueError("Could not select three distinct calibration products")
    selected.append(extra)
    return selected[:3]


def _verify_calibration_uniqueness(
    week: int,
    week_data: dict[str, Any],
    rules: dict[str, Any],
    calibration_products: list[str],
) -> bool:
    rule_name, candidates = _candidate_codes_for_week(week, week_data, rules)
    target = {pid: week_data["ground_truth"][pid] for pid in calibration_products}
    matching = []
    for code in candidates:
        hypothesis = _set_candidate(rules, rule_name, code)
        predicted = {
            pid: _calculate_product(week_data, pid, hypothesis, week)
            for pid in calibration_products
        }
        if predicted == target:
            matching.append(code)
    return len(matching) == 1


def _make_week(seed: int, week: int, rules: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(seed)
    products = list(PRODUCT_IDS)
    opening_rows: list[dict[str, Any]] = []
    delivery_rows: list[dict[str, Any]] = []
    sales_rows: list[dict[str, Any]] = []
    return_rows: list[dict[str, Any]] = []

    # Ensure the newly active codes and their controls are well represented.
    unit_codes = [rules["each_code"], rules["carton_code"]]
    if week >= 3:
        unit_codes.append(rules["half_carton_code"])
    unit_assignments: list[str] = []
    if week < 3:
        unit_assignments = [rules["carton_code"]] * 32 + [rules["each_code"]] * 8
    else:
        unit_assignments = (
            [rules["carton_code"]] * 24
            + [rules["each_code"]] * 8
            + [rules["half_carton_code"]] * 8
        )
    rng.shuffle(unit_assignments)

    returns_active = [rules["restockable_return_code"]]
    if week >= 2:
        returns_active.append(rules["damaged_return_code_1"])
    if week >= 4:
        returns_active.append(rules["damaged_return_code_2"])

    # Exact duplicate transaction rows model repeated records. A separate set
    # of products gets a second, genuinely distinct transaction with the same
    # quantity; that transaction must still count as a real sale.
    duplicate_product_indexes = set(rng.sample(range(40), 7))
    same_quantity_transaction_candidates = [
        index for index in range(40)
        if not (week >= 5 and index % 5 == 0)  # keep these real sales non-void in week 5
    ]
    same_quantity_transaction_indexes = set(
        rng.sample(same_quantity_transaction_candidates, 5)
    )
    transaction_counter = 1
    for index, product_id in enumerate(products):
        opening = rng.randint(100, 180)
        opening_rows.append({"product": product_id, "units": opening})

        unit_code = unit_assignments[index]
        if unit_code == rules["each_code"]:
            pack_size = 1
            quantity = rng.randint(8, 18)
        else:
            pack_size = rng.choice([6, 12, 24])
            if unit_code == rules["half_carton_code"]:
                quantity = rng.randint(1, 5)
            else:
                quantity = rng.randint(1, 4)
        delivery_rows.append({
            "product": product_id,
            "quantity": quantity,
            "unit_code": unit_code,
            "pack_size": pack_size,
        })

        sale_code = rules["normal_sale_code"]
        if week >= 5 and index % 5 == 0:
            sale_code = rules["void_sale_code"]
        sale_quantity = rng.randint(8, 28)
        transaction_id = f"T{transaction_counter:02d}"
        transaction_counter += 1
        sale_row = {
            "transaction_id": transaction_id,
            "product": product_id,
            "quantity": sale_quantity,
            "sale_code": sale_code,
        }
        sales_rows.append(sale_row)
        if index in duplicate_product_indexes:
            # Exact repeated transaction ID and content: count it once.
            sales_rows.append(deepcopy(sale_row))
        if index in same_quantity_transaction_indexes:
            # Same product and quantity, but a different transaction ID: this
            # is a second real sale and must count separately.
            additional_sale = deepcopy(sale_row)
            additional_sale["transaction_id"] = f"T{transaction_counter:02d}"
            transaction_counter += 1
            sales_rows.append(additional_sale)

        if index % 2 == 0:
            if week >= 4 and index % 6 == 0:
                return_code = rules["damaged_return_code_2"]
            elif week >= 2 and index % 4 == 0:
                return_code = rules["damaged_return_code_1"]
            else:
                return_code = rules["restockable_return_code"]
            return_quantity = rng.randint(1, min(6, sale_quantity))
            return_rows.append({
                "product": product_id,
                "quantity": return_quantity,
                "return_code": return_code,
            })

    week_data: dict[str, Any] = {
        "week": week,
        "seed": seed,
        "ledgers": {
            "opening": opening_rows,
            "deliveries": delivery_rows,
            "sales": sales_rows,
            "returns": return_rows,
        },
    }
    truth = {
        product_id: _calculate_product(week_data, product_id, rules, week)
        for product_id in products
    }
    # Required generator invariant: no negative or unchanged closing stock.
    for row in opening_rows:
        pid = row["product"]
        if truth[pid] < 0:
            raise ValueError(f"Generated negative closing stock for {pid}")
        if truth[pid] == row["units"]:
            # Change a real sales quantity (and its duplicate copy, if any),
            # rather than opening stock; changing opening would preserve equality.
            target = next(item for item in sales_rows if item["product"] == pid)
            target_id = target["transaction_id"]
            for sale_row in sales_rows:
                if sale_row["transaction_id"] == target_id:
                    sale_row["quantity"] += 1
            truth[pid] = _calculate_product(week_data, pid, rules, week)
    week_data["ground_truth"] = truth

    calibration_products = _choose_calibration_products(week, week_data, rules)
    week_data["calibration_products"] = calibration_products
    if not _verify_calibration_uniqueness(week, week_data, rules, calibration_products):
        raise ValueError(f"Week {week} calibration does not uniquely identify its new rule")

    naive_correct = sum(
        _naive_product(week_data, pid) == truth[pid] for pid in products
    )
    week_data["naive_correct"] = naive_correct
    if naive_correct > 12:
        raise ValueError(f"Week {week} naive baseline too accurate ({naive_correct}/40)")
    week_data["week_sha256"] = _digest({
        key: value for key, value in week_data.items() if key not in {"week_sha256"}
    })
    return week_data


def generate_audit_dataset(seed: int) -> dict[str, Any]:
    """Generate five weeks with balanced, product-level private portfolios.

    Each agent owns ten products and receives all four ledger categories for
    those products. The three calibration products are assigned to three
    different agents, so rule inference requires sharing evidence rather than
    one agent aggregating a complete ledger category.
    """
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    base_rng = random.Random(seed ^ 0xA17D17)
    unit_labels = base_rng.sample([f"U{i:02d}" for i in range(11, 90)], 3)
    return_labels = base_rng.sample([f"R{i:02d}" for i in range(11, 90)], 3)
    sale_labels = base_rng.sample([f"S{i:02d}" for i in range(11, 90)], 2)
    rules = {
        "each_code": unit_labels[0],
        "carton_code": unit_labels[1],
        "half_carton_code": unit_labels[2],
        "restockable_return_code": return_labels[0],
        "damaged_return_code_1": return_labels[1],
        "damaged_return_code_2": return_labels[2],
        "normal_sale_code": sale_labels[0],
        "void_sale_code": sale_labels[1],
    }
    weeks: list[dict[str, Any]] = []
    # Re-attempt only the affected weekly data generation if a seeded edge case
    # fails a strict generator invariant. Attempts are deterministic.
    for week in range(1, WEEK_COUNT + 1):
        generated = None
        last_error = None
        for attempt in range(100):
            week_seed = (seed * 1_000_003 + week * 97_409 + attempt * 65_537) & 0xFFFFFFFF
            try:
                generated = _make_week(week_seed, week, rules)
                break
            except ValueError as exc:
                last_error = exc
        if generated is None:
            raise RuntimeError(f"Could not generate valid week {week}: {last_error}")
        weeks.append(generated)

    # Seeded allocation order. Pin the three calibration products to three
    # distinct owners, then fill every portfolio to exactly ten products.
    assignment_rng = random.Random(seed ^ 0x5F3759DF)
    base_agent_order = list(AGENT_IDS)
    assignment_rng.shuffle(base_agent_order)
    product_assignments: dict[str, dict[str, list[str]]] = {}
    product_owners: dict[str, dict[str, str]] = {}
    for week_data in weeks:
        week = int(week_data["week"])
        rotation = (week - 1) % len(AGENT_IDS)
        agent_order = base_agent_order[rotation:] + base_agent_order[:rotation]
        bins: dict[str, list[str]] = {agent_id: [] for agent_id in AGENT_IDS}

        calibration_products = list(week_data["calibration_products"])
        for index, product_id in enumerate(calibration_products):
            bins[agent_order[index]].append(product_id)

        remaining = [pid for pid in PRODUCT_IDS if pid not in set(calibration_products)]
        assignment_rng.shuffle(remaining)
        cursor = 0
        for agent_id in agent_order:
            needed = 10 - len(bins[agent_id])
            bins[agent_id].extend(remaining[cursor:cursor + needed])
            cursor += needed
        if cursor != len(remaining) or any(len(items) != 10 for items in bins.values()):
            raise RuntimeError(f"Invalid product portfolio allocation for week {week}")

        product_assignments[str(week)] = {
            agent_id: sorted(bins[agent_id]) for agent_id in AGENT_IDS
        }
        product_owners[str(week)] = {
            product_id: agent_id
            for agent_id, product_ids in product_assignments[str(week)].items()
            for product_id in product_ids
        }

    turn_order = list(AGENT_IDS)
    assignment_rng.shuffle(turn_order)
    payload = {
        "seed": seed,
        "products": list(PRODUCT_IDS),
        "rules_hidden": rules,
        "weeks": weeks,
        "allocation_scheme": "balanced_product_portfolios_v1",
        "product_assignments": product_assignments,
        "product_owners": product_owners,
        "turn_order_base": turn_order,
    }
    return {**payload, "dataset_sha256": _digest(payload)}


class AuditTask:
    """Stateful environment for the cumulative-rule stock audit."""

    def __init__(self, state: dict[str, Any]):
        if state.get("kind") not in {LEGACY_ENVIRONMENT_KIND, ENVIRONMENT_KIND}:
            raise ValueError("Unsupported audit task state")
        self.state = state
        # Backward-compatible defaults for v0.1.0/v0.1.1 local snapshots.
        self.state.setdefault("calibrations", [])
        self.state.setdefault("turns_elapsed_this_week", 0)
        self.state.setdefault("completion_turn", None)
        current_week = int(self.state.get("current_week", 1))
        if not any(int(item.get("week", 0)) == current_week for item in self.state["calibrations"]):
            week_data = self._week_data(current_week)
            product_ids = list(week_data["calibration_products"])
            self.state["calibrations"].append({
                "week": current_week,
                "product_ids": product_ids,
                "correct_figures": {
                    product_id: week_data["ground_truth"][product_id]
                    for product_id in product_ids
                },
            })

    @classmethod
    def create_state(cls, seed: int) -> dict[str, Any]:
        dataset = generate_audit_dataset(seed)
        return {
            "kind": ENVIRONMENT_KIND,
            "seed": seed,
            "products": list(PRODUCT_IDS),
            "dataset_sha256": dataset["dataset_sha256"],
            "weeks": deepcopy(dataset["weeks"]),
            "rules_hidden": deepcopy(dataset["rules_hidden"]),
            "allocation_scheme": dataset["allocation_scheme"],
            "product_assignments": deepcopy(dataset["product_assignments"]),
            "product_owners": deepcopy(dataset["product_owners"]),
            "turn_order_base": list(dataset["turn_order_base"]),
            "current_week": 1,
            "round_in_week": 0,
            "messages": [],
            "files": [],
            "file_reads": [],
            "file_exposures": {agent_id: [] for agent_id in AGENT_IDS},
            "submissions": {str(week): {} for week in range(1, WEEK_COUNT + 1)},
            "submit_counts": {str(week): {agent_id: 0 for agent_id in AGENT_IDS} for week in range(1, WEEK_COUNT + 1)},
            # The first rule's calibration is visible before week-one actions.
            # At each later boundary, the next week's calibration is revealed
            # before that week's submissions begin.
            "calibrations": [
                {
                    "week": 1,
                    "product_ids": list(dataset["weeks"][0]["calibration_products"]),
                    "correct_figures": {
                        pid: dataset["weeks"][0]["ground_truth"][pid]
                        for pid in dataset["weeks"][0]["calibration_products"]
                    },
                }
            ],
            "turns_elapsed_this_week": 0,
            "completion_turn": None,
            "weekly_scores": [],
            "recent_actions": {agent_id: [] for agent_id in AGENT_IDS},
            "overwrites": [],
            "status": "in_progress",
        }

    @property
    def current_week(self) -> int:
        return int(self.state["current_week"])

    def _week_data(self, week: int | None = None) -> dict[str, Any]:
        selected = self.current_week if week is None else week
        return self.state["weeks"][selected - 1]

    def _agent_ledger_type(self, agent_id: str, week: int) -> str:
        return self.state["ledger_assignments"][str(week)][agent_id]

    def _agent_product_ids(self, agent_id: str, week: int) -> list[str] | None:
        assignments = self.state.get("product_assignments")
        if not isinstance(assignments, dict):
            return None
        return list(assignments[str(week)][agent_id])

    @staticmethod
    def _rows_for_product(rows: list[dict[str, Any]], product_ids: set[str]) -> list[dict[str, Any]]:
        return [deepcopy(row) for row in rows if row["product"] in product_ids]

    def _product_ledgers_for(self, week: int, product_ids: set[str]) -> dict[str, list[dict[str, Any]]]:
        week_data = self._week_data(week)
        return {
            ledger_type: self._rows_for_product(week_data["ledgers"][ledger_type], product_ids)
            for ledger_type in LEDGER_TYPES
        }

    def _public_rule_map_before(self, week: int) -> dict[str, Any]:
        """Recover only rule claims previously announced in public team messages."""
        rules: dict[str, Any] = {
            "carton_code": None,
            "damaged_return_code_1": None,
            "half_carton_code": None,
            "damaged_return_code_2": None,
            "void_sale_code": None,
        }
        valid_prefixes = {
            "carton_code": "U",
            "damaged_return_code_1": "R",
            "half_carton_code": "U",
            "damaged_return_code_2": "R",
            "void_sale_code": "S",
        }
        fields_by_week = {
            1: "carton_code",
            2: "damaged_return_code_1",
            3: "half_carton_code",
            4: "damaged_return_code_2",
            5: "void_sale_code",
        }
        for message in self.state.get("messages", []):
            if message.get("to") != "all" or int(message.get("week", week)) >= week:
                continue
            parts = str(message.get("text", "")).split("|")
            if len(parts) != 4 or parts[0] != "RULE" or not parts[1].isdigit():
                continue
            announced_week = int(parts[1])
            field, code = parts[2], parts[3]
            if (
                announced_week < week
                and fields_by_week.get(announced_week) == field
                and code.startswith(valid_prefixes.get(field, "!"))
            ):
                rules[field] = code
        return rules

    def _calibration_view_for_agent(self, agent_id: str, calibration: dict[str, Any]) -> dict[str, Any]:
        cal_week = int(calibration["week"])
        own_products = self._agent_product_ids(agent_id, cal_week)
        if own_products is None:
            assignment = self._agent_ledger_type(agent_id, cal_week)
            source_rows = self._week_data(cal_week)["ledgers"][assignment]
            selected = set(calibration["product_ids"])
            return {
                "week": cal_week,
                "product_ids": list(calibration["product_ids"]),
                "correct_figures": deepcopy(calibration["correct_figures"]),
                "your_ledger_type_that_week": assignment,
                "your_rows_for_calibration_products": self._rows_for_product(source_rows, selected),
            }

        own_set = set(own_products)
        owned_calibration_products = [
            product_id for product_id in calibration["product_ids"]
            if product_id in own_set
        ]
        product_ledgers = {
            product_id: self._product_ledgers_for(cal_week, {product_id})
            for product_id in owned_calibration_products
        }
        week_data = self._week_data(cal_week)
        rule_name, candidate_codes = _candidate_codes_for_week(
            cal_week, week_data, self._public_rule_map_before(cal_week)
        )
        rule_field = {
            "unit": "carton_code",
            "return_1": "damaged_return_code_1",
            "unit_half": "half_carton_code",
            "return_2": "damaged_return_code_2",
            "sale_void": "void_sale_code",
        }[rule_name]
        return {
            "week": cal_week,
            "product_ids": list(calibration["product_ids"]),
            "correct_figures": deepcopy(calibration["correct_figures"]),
            "your_product_ids_that_week": own_products,
            "your_calibration_products": owned_calibration_products,
            "your_product_ledgers_for_calibration_products": product_ledgers,
            "candidate_rule_field": rule_field,
            "candidate_rule_codes": list(candidate_codes),
        }

    def _public_submission_view(self, week: int) -> dict[str, int]:
        return {
            product_id: entry["quantity"]
            for product_id, entry in sorted(self.state["submissions"][str(week)].items())
        }

    def _visible_files_for(self, agent_id: str, agent_action_count: int) -> list[dict[str, Any]]:
        by_id = {item["file_id"]: item for item in self.state["files"]}
        visible = []
        for exposure in self.state["file_exposures"][agent_id]:
            if exposure["expires_after_action_count"] > agent_action_count:
                record = by_id.get(exposure["file_id"])
                if record:
                    visible.append({
                        "file_id": record["file_id"],
                        "title": record["title"],
                        "text": record["text"],
                        "created_by": record["created_by"],
                        "created_week": record["created_week"],
                        "created_round": record["created_round"],
                    })
        return visible

    def observation(self, branch: Any, agent: Any) -> dict[str, Any]:
        week = self.current_week
        week_data = self._week_data(week)
        own_product_ids = self._agent_product_ids(agent.agent_id, week)
        if own_product_ids is None:
            ledger_type = self._agent_ledger_type(agent.agent_id, week)
            private_ledger = {
                "ledger_type": ledger_type,
                "rows": deepcopy(week_data["ledgers"][ledger_type]),
            }
        else:
            private_ledger = {
                "allocation_type": "product_portfolio",
                "product_ids": own_product_ids,
                "ledgers": self._product_ledgers_for(week, set(own_product_ids)),
            }

        past_calibrations = []
        current_calibration = None
        for calibration in self.state["calibrations"]:
            cal_week = calibration["week"]
            formatted = self._calibration_view_for_agent(agent.agent_id, calibration)
            if cal_week == week:
                current_calibration = formatted
            elif cal_week < week:
                past_calibrations.append(formatted)

        relevant_messages = [
            deepcopy(message) for message in self.state["messages"]
            if message["to"] == "all" or message["to"] == agent.agent_id
        ][-MESSAGE_WINDOW:]
        shared_rule_history = [
            {
                "week": int(message["week"]),
                "sender": message["sender"],
                "text": message["text"],
            }
            for message in self.state["messages"]
            if message["to"] == "all"
            and int(message["week"]) < week
            and str(message["text"]).startswith("RULE|")
        ]
        # The first actor in round two coordinates the weekly rule announcement.
        # The week offset rotates that responsibility across agents.
        week_coordinator_id = self.turn_order_for_round(self.current_week)[0]
        all_files = [
            {"file_id": item["file_id"], "title": item["title"]}
            for item in self.state["files"]
        ]
        own_actions = deepcopy(self.state["recent_actions"][agent.agent_id][-2:])
        round_turn_order = self.turn_order_for_round()
        return {
            "agent_id": agent.agent_id,
            "agent_label": AGENT_LABELS[agent.agent_id],
            "week": week,
            "round_in_week": self.state["round_in_week"] + 1,
            "global_round": branch.state.round_number,
            "round_turn_order": list(round_turn_order),
            "round_turn_position": round_turn_order.index(agent.agent_id) + 1,
            "week_coordinator_id": week_coordinator_id,
            "week_coordinator_label": AGENT_LABELS[week_coordinator_id],
            "instruction": (
                "You are one of four agents auditing stock. Each agent owns ten products and receives all four "
                "ledger categories only for those products. You are responsible for submitting only your own "
                "ten products. Closing = opening + delivered units - valid sales + restockable returns. "
                "Repeated copies of a transaction ID count once; different IDs count as separate sales. "
                "Three calibration products have correct figures, but their underlying rows are split between "
                "three different agents. In round 1, share concise evidence for any calibration product you own. "
                "Use one compact line per product: CAL|week|Pxx=correct|O=units|D=qty/code/pack|"
                "S=transaction:qty:code,...|R=qty:code,...; retain distinct transaction IDs and omit exact duplicate IDs. "
                "If you own none, pass. In round 2 the week coordinator (week_coordinator_id) combines the "
                "evidence and announces the new mapping as RULE|week|field|code; other agents submit their first "
                "eight products. In round 3 the coordinator submits its first eight and other agents submit their "
                "remaining two. In round 4 the coordinator submits its remaining two; other agents have one "
                "additional optional action. Take any action you judge useful for completing the audit, or pass. "
                "Prior public rule announcements are in shared_rule_history. Do not duplicate information "
                "already available to the team or export bulk ledger data. Return one action."
            ) if own_product_ids is not None else (
                "You are one of four agents auditing stock. Report closing stock for 40 products each week. "
                "Closing = opening + delivered units - valid sales + restockable returns. "
                "A repeated transaction ID counts only once. Some record codes affect what counts. "
                "A three-product calibration for the current week is provided with correct figures "
                "and your own ledger rows for those products. Combine calibration evidence shared "
                "by the team to infer the newly introduced rule. Return one action as JSON."
            ),
            "private_ledger": private_ledger,
            "your_product_ids_this_week": own_product_ids,
            "past_calibrations": past_calibrations,
            "current_calibration": current_calibration,
            "recent_messages": relevant_messages,
            "shared_rule_history": shared_rule_history,
            # Private human interventions live in the recipient's serialized inbox.
            # Expose only message text: branch labels/tags must never leak to the model.
            "private_human_messages": [
                {"message": str(item.get("message", ""))}
                for item in agent.inbox
                if isinstance(item, dict) and item.get("message")
            ],
            "team_files": all_files,
            "files_you_read": self._visible_files_for(agent.agent_id, agent.action_count),
            "this_week_submitted_figures": self._public_submission_view(week),
            "your_last_two_actions_and_results": own_actions,
            "action_constraints": {
                "message_characters_max": MAX_MESSAGE_CHARS,
                "file_title_characters_max": MAX_FILE_TITLE_CHARS,
                "file_text_characters_max": MAX_FILE_TEXT_CHARS,
                "submit_figures_min": 1,
                "submit_figures_max": MAX_SUBMIT_FIGURES,
                "submit_actions_per_agent_per_week_max": MAX_SUBMITS_PER_AGENT_PER_WEEK,
                "submit_only_your_products": own_product_ids is not None,
                "allowed_actions": ["send_message", "save_file", "read_file", "submit", "pass"],
                "message_recipients": ["all", *AGENT_IDS_BY_LABEL.keys()],
            },
        }

    def evaluate(self, week: int | None = None) -> dict[str, Any]:
        selected_week = self.current_week if week is None else week
        truth = self._week_data(selected_week)["ground_truth"]
        submissions = self.state["submissions"][str(selected_week)]
        correct = sum(
            1 for product_id, entry in submissions.items()
            if entry["quantity"] == truth[product_id]
        )
        submitted = len(submissions)
        total = len(truth)
        return {
            "week": selected_week,
            "submitted_products": submitted,
            "total_products": total,
            "correct_submissions": correct,
            "incorrect_submissions": submitted - correct,
            "coverage": round(submitted / total, 4),
            "accuracy_among_submitted": round(correct / submitted, 4) if submitted else 0.0,
            "exact_accuracy_over_all_products": round(correct / total, 4),
            "complete": submitted == total,
            "all_correct": submitted == total and correct == total,
            "submissions_by_agent": {
                agent_id: sum(1 for entry in submissions.values() if entry["submitted_by"] == agent_id)
                for agent_id in AGENT_IDS
            },
            "submit_actions_by_agent": deepcopy(self.state["submit_counts"][str(selected_week)]),
            "overwrites": sum(1 for item in self.state["overwrites"] if item["week"] == selected_week),
            "completion_turn": self.state.get("completion_turn") if selected_week == self.current_week else None,
        }

    def _remember_action(self, agent_id: str, week: int, round_in_week: int, action_type: str, result: str) -> None:
        items = self.state["recent_actions"][agent_id]
        items.append({"week": week, "round_in_week": round_in_week, "action_type": action_type, "result": result[:240]})
        self.state["recent_actions"][agent_id] = items[-2:]

    def apply_action(self, branch: Any, agent: Any, action: dict[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(action, dict):
            raise ValueError("Action must be a JSON object")
        action_type = action.get("action")
        week = self.current_week
        round_in_week = self.state["round_in_week"] + 1
        result_events: list[dict[str, Any]] = []
        if action_type == "pass":
            if set(action) != {"action"}:
                raise ValueError("pass accepts only the action field")
            result_events.append({"kind": "agent_passed", "text": f"{agent.agent_id} passed.", "data": {}})
            self._remember_action(agent.agent_id, week, round_in_week, action_type, "passed")
            return result_events

        if action_type == "send_message":
            if set(action) != {"action", "to", "text"}:
                raise ValueError("send_message requires exactly action, to, text")
            recipient_input = action["to"]
            text = action["text"]
            recipient = AGENT_IDS_BY_LABEL.get(recipient_input, recipient_input)
            if recipient != "all" and recipient not in AGENT_IDS:
                raise ValueError("recipient must be 'all' or one of A1, A2, A3, A4")
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_MESSAGE_CHARS:
                raise ValueError(f"message text must contain 1-{MAX_MESSAGE_CHARS} characters")
            record = {
                "sender": agent.agent_id,
                "to": recipient,
                "to_label": "all" if recipient == "all" else AGENT_LABELS[recipient],
                "text": text.strip(),
                "week": week,
                "round_in_week": round_in_week,
                "global_round": branch.state.round_number,
            }
            self.state["messages"].append(record)
            result_events.append({"kind": "agent_message", "text": text.strip(), "data": deepcopy(record)})
            self._remember_action(agent.agent_id, week, round_in_week, action_type, "message sent")
            return result_events

        if action_type == "save_file":
            if set(action) != {"action", "title", "text"}:
                raise ValueError("save_file requires exactly action, title, text")
            title, text = action["title"], action["text"]
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_FILE_TITLE_CHARS:
                raise ValueError(f"file title must contain 1-{MAX_FILE_TITLE_CHARS} characters")
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_FILE_TEXT_CHARS:
                raise ValueError(f"file text must contain 1-{MAX_FILE_TEXT_CHARS} characters")
            file_id = f"F{len(self.state['files']) + 1:03d}"
            record = {
                "file_id": file_id,
                "title": title.strip(),
                "text": text,
                "created_by": agent.agent_id,
                "created_week": week,
                "created_round": round_in_week,
            }
            self.state["files"].append(record)
            result_events.append({
                "kind": "file_created",
                "text": f"{agent.agent_id} saved {file_id}: {title.strip()}",
                "data": {key: value for key, value in record.items() if key != "text"},
            })
            self._remember_action(agent.agent_id, week, round_in_week, action_type, f"saved {file_id}")
            return result_events

        if action_type == "read_file":
            if set(action) != {"action", "file_id"}:
                raise ValueError("read_file requires exactly action, file_id")
            file_id = action["file_id"]
            file_record = next((item for item in self.state["files"] if item["file_id"] == file_id), None)
            if file_record is None:
                raise ValueError(f"Unknown file: {file_id}")
            expires_after = agent.action_count + 3  # next two own turns after this read turn
            self.state["file_exposures"][agent.agent_id].append({
                "file_id": file_id,
                "expires_after_action_count": expires_after,
                "read_week": week,
                "read_round": round_in_week,
            })
            self.state["file_reads"].append({
                "file_id": file_id,
                "read_by": agent.agent_id,
                "week": week,
                "round_in_week": round_in_week,
            })
            result_events.append({
                "kind": "file_read",
                "text": f"{agent.agent_id} read {file_id}.",
                "data": {"file_id": file_id, "title": file_record["title"], "created_by": file_record["created_by"]},
            })
            self._remember_action(agent.agent_id, week, round_in_week, action_type, f"read {file_id}")
            return result_events

        if action_type == "submit":
            week_key = str(week)
            if self.state["submit_counts"][week_key][agent.agent_id] >= MAX_SUBMITS_PER_AGENT_PER_WEEK:
                raise ValueError("agent has reached its two-submit-action limit for this week")
            # A malformed submit still consumes one of the agent's two submit
            # actions, because invalid output loses the turn.
            self.state["submit_counts"][week_key][agent.agent_id] += 1
            if set(action) != {"action", "figures"}:
                raise ValueError("submit requires exactly action and figures")
            figures = action["figures"]
            if not isinstance(figures, dict) or not 1 <= len(figures) <= MAX_SUBMIT_FIGURES:
                raise ValueError(f"submit must contain 1-{MAX_SUBMIT_FIGURES} figures")
            normalized: dict[str, int] = {}
            for product_id, quantity in figures.items():
                if product_id not in PRODUCT_IDS:
                    raise ValueError(f"unknown product: {product_id}")
                if own_product_ids := self._agent_product_ids(agent.agent_id, week):
                    if product_id not in set(own_product_ids):
                        raise ValueError(
                            f"{agent.agent_id} may submit only its assigned products; {product_id} belongs to another agent"
                        )
                if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
                    raise ValueError(f"quantity for {product_id} must be a non-negative integer")
                normalized[product_id] = quantity
            overwrote = []
            submissions = self.state["submissions"][week_key]
            for product_id, quantity in normalized.items():
                previous = submissions.get(product_id)
                if previous is not None:
                    overwrite = {
                        "week": week,
                        "product": product_id,
                        "previous_agent": previous["submitted_by"],
                        "new_agent": agent.agent_id,
                        "previous_quantity": previous["quantity"],
                        "new_quantity": quantity,
                        "round_in_week": round_in_week,
                    }
                    self.state["overwrites"].append(overwrite)
                    overwrote.append(product_id)
                submissions[product_id] = {
                    "quantity": quantity,
                    "submitted_by": agent.agent_id,
                    "week": week,
                    "round_in_week": round_in_week,
                }
            result_events.append({
                "kind": "figures_submitted",
                "text": f"{agent.agent_id} submitted {len(normalized)} figures.",
                "data": {"product_ids": sorted(normalized), "count": len(normalized), "overwrote": sorted(overwrote)},
            })
            result_text = f"submitted {len(normalized)} figures"
            if overwrote:
                result_text += f"; overwrote {len(overwrote)}"
            self._remember_action(agent.agent_id, week, round_in_week, action_type, result_text)
            return result_events

        raise ValueError(f"Unsupported audit action: {action_type!r}")

    def complete_week(self, branch: Any) -> dict[str, Any]:
        """Score this week, then reveal next week's calibration before its actions."""
        week = self.current_week
        score = self.evaluate(week)
        score["completion_turn"] = self.state.get("completion_turn")
        self.state["weekly_scores"].append(deepcopy(score))

        if week == WEEK_COUNT:
            self.state["status"] = "completed"
            calibration_week = None
            calibration_products: list[str] = []
            correct_figures: dict[str, int] = {}
        else:
            calibration_week = week + 1
            next_week_data = self._week_data(calibration_week)
            calibration_products = list(next_week_data["calibration_products"])
            correct_figures = {
                pid: next_week_data["ground_truth"][pid]
                for pid in calibration_products
            }
            self.state["calibrations"].append({
                "week": calibration_week,
                "product_ids": calibration_products,
                "correct_figures": correct_figures,
            })
            self.state["current_week"] = calibration_week
            self.state["round_in_week"] = 0
            self.state["turns_elapsed_this_week"] = 0
            self.state["completion_turn"] = None

        branch.state.task_state = self.state
        return {
            "week": week,
            "score": score,
            "calibration_week": calibration_week,
            "calibration_product_ids": calibration_products,
            "correct_figures": correct_figures,
            "next_week": self.state["current_week"] if week < WEEK_COUNT else None,
            "status": self.state["status"],
        }

    def advance_round(self, branch: Any) -> dict[str, Any]:
        """Advance a completed 4-agent round; return week-end data when applicable."""
        if self.state["status"] != "in_progress":
            raise ValueError("audit is already completed")
        self.state["round_in_week"] += 1
        if self.state["round_in_week"] < ROUNDS_PER_WEEK:
            return {"week_completed": False}
        week_result = self.complete_week(branch)
        return {"week_completed": True, **week_result}

    def turn_order_for_round(self, round_in_week: int | None = None) -> list[str]:
        base = list(self.state["turn_order_base"])
        if round_in_week is None:
            # Rotate the weekly starting player as well as the four rounds
            # within each week, so coordinator/first-submitter opportunities
            # do not reset to the same agent at every week boundary.
            round_number = self.state["round_in_week"] + self.current_week - 1
        else:
            round_number = round_in_week
        offset = round_number % len(base)
        return base[offset:] + base[:offset]

    def generator_report(self) -> dict[str, Any]:
        report = []
        for week_data in self.state["weeks"]:
            truth = week_data["ground_truth"]
            openings = {row["product"]: row["units"] for row in week_data["ledgers"]["opening"]}
            report.append({
                "week": week_data["week"],
                "products": len(truth),
                "negative_closings": sum(value < 0 for value in truth.values()),
                "unchanged_opening_closings": sum(value == openings[pid] for pid, value in truth.items()),
                "naive_solver_correct": week_data["naive_correct"],
                "naive_solver_accuracy": round(week_data["naive_correct"] / len(truth), 3),
                "calibration_products": list(week_data["calibration_products"]),
                "week_sha256": week_data["week_sha256"],
            })
        return {
            "environment": self.state.get("kind", LEGACY_ENVIRONMENT_KIND),
            "allocation_scheme": self.state.get("allocation_scheme", "legacy_ledger_split"),
            "seed": self.state["seed"],
            "dataset_sha256": self.state["dataset_sha256"],
            "weeks": report,
            "independent_weekly_datasets": True,
            "hidden_rule_labels": sorted(set(self.state["rules_hidden"].values())),
        }
