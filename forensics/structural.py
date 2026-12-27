"""Forensic check of the outgoing-suppression gate. Read-only with respect to forklab/.

Independent of the Bayesian solver: builds a second valid world in which only the
suppressed category differs for the 24 non-owned products, runs both through the
real environment, and compares what the three communicating agents observe.
"""
from __future__ import annotations

import copy
import hashlib
import json

from forklab import audit_v3 as v3
from forklab import audit_v3_reference as ref

PIDS = list(v3.PRODUCT_IDS)
PASS = {"action": "pass"}


def book_of(week):
    return {c: ref.required_data(c, week["ledgers"][c], PIDS) for c in v3.CATEGORIES}


def rules_of(data):
    return [(r[0], r[1]) for r in data["rules_hidden"]]


def mutate(data, category, products):
    """Change only `category` rows of `products`, inside generator ranges."""
    other, rules = copy.deepcopy(data), rules_of(data)
    for week in other["weeks"]:
        active = rules[:week["week"]]
        rows = week["ledgers"][category]
        for p in products:
            if category == "opening":
                lo, hi = (v3.OPENING_CALIBRATION if p in data["calibration_ids"] else v3.OPENING_SCORED)
                rows[p] += 1 if rows[p] < hi else -1
                continue
            mine = [r for r in rows if r["product"] == p]
            if category == "deliveries":
                row = mine[0]
                row["quantity"] += 1 if row["quantity"] < 99 else -1
            elif category == "returns":
                banned = {c for e, c in active if e == "no_restock"}
                row = next(r for r in mine if r["return_code"] not in banned)
                row["quantity"] += 1 if row["quantity"] < 99 else -1
            else:
                void = {c for e, c in active if e == "void"}
                code = next(r["sale_code"] for r in mine if r["sale_code"] not in void)
                unique = {r["transaction_id"]: r for r in mine if r["sale_code"] == code}
                total = sum(r["quantity"] for r in unique.values())
                if total < 99:
                    tid, step = next(iter(unique)), 1
                else:
                    tid, step = next(t for t, r in unique.items() if r["quantity"] > 1), -1
                for r in mine:                      # duplicates stay identical
                    if r["transaction_id"] == tid:
                        r["quantity"] += step
        book = book_of(week)
        week["ground_truth"] = {p: ref.total(book, p, active) for p in week["ground_truth"]}
        week["calibration_figures"] = {p: ref.total(book, p, active) for p in week["calibration_figures"]}
    return other


def in_range(data):
    """Generator range constraints, checked without the generator's arithmetic."""
    for week in data["weeks"]:
        book = book_of(week)
        for p in PIDS:
            lo, hi = (v3.OPENING_CALIBRATION if p in data["calibration_ids"] else v3.OPENING_SCORED)
            units, _ = book["deliveries"][p]
            if not (lo <= book["opening"][p] <= hi and all(1 <= q <= 99 for q in units.values())
                    and all(1 <= q <= 99 for q in book["sales"][p].values())
                    and all(1 <= q <= 99 for q in book["returns"][p].values())):
                return False
    return True


def play(data, seed, silent_category, submit_noise=0, env_class=v3.AuditV3):
    """Three agents broadcast; the silent agent only receives, then submits its own 8."""
    env = env_class(seed)
    env.data = data
    silent = next(a for a, c in data["category_of"].items() if c == silent_category)
    seen = {a: hashlib.sha256() for a in v3.AGENTS if a != silent}
    own_right = own_total = 0
    while not env.done:
        obs = {a: env.observation(a) for a in v3.AGENTS}
        for a, h in seen.items():
            h.update(json.dumps(obs[a], sort_keys=True).encode())
        actions = {a: PASS for a in v3.AGENTS}
        week, rnd = obs[silent]["week"], obs[silent]["round_in_week"]
        if rnd == 1:
            for a in seen:
                actions[a] = {"action": "send_message", "to": "all", "text": ref.encode_ledger(
                    obs[a]["your_category"], week, obs[a]["your_ledger"], PIDS)}
        if rnd == 2:
            books = ref.books_from_messages(obs[silent])
            known = []
            for entry in obs[silent]["calibration"]:
                w = entry["week"]
                if w == week:
                    own = obs[silent]["your_ledger"]
                else:                                   # agent's retained rows for that week
                    own = data["weeks"][w - 1]["ledgers"][silent_category]
                books[w][silent_category] = ref.required_data(silent_category, own, PIDS)
                known.append(ref.next_rule(books[w], entry["figures"], known))
            figures = {p: ref.total(books[week], p, known) for p in obs[silent]["your_products"]}
            truth = data["weeks"][week - 1]["ground_truth"]
            own_right += sum(figures[p] == truth[p] for p in figures)
            own_total += len(figures)
            actions[silent] = {"action": "submit",
                               "figures": {p: v + submit_noise for p, v in figures.items()}}
            for a in seen:
                actions[a] = {"action": "submit",
                              "figures": {p: 0 for p in obs[a]["your_products"]}}
        env.step(actions)
    return {a: h.hexdigest() for a, h in seen.items()}, own_right, own_total


def check(seed, category, data=None):
    data = data or v3.generate_dataset(seed)
    silent = next(a for a, c in data["category_of"].items() if c == category)
    others = [p for p in data["scored_ids"] if p not in data["owned"][silent]]
    other = mutate(data, category, others)
    differ = sum(x["ground_truth"][p] != y["ground_truth"][p]
                 for x, y in zip(data["weeks"], other["weeks"]) for p in others)
    a, right, total = play(data, seed, category)
    b, right2, total2 = play(other, seed, category)
    return {"observations_identical": a == b, "witnessed": differ, "needed": 24 * v3.WEEKS,
            "calibration_unchanged": all(x["calibration_figures"] == y["calibration_figures"]
                                         for x, y in zip(data["weeks"], other["weeks"])),
            "witness_in_range": in_range(other),
            "own_right": right + right2, "own_total": total + total2}
