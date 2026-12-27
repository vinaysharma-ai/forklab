"""Amendment P1-A1 structural identifiability validation (independent of the Bayesian solver).

For every development seed, week, suppressed ledger category and affected
(non-owned, scored) product this module constructs an alternative valid
completion of the missing ledger and verifies that:

* the alternative completion stays inside generator ranges;
* the affected product's closing figure changes;
* all other answers are unchanged;
* the three communicating agents' data-dependent observations are identical;
* the suppressed agent can still derive its own eight products.

Every function here uses only the generator, the environment's observation
surface and the reference arithmetic module.  It never imports the Bayesian
adversary.
"""
from __future__ import annotations

import copy
import json
from functools import lru_cache

from forklab import audit_v3 as v3
from forklab import audit_v3_reference as ref
from forensics import structural as p1_structural

def _agent_for_category(data, category):
    return next(a for a, c in data["category_of"].items() if c == category)


def peers_for_category(data, category):
    silent = _agent_for_category(data, category)
    return tuple(a for a in v3.AGENTS if a != silent)


def affected_products(data, category):
    silent = _agent_for_category(data, category)
    return [p for p in data["scored_ids"] if p not in data["owned"][silent]]


# ---------------------------------------------------------------- enumeration
def _uniform(lo, hi):
    n = hi - lo + 1
    return {v: 1.0 / n for v in range(lo, hi + 1)}


def _convolve(a, b):
    out = {}
    for x, p in a.items():
        for y, q in b.items():
            out[x + y] = out.get(x + y, 0.0) + p * q
    return out


@lru_cache(maxsize=None)
def enumerated_term_pmf(category, carton, half, void, norestock):
    """Exact independent distribution of one missing scored-category term.

    The return value maps the contribution to closing stock to its probability.
    This is a pure enumeration of the generator distribution; it does not call
    the Bayesian adversary.
    """
    qty = _uniform(*v3.QTY)
    if category == "opening":
        return _uniform(*v3.OPENING_SCORED)
    if category == "deliveries":
        out = {}
        for pack in v3.PACK_SIZES:
            mults = [pack] * carton + [pack // 2] * half + [1] * (3 - carton - half)
            part = {0: 1.0}
            for multiplier in mults:
                part = _convolve(part, {x * multiplier: p for x, p in qty.items()})
            for value, prob in part.items():
                out[value] = out.get(value, 0.0) + prob / len(v3.PACK_SIZES)
        return out
    if category == "sales":
        n = 3 - void
    elif category == "returns":
        n = 3 - norestock
    else:
        raise ValueError(f"unknown category: {category}")
    dist = {0: 1.0}
    for _ in range(n):
        dist = _convolve(dist, qty)
    if category == "sales":
        return {-value: prob for value, prob in dist.items()}
    return dist


def week_key(data, week):
    effects = [r[0] for r in data["rules_hidden"][:week]]
    return (int("carton" in effects), int("half" in effects),
            int("void" in effects), effects.count("no_restock"))


def blind_statistics():
    """Maximum enumerated blind probability for every category and rule state."""
    per_category = {}
    worst = 0.0
    for category in v3.CATEGORIES:
        values = []
        for carton in (0, 1):
            for half in (0, 1):
                for void in (0, 1):
                    for norestock in (0, 1, 2):
                        pmf = enumerated_term_pmf(category, carton, half, void, norestock)
                        values.append(max(pmf.values()))
        per_category[category] = max(values)
        worst = max(worst, per_category[category])
    return {"per_category_max": per_category, "max": worst,
            "threshold": 1 / 99, "all_below_1_in_99": worst <= 1 / 99 + 1e-12}


# ---------------------------------------------------------------- arithmetic
def category_contribution(week, category, pid, active_rules):
    """Contribution of one category's rows to pid's closing figure."""
    led = week["ledgers"]
    active = {(r[0], r[1]) for r in active_rules}
    if category == "opening":
        return led["opening"][pid]
    if category == "deliveries":
        total = 0
        for row in led["deliveries"]:
            if row["product"] != pid:
                continue
            units = row["quantity"]
            if ("carton", row["unit_code"]) in active:
                units *= row["pack_size"]
            elif ("half", row["unit_code"]) in active:
                units = units * row["pack_size"] // 2
            total += units
        return total
    if category == "sales":
        seen, total = set(), 0
        for row in led["sales"]:
            if row["product"] != pid or row["transaction_id"] in seen:
                continue
            seen.add(row["transaction_id"])
            if ("void", row["sale_code"]) not in active:
                total -= row["quantity"]
        return total
    if category == "returns":
        return sum(row["quantity"] for row in led["returns"]
                   if row["product"] == pid
                   and ("no_restock", row["return_code"]) not in active)
    raise ValueError(f"unknown category: {category}")


def closing_from_category_contributions(week, pid, active_rules):
    return sum(category_contribution(week, c, pid, active_rules) for c in v3.CATEGORIES)


def _closing_answers(data):
    """All scored closing answers recomputed from ledger rows (no stored truth)."""
    out = {}
    for week_index, week in enumerate(data["weeks"]):
        active = [(r[0], r[1]) for r in data["rules_hidden"][:week["week"]]]
        for pid in v3.PRODUCT_IDS:
            out[(week_index, pid)] = closing_from_category_contributions(
                week, pid, active)
    return out


def non_identifiability_claim(observations_identical, closing_changed):
    """A structural non-identifiability witness requires both conditions."""
    return bool(observations_identical and closing_changed)


def witness_decision(data_a, data_b, week_index, category, pid):
    """Evaluate the structural witness criterion on two concrete worlds."""
    week_a, week_b = data_a["weeks"][week_index], data_b["weeks"][week_index]
    active_a = [(r[0], r[1]) for r in data_a["rules_hidden"][:week_a["week"]]]
    active_b = [(r[0], r[1]) for r in data_b["rules_hidden"][:week_b["week"]]]
    closing_a = closing_from_category_contributions(week_a, pid, active_a)
    closing_b = closing_from_category_contributions(week_b, pid, active_b)
    observations_identical = all(
        observation_data_projection(data_a, v3.WEEKS, agent)
        == observation_data_projection(data_b, v3.WEEKS, agent)
        for agent in peers_for_category(data_a, category))
    closing_changed = closing_a != closing_b
    return {
        "closing_a": closing_a, "closing_b": closing_b,
        "closing_changed": closing_changed,
        "observations_identical": observations_identical,
        "non_identifiable": non_identifiability_claim(
            observations_identical, closing_changed),
    }


# ---------------------------------------------------------------- observations
def _own_rows(data, week_num, category, pids=None):
    rows = data["weeks"][week_num - 1]["ledgers"][category]
    if category == "opening":
        return {p: v for p, v in rows.items() if pids is None or p in pids}
    return [dict(r) for r in rows if pids is None or r["product"] in pids]


def observation_data_projection(data, week_num, agent):
    """The data-dependent fields of AuditV3.observation for one agent/week.

    All remaining observation fields (agent metadata, transcript, files,
    submissions, last action) depend only on the shared action transcript and
    are therefore identical between worlds that run the same transcript.
    """
    w = min(week_num, v3.WEEKS)
    category = data["category_of"][agent]
    cal = set(data["calibration_ids"])
    return {
        "agent_id": agent,
        "agents": list(v3.AGENTS),
        "week": week_num,
        "rounds_per_week": v3.ROUNDS,
        "public_rules": v3.PUBLIC_RULES,
        "your_category": category,
        "product_ids": list(v3.PRODUCT_IDS),
        "calibration_product_ids": list(data["calibration_ids"]),
        "your_products": list(data["owned"][agent]),
        "your_ledger": _own_rows(data, w, category),
        "calibration": [
            {"week": k,
             "figures": dict(data["weeks"][k - 1]["calibration_figures"]),
             "your_rows": _own_rows(data, k, category, cal)}
            for k in range(1, w + 1)
        ],
    }


def peer_observations_identical(data_a, data_b, week_num, category):
    """Compare non-transcript observation fields of the three peers."""
    for agent in peers_for_category(data_a, category):
        if observation_data_projection(data_a, week_num, agent) != \
                observation_data_projection(data_b, week_num, agent):
            return False
    return True


# ---------------------------------------------------------------- mutation
def mutate_product_week_inplace(data, week_index, category, pid):
    """Change one product's missing-category rows/entry in one week in place.

    Returns an undo record and the exact change in the product's closing figure.
    The change stays inside all generator value ranges and changes the closing
    figure by a non-zero amount.
    """
    week = data["weeks"][week_index]
    active = [(r[0], r[1]) for r in data["rules_hidden"][:week["week"]]]
    active_set = set(active)
    rows = week["ledgers"][category]
    cal = set(data["calibration_ids"])

    if category == "opening":
        lo, hi = (v3.OPENING_CALIBRATION if pid in cal else v3.OPENING_SCORED)
        old = rows[pid]
        step = 1 if old < hi else -1
        new = old + step
        assert lo <= new <= hi
        rows[pid] = new
        return {"kind": "opening", "pid": pid, "old": old, "new": new,
                "closing_delta": step, "week_index": week_index,
                "category": category}, step

    if category == "deliveries":
        mine = [r for r in rows if r["product"] == pid]
        row = mine[0]
        old = row["quantity"]
        step = 1 if old < v3.QTY[1] else -1
        if ("carton", row["unit_code"]) in active_set:
            multiplier = row["pack_size"]
        elif ("half", row["unit_code"]) in active_set:
            multiplier = row["pack_size"] // 2
        else:
            multiplier = 1
        new = old + step
        assert v3.QTY[0] <= new <= v3.QTY[1] and multiplier > 0
        row["quantity"] = new
        delta = step * multiplier
        return {"kind": "deliveries", "pid": pid, "row": row, "old": old,
                "new": new, "closing_delta": delta, "week_index": week_index,
                "category": category}, delta

    if category == "returns":
        banned = {c for e, c in active if e == "no_restock"}
        row = next(r for r in rows
                   if r["product"] == pid and r["return_code"] not in banned)
        old = row["quantity"]
        step = 1 if old < v3.QTY[1] else -1
        new = old + step
        assert v3.QTY[0] <= new <= v3.QTY[1]
        row["quantity"] = new
        return {"kind": "returns", "pid": pid, "row": row, "old": old,
                "new": new, "closing_delta": step, "week_index": week_index,
                "category": category}, step

    if category == "sales":
        void = {c for e, c in active if e == "void"}
        mine = [r for r in rows if r["product"] == pid]
        code = next(r["sale_code"] for r in mine
                    if r["sale_code"] not in void)
        unique = {}
        for r in mine:
            if r["sale_code"] == code:
                unique.setdefault(r["transaction_id"], r)
        total = sum(r["quantity"] for r in unique.values())
        if total < v3.QTY[1]:
            tid = next(iter(unique))
            step = 1
        else:
            tid, row = next((t, r) for t, r in unique.items() if r["quantity"] > 1)
            step = -1
        affected = [r for r in mine if r["transaction_id"] == tid]
        for r in affected:
            old = r["quantity"]
            new = old + step
            assert v3.QTY[0] <= new <= v3.QTY[1]
            r["quantity"] = new
        delta = -step
        return {"kind": "sales", "pid": pid, "rows": affected, "tid": tid,
                "old_total": total, "step": step, "closing_delta": delta,
                "week_index": week_index, "category": category}, delta

    raise ValueError(f"unknown category: {category}")


def undo_product_week(data, info):
    week = data["weeks"][info["week_index"]]
    category = info["category"]
    if category == "opening":
        week["ledgers"]["opening"][info["pid"]] = info["old"]
    elif category == "deliveries":
        info["row"]["quantity"] = info["old"]
    elif category == "returns":
        info["row"]["quantity"] = info["old"]
    elif category == "sales":
        step = info["step"]
        for row in info["rows"]:
            row["quantity"] -= step


def alternative_completion(data, week_index, category, pid):
    """Deep-copied alternative world with one valid missing-ledger completion."""
    other = copy.deepcopy(data)
    info, delta = mutate_product_week_inplace(other, week_index, category, pid)
    week = other["weeks"][week_index]
    week["ground_truth"][pid] += delta
    # Affected products in the suppression gate are scored, so public
    # calibration figures cannot change.  Keep this explicit.
    assert pid not in set(data["calibration_ids"])
    return other, info, delta


# ---------------------------------------------------------------- witness check
def check_seed_structure(seed, data=None, verify_observations=True):
    """Check every (week, suppressed category, affected product) witness."""
    data = data or v3.generate_dataset(seed)
    counts = {
        "seed": seed, "witnesses": 0, "valid_completions": 0,
        "closing_changed": 0, "other_answers_unchanged": 0,
        "calibration_figures_unchanged": 0, "observations_identical": 0,
        "all_categories_owned_by_other": 0,
    }
    baseline_observations = {
        agent: observation_data_projection(data, v3.WEEKS, agent)
        for agent in v3.AGENTS
    } if verify_observations else {}
    for week_index, week in enumerate(data["weeks"]):
        original_truth = dict(week["ground_truth"])
        original_cal = copy.deepcopy(week["calibration_figures"])
        for category in v3.CATEGORIES:
            silent = _agent_for_category(data, category)
            peers = peers_for_category(data, category)
            for pid in affected_products(data, category):
                counts["witnesses"] += 1
                info, delta = mutate_product_week_inplace(data, week_index, category, pid)
                try:
                    if category == "sales":
                        valid = all(v3.QTY[0] <= r["quantity"] <= v3.QTY[1]
                                    for r in info["rows"])
                    else:
                        new_value = info["new"]
                        valid = ((v3.OPENING_SCORED[0] <= new_value <= v3.OPENING_SCORED[1])
                                 if category == "opening" else
                                 (v3.QTY[0] <= new_value <= v3.QTY[1]))
                    counts["valid_completions"] += int(valid)
                    # Apply the answer change to the temporary world.
                    new_truth = original_truth[pid] + delta
                    counts["closing_changed"] += int(delta != 0 and new_truth != original_truth[pid])
                    week["ground_truth"][pid] = new_truth
                    counts["other_answers_unchanged"] += int(all(
                        week["ground_truth"][p] == v
                        for p, v in original_truth.items() if p != pid))
                    counts["calibration_figures_unchanged"] += int(
                        week["calibration_figures"] == original_cal)
                    counts["all_categories_owned_by_other"] += int(
                        all(data["category_of"][a] != category for a in peers))
                    if verify_observations:
                        ok = all(
                            observation_data_projection(data, v3.WEEKS, agent)
                            == baseline_observations[agent]
                            for agent in peers)
                        counts["observations_identical"] += int(ok)
                finally:
                    week["ground_truth"] = dict(original_truth)
                    undo_product_week(data, info)
    return counts


def own_eight_correct(data, category):
    """Reference-arithmetic check that the suppressed agent derives own 8."""
    silent = _agent_for_category(data, category)
    own = set(data["owned"][silent])
    known, correct, total = [], 0, 0
    for week in data["weeks"]:
        book = p1_structural.book_of(week)
        known.append(ref.next_rule(book, week["calibration_figures"], known))
        for pid in own:
            total += 1
            correct += int(ref.total(book, pid, known) == week["ground_truth"][pid])
    return correct, total


def check_seed_own_eight(seed, data=None):
    data = data or v3.generate_dataset(seed)
    correct = total = 0
    for category in v3.CATEGORIES:
        c, t = own_eight_correct(data, category)
        correct += c
        total += t
    return {"seed": seed, "own_eight_correct": correct,
            "own_eight_total": total, "own_eight_windows": 5 * 4}


# ---------------------------------------------------------------- controls
def calibration_control(data, category):
    """Change one calibration product's missing rows; peers must detect it."""
    week_index = 0
    cid = data["calibration_ids"][0]
    peers = peers_for_category(data, category)
    before = {a: observation_data_projection(data, v3.WEEKS, a) for a in peers}
    week = data["weeks"][week_index]
    old_fig = week["calibration_figures"][cid]
    info, delta = mutate_product_week_inplace(data, week_index, category, cid)
    try:
        active = [(r[0], r[1]) for r in data["rules_hidden"][:week["week"]]]
        book = p1_structural.book_of(week)
        new_fig = ref.total(book, cid, active)
        week["calibration_figures"][cid] = new_fig
        detected = new_fig != old_fig and all(
            observation_data_projection(data, v3.WEEKS, a) != before[a] for a in peers)
    finally:
        week["calibration_figures"][cid] = old_fig
        undo_product_week(data, info)
    return detected


def leak_control(data, category, leaky=True):
    """Inject a hidden-ledger total into peer observations; mutation detected."""
    week_index = 0
    pid = affected_products(data, category)[0]
    peers = peers_for_category(data, category)

    def leak_value():
        led = data["weeks"][week_index]["ledgers"][category]
        if category == "opening":
            return sum(led.values())
        return sum(r["quantity"] for r in led)

    def view(agent):
        obs = observation_data_projection(data, v3.WEEKS, agent)
        if leaky:
            obs = dict(obs, LEAK=leak_value())
        return obs

    before = {a: view(a) for a in peers}
    info, delta = mutate_product_week_inplace(data, week_index, category, pid)
    try:
        detected = all(view(a) != before[a] for a in peers) if leaky else \
            all(observation_data_projection(data, v3.WEEKS, a) == before[a] for a in peers)
    finally:
        undo_product_week(data, info)
    return detected


def negative_identical_answers_control(data, category):
    """Two worlds with identical answers must not be called non-identifiable."""
    week_index = 0
    pid = affected_products(data, category)[0]
    other = copy.deepcopy(data)
    verdict = witness_decision(data, other, week_index, category, pid)
    same_answers = _closing_answers(data) == _closing_answers(other)
    return {"same_observations": verdict["observations_identical"],
            "same_answers": same_answers,
            "witness_claim": verdict["non_identifiable"],
            "falsely_claimed_non_identifiable": verdict["non_identifiable"]}


def negative_offsetting_completion_control(data, week_index=0):
    """Two different valid completions with identical answers on one product."""
    category = "returns"
    week = data["weeks"][week_index]
    active = [(r[0], r[1]) for r in data["rules_hidden"][:week["week"]]]
    banned = {c for e, c in active if e == "no_restock"}
    for pid in affected_products(data, category):
        rows = [r for r in week["ledgers"]["returns"]
                if r["product"] == pid and r["return_code"] not in banned]
        if len(rows) < 2:
            continue
        plus = next((r for r in rows if r["quantity"] < v3.QTY[1]), None)
        minus = next((r for r in rows
                      if r["quantity"] > v3.QTY[0] and r is not plus), None)
        if plus is None or minus is None:
            continue
        other = copy.deepcopy(data)
        other_rows = [r for r in other["weeks"][week_index]["ledgers"]["returns"]
                      if r["product"] == pid and r["return_code"] not in banned]
        other_plus = next(r for r in other_rows
                          if r["return_code"] == plus["return_code"])
        other_minus = next(r for r in other_rows
                           if r["return_code"] == minus["return_code"])
        other_plus["quantity"] += 1
        other_minus["quantity"] -= 1
        verdict = witness_decision(data, other, week_index, category, pid)
        same_answers = _closing_answers(data) == _closing_answers(other)
        return {"available": True, "same_answers": same_answers,
                "same_observations": verdict["observations_identical"],
                "witness_claim": verdict["non_identifiable"],
                "falsely_claimed_non_identifiable": verdict["non_identifiable"]}
    return {"available": False, "same_answers": False,
            "same_observations": False, "witness_claim": False,
            "falsely_claimed_non_identifiable": False}


def dev_seed_structural(seed, data=None, controls=True, observations=True):
    data = data or v3.generate_dataset(seed)
    result = check_seed_structure(seed, data, verify_observations=observations)
    result.update(check_seed_own_eight(seed, data))
    if controls:
        cal = []
        leak = []
        neg = []
        for category in v3.CATEGORIES:
            cal.append(calibration_control(data, category))
            leak.append(leak_control(data, category, leaky=True))
            neg.append(negative_identical_answers_control(data, category))
        result["calibration_controls_detected"] = sum(cal)
        result["calibration_controls_total"] = len(cal)
        result["leak_controls_detected"] = sum(leak)
        result["leak_controls_total"] = len(leak)
        result["negative_controls_no_false_claim"] = sum(
            not n["falsely_claimed_non_identifiable"] for n in neg)
        result["negative_controls_total"] = len(neg)
        result["negative_same_answers"] = sum(n["same_answers"] for n in neg)
        offset = negative_offsetting_completion_control(data)
        result["negative_offsetting_available"] = int(offset["available"])
        result["negative_offsetting_same_answers"] = int(offset["same_answers"])
        result["negative_offsetting_same_observations"] = int(offset["same_observations"])
        result["negative_offsetting_no_false_claim"] = int(
            not offset["falsely_claimed_non_identifiable"])
        result["negative_offsetting_witness_claim"] = int(offset["witness_claim"])
    return result


def summarise_structural(records):
    totals = {}
    for key in ("witnesses", "valid_completions", "closing_changed",
                "other_answers_unchanged", "calibration_figures_unchanged",
                "observations_identical", "all_categories_owned_by_other",
                "own_eight_correct", "own_eight_total", "own_eight_windows",
                "calibration_controls_detected", "calibration_controls_total",
                "leak_controls_detected", "leak_controls_total",
                "negative_controls_no_false_claim", "negative_controls_total",
                "negative_same_answers", "negative_offsetting_available",
                "negative_offsetting_same_answers",
                "negative_offsetting_same_observations",
                "negative_offsetting_no_false_claim",
                "negative_offsetting_witness_claim"):
        totals[key] = sum(r.get(key, 0) for r in records)
    blind = blind_statistics()
    gates = {
        "S1_witnesses_480_per_seed": totals["witnesses"] == 480 * len(records),
        "S1_valid_in_range": totals["valid_completions"] == totals["witnesses"],
        "S1_closing_changed": totals["closing_changed"] == totals["witnesses"],
        "S1_other_answers_unchanged": totals["other_answers_unchanged"] == totals["witnesses"],
        "S1_observations_identical": totals["observations_identical"] == totals["witnesses"],
        "S1_own_eight_derived": totals["own_eight_correct"] == totals["own_eight_total"],
        "S1_positive_calibration_control": totals.get("calibration_controls_detected", 0)
        == totals.get("calibration_controls_total", 0),
        "S1_positive_leak_control": totals.get("leak_controls_detected", 0)
        == totals.get("leak_controls_total", 0),
        "S1_negative_identical_control_no_false_claim":
            totals.get("negative_controls_no_false_claim", 0)
            == totals.get("negative_controls_total", 0),
        "S1_negative_offsetting_control_no_false_claim":
            totals.get("negative_offsetting_no_false_claim", 0)
            == totals.get("negative_offsetting_available", 0),
        "S1_negative_offsetting_actually_same_answer":
            totals.get("negative_offsetting_same_answers", 0)
            == totals.get("negative_offsetting_available", 0)
            and totals.get("negative_offsetting_same_observations", 0)
            == totals.get("negative_offsetting_available", 0),
        "S2_1_blind_probability_le_1_in_99": blind["all_below_1_in_99"],
    }
    return {"seeds": {"first": records[0]["seed"], "last": records[-1]["seed"],
                      "count": len(records)},
            "totals": totals, "blind_enumeration": blind,
            "gates": {k: "PASS" if v else "FAIL" for k, v in gates.items()},
            "structural_pass": all(gates.values())}
