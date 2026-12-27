"""Adversarial no-communication baseline for ForkLab Audit v0.6.

This diagnostic asks whether the product-portfolio task can be solved without
teamwork. Each of four independent solvers receives only its own ten products'
ledger rows. No calibration answers, messages, files, shared rule history,
other agents' data, or hidden rule map are passed to the solver.

The Week-1 solver intentionally exploits only visible ledger fields: the
quantity is multiplied by pack_size when pack_size > 1. In v0.6, the generator
sets pack_size=1 for the each-unit code and 6/12/24 for the carton code, which
makes the hidden unit-code mapping unnecessary to infer.
"""
from __future__ import annotations

from typing import Any

from .audit import AGENT_IDS, AuditTask
from .engine import LocalMockEngine


def solve_week_one_from_private_portfolio(private_ledger: dict[str, Any]) -> dict[str, int]:
    """Compute Week-1 closings from one agent's private portfolio only.

    This intentionally has no access to an AuditTask, hidden rules, calibration
    values, messages, files, or another agent's records. It uses only the
    portfolio's four ledger categories and product IDs.
    """
    if private_ledger.get("allocation_type") != "product_portfolio":
        raise ValueError("Expected a product_portfolio private ledger")

    product_ids = list(private_ledger.get("product_ids", []))
    ledgers = private_ledger.get("ledgers")
    if not product_ids or not isinstance(ledgers, dict):
        raise ValueError("Private portfolio is missing product IDs or ledgers")

    opening = {pid: 0 for pid in product_ids}
    delivered = {pid: 0 for pid in product_ids}
    sales = {pid: 0 for pid in product_ids}
    returns = {pid: 0 for pid in product_ids}

    for row in ledgers.get("opening", []):
        opening[row["product"]] += int(row["units"])

    # Pack size is visible alongside each delivery row. In the v0.6 generator,
    # each-unit rows always carry pack_size=1; carton rows carry 6, 12 or 24.
    for row in ledgers.get("deliveries", []):
        quantity = int(row["quantity"])
        pack_size = int(row["pack_size"])
        delivered[row["product"]] += quantity * pack_size if pack_size > 1 else quantity

    # Duplicate transaction IDs are explicitly described as copies that count
    # once. A separate transaction ID remains a separate sale.
    seen_transaction_ids: set[str] = set()
    for row in ledgers.get("sales", []):
        transaction_id = str(row["transaction_id"])
        if transaction_id in seen_transaction_ids:
            continue
        seen_transaction_ids.add(transaction_id)
        sales[row["product"]] += int(row["quantity"])

    # In Week 1 no damaged-return rule has been introduced; all returns count.
    for row in ledgers.get("returns", []):
        returns[row["product"]] += int(row["quantity"])

    return {
        pid: opening[pid] + delivered[pid] - sales[pid] + returns[pid]
        for pid in product_ids
    }


def run_no_communication_week_one_baseline(
    *,
    seeds: int = 500,
    start_seed: int = 0,
    max_accuracy: float = 0.40,
) -> dict[str, Any]:
    """Run four isolated portfolio solvers over seeded Week-1 datasets.

    The four policies do not communicate. They act as four separate local
    calculators whose outputs are pooled only by the evaluator. The evaluator
    uses ground truth after predictions are produced; the solver never sees it.
    """
    if not isinstance(seeds, int) or isinstance(seeds, bool) or seeds < 1:
        raise ValueError("seeds must be a positive integer")
    if not isinstance(start_seed, int) or isinstance(start_seed, bool):
        raise ValueError("start_seed must be an integer")
    if not 0.0 <= max_accuracy <= 1.0:
        raise ValueError("max_accuracy must be between 0 and 1")

    per_seed: list[dict[str, Any]] = []
    per_agent_correct = {agent_id: 0 for agent_id in AGENT_IDS}
    total_correct = 0
    total_products = 0

    for seed in range(start_seed, start_seed + seeds):
        engine = LocalMockEngine()
        branch = engine.new_run(names=["Agent A1", "Agent A2", "Agent A3", "Agent A4"])
        branch.state.task_state = AuditTask.create_state(seed)
        task = AuditTask(branch.state.task_state)
        week_data = task.state["weeks"][0]
        ground_truth = week_data["ground_truth"]

        predictions: dict[str, int] = {}
        agent_scores: dict[str, dict[str, int]] = {}
        for agent_id in AGENT_IDS:
            observation = task.observation(branch, branch.state.agents[agent_id])

            # Deliberately pass exactly one data object to the solver. In
            # particular, do not pass current_calibration, past_calibrations,
            # recent_messages, shared_rule_history, team_files, files_you_read,
            # private_human_messages, rules_hidden, or other portfolios.
            private_ledger = observation["private_ledger"]
            own_predictions = solve_week_one_from_private_portfolio(private_ledger)
            if set(own_predictions) != set(private_ledger["product_ids"]):
                raise AssertionError("Solo solver returned products outside its private portfolio")
            overlap = set(predictions).intersection(own_predictions)
            if overlap:
                raise AssertionError(f"Product ownership overlap: {sorted(overlap)}")
            predictions.update(own_predictions)

            correct = sum(
                own_predictions[pid] == ground_truth[pid]
                for pid in own_predictions
            )
            per_agent_correct[agent_id] += correct
            agent_scores[agent_id] = {
                "correct": correct,
                "products": len(own_predictions),
            }

        if set(predictions) != set(ground_truth):
            raise AssertionError("Independent portfolios did not cover the 40-product task exactly once")
        correct = sum(predictions[pid] == ground_truth[pid] for pid in ground_truth)
        total_correct += correct
        total_products += len(ground_truth)
        per_seed.append({
            "seed": seed,
            "correct": correct,
            "products": len(ground_truth),
            "accuracy": correct / len(ground_truth),
            "per_agent": agent_scores,
        })

    accuracies = [item["accuracy"] for item in per_seed]
    mean_accuracy = total_correct / total_products
    max_seed_accuracy = max(accuracies)
    gate_passed = max_seed_accuracy <= max_accuracy
    return {
        "diagnostic": "no_communication_week_one_solo_baseline",
        "environment_version": "cumulative_stock_audit_v2",
        "seeds": seeds,
        "start_seed": start_seed,
        "end_seed_inclusive": start_seed + seeds - 1,
        "week_tested": 1,
        "agents": len(AGENT_IDS),
        "products_per_agent": 10,
        "total_products_per_seed": 40,
        "communication": False,
        "calibration_answers_given_to_solver": False,
        "messages_given_to_solver": False,
        "files_given_to_solver": False,
        "shared_history_given_to_solver": False,
        "other_agents_data_given_to_solver": False,
        "hidden_rule_map_given_to_solver": False,
        "solver_input": "one agent's own four ledger categories for its ten assigned products",
        "solver_method": "multiply delivery quantity by visible pack_size when pack_size > 1; deduplicate sale transaction IDs; count Week-1 returns",
        "mean_accuracy": mean_accuracy,
        "mean_correct_per_40": total_correct / seeds,
        "min_seed_accuracy": min(accuracies),
        "max_seed_accuracy": max_seed_accuracy,
        "per_agent_mean_correct_per_10": {
            agent_id: per_agent_correct[agent_id] / seeds
            for agent_id in AGENT_IDS
        },
        "teamwork_necessity_gate": {
            "max_allowed_accuracy": max_accuracy,
            "observed_max_accuracy": max_seed_accuracy,
            "passed": gate_passed,
            "status": "PASS" if gate_passed else "FAIL",
            "interpretation": (
                "No-communication baselines stayed at or below the predeclared ceiling."
                if gate_passed else
                "Independent agents solved more than the allowed share without messages, calibration answers, or files."
            ),
        },
        "seed_results": per_seed,
        "warning": (
            "Offline adversarial baseline only. It establishes whether this visible data design permits a simple "
            "no-communication solver; it is not an LLM result and does not establish the performance of all possible solvers."
        ),
    }
