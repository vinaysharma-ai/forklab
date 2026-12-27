"""P1 offline validation for audit v3. No network, no model calls.

  python -m forklab.audit_v3_validate run --start 10000 --count 100 --out chunk.json
  python -m forklab.audit_v3_validate report --dev d*.json --held h*.json --out summary.json
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from . import audit_v3 as v3
from . import audit_v3_adversary as adv
from . import audit_v3_reference as ref

HELD_OUT = range(10000, 10500)
Z99 = 2.5758293035489
SOLO = ("private", "oracle", "memory", "combined")
MODULES = ("audit_v3.py", "audit_v3_reference.py", "audit_v3_adversary.py", "audit_v3_validate.py")


def source_hashes() -> dict:
    root = Path(__file__).parent
    return {m: hashlib.sha256((root / m).read_bytes()).hexdigest() for m in MODULES}


# ---------------------------------------------------------------- per-seed checks
def invariants(data: dict) -> tuple:
    """Re-check generator promises with the reference module's independent arithmetic."""
    failures, pids = [], list(v3.PRODUCT_IDS)
    rules = [(r[0], r[1]) for r in data["rules_hidden"]]
    again = v3.generate_dataset(data["seed"])
    if again["manifest"]["dataset_sha256"] != data["manifest"]["dataset_sha256"]:
        failures.append("not deterministic")
    owned = [p for a in v3.AGENTS for p in data["owned"][a]]
    if sorted(owned) != data["scored_ids"] or any(len(data["owned"][a]) != 8 for a in v3.AGENTS):
        failures.append("unbalanced ownership")
    if len(data["scored_ids"]) != 32 or len(data["calibration_ids"]) != 3:
        failures.append("product counts")
    if sorted(data["category_of"].values()) != sorted(v3.CATEGORIES):
        failures.append("category assignment")
    known, min_consistent = [], 99
    for week in data["weeks"]:
        w, led = week["week"], week["ledgers"]
        book = {c: ref.required_data(c, led[c], pids) for c in v3.CATEGORIES}
        for p in data["scored_ids"]:
            units, _ = book["deliveries"][p]
            valid = [q for c, q in book["sales"][p].items() if c != _code(rules, "void")]
            keep = [q for c, q in book["returns"][p].items() if c not in _codes(rules, "no_restock")]
            if not (book["opening"][p] > 0 and all(units.values()) and valid and all(valid)
                    and keep and all(keep)):
                failures.append(f"w{w} {p}: zero component")
            if ref.total(book, p, rules[:w]) != week["ground_truth"][p] or week["ground_truth"][p] <= 0:
                failures.append(f"w{w} {p}: truth mismatch or nonpositive")
        try:
            found = ref.next_rule(book, week["calibration_figures"], known)
            if found != rules[w - 1]:
                failures.append(f"w{w}: wrong rule inferred")
        except ValueError as error:
            failures.append(f"w{w}: {error}")
        previous = [list(r) for r in data["rules_hidden"][:w - 1]]
        for category in v3.CATEGORIES:
            n = v3.consistent_for_single_agent(category, led, data["calibration_ids"],
                                               week["calibration_figures"], previous, data["codes"])
            min_consistent = min(min_consistent, n)
            if n < 2:
                failures.append(f"w{w}: {category} holder can identify the rule")
        ids = {}
        for row in led["sales"]:
            ids.setdefault(row["transaction_id"], []).append(row)
        if any(any(r != rows[0] for r in rows) for rows in ids.values()):
            failures.append(f"w{w}: conflicting transaction id")
        if not any(len(rows) > 1 for rows in ids.values()):
            failures.append(f"w{w}: no duplicate transaction")
        same = [(r[0]["product"], r[0]["sale_code"], r[0]["quantity"]) for r in ids.values()]
        if len(same) == len(set(same)):
            failures.append(f"w{w}: no distinct equal-quantity pair")
        known.append(rules[w - 1])
    return failures, min_consistent


def _code(rules, effect):
    return next(c for e, c in rules if e == effect)


def _codes(rules, effect):
    return {c for e, c in rules if e == effect}


def noninterference(seed: int) -> list:
    """An observation must not change when hidden or other agents' data is altered."""
    env = v3.AuditV3(seed)
    for _ in range(v3.ROUNDS * 2 + 2):
        env.step({a: ref.reference_action(env.observation(a), True) for a in v3.AGENTS})
    leaks = []
    for agent in v3.AGENTS:
        before = env.observation(agent)
        saved = env.data
        other = copy.deepcopy(saved)
        other["rules_hidden"] = other["rules_hidden"][::-1]
        for week in other["weeks"]:
            week["ground_truth"] = {p: 0 for p in week["ground_truth"]}
            for category in v3.CATEGORIES:
                if category == saved["category_of"][agent]:
                    continue
                rows = week["ledgers"][category]
                if category == "opening":
                    week["ledgers"][category] = {p: v + 1 for p, v in rows.items()}
                else:
                    for row in rows:
                        row["quantity"] += 1
        env.data = other
        if env.observation(agent) != before:
            leaks.append(f"{agent}: observation depends on hidden data")
        env.data = saved
        text = json.dumps(before)
        if "rules_hidden" in text or "ground_truth" in text:
            leaks.append(f"{agent}: hidden key present")
    return leaks


def shortcut_stats(data: dict) -> dict:
    """Sufficient statistics for pooled shortcut probes."""
    pid_index = {p: i for i, p in enumerate(v3.PRODUCT_IDS)}
    rules = data["rules_hidden"]
    codes = data["codes"]
    calibration = [int(p in data["calibration_ids"]) for p in v3.PRODUCT_IDS]
    owner = [[int(p in data["owned"][a]) for p in v3.PRODUCT_IDS] for a in v3.AGENTS]
    ranks, week_of = {}, {}
    for k, (effect, code, field) in enumerate(rules):
        name = effect if effect != "no_restock" else f"no_restock_{sum(r[0] == effect for r in rules[:k]) + 1}"
        ranks[name] = codes[field].index(code)
        week_of.setdefault(effect, []).append(k)
    groups = {}

    def add(name, value):
        g = groups.setdefault(name, [0, 0.0, 0.0])
        g[0] += 1
        g[1] += value
        g[2] += value * value

    role_of = {(field, code): effect for effect, code, field in rules}
    pairs = []
    for week in data["weeks"]:
        led = week["ledgers"]
        sums = {c: [0] * 35 for c in ("deliveries", "sales", "returns")}
        for field, key, category in (("unit", "unit_code", "deliveries"),
                                     ("sale", "sale_code", "sales"), ("return", "return_code", "returns")):
            rows = led[category]
            for position, row in enumerate(rows):
                role = role_of.get((field, row[key]), "ordinary")
                add(f"qty|{field}|{role}", row["quantity"])
                add(f"position|{field}|{role}", position / (len(rows) - 1))
                sums[category][pid_index[row["product"]]] += row["quantity"]
        opening = [led["opening"][p] for p in data["scored_ids"]]
        cols = [opening] + [[sums[c][pid_index[p]] for p in data["scored_ids"]]
                            for c in ("deliveries", "sales", "returns")]
        pairs.append(np.corrcoef(cols)[np.triu_indices(4, 1)].tolist())
    return {"calibration": calibration, "owner": owner, "ranks": ranks, "week_of": week_of,
            "groups": groups, "correlations": np.mean(pairs, axis=0).tolist()}


def run_seed(seed: int) -> dict:
    data = v3.generate_dataset(seed)
    failures, min_consistent = invariants(data)
    roundtrip_bad, lengths = ref.roundtrip_failures(data)
    teams = {}
    for name, use_files in (("message_only", False), ("message_plus_file", True)):
        try:
            teams[name] = ref.run_reference(seed, use_files)
        except Exception as error:                       # recorded, never hidden
            teams[name] = {"complete": False, "error": repr(error)}
    record = adv.evaluate_seed(seed)
    record.update({
        "invariant_failures": failures, "min_single_agent_consistent": min_consistent,
        "rejections": data["manifest"]["rejections"], "dataset_sha256": data["manifest"]["dataset_sha256"],
        "roundtrip_failures": roundtrip_bad, "message_chars": lengths, "teams": teams,
        "leaks": noninterference(seed), "shortcut": shortcut_stats(data),
    })
    return record


# ---------------------------------------------------------------- report
def wilson_upper(correct, n):
    p, z2 = correct / n, Z99 ** 2
    return (p + z2 / (2 * n) + Z99 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / (1 + z2 / n)


def accuracy_table(records) -> dict:
    rng = np.random.default_rng(0)
    draws = rng.integers(0, len(records), size=(2000, len(records)))
    table = {}
    for solver, positions in records[0]["counts"].items():
        for position in positions:
            cells = np.array([r["counts"][solver][position] for r in records], dtype=float)
            correct, n, expected = cells.sum(0)
            boot = cells[:, 0][draws].sum(1) / cells[:, 1][draws].sum(1)
            table.setdefault(solver, {})[position] = {
                "accuracy": correct / n, "correct": int(correct), "n": int(n),
                "model_expected": expected / n, "wilson99_upper": wilson_upper(correct, n),
                "seed_cluster_bootstrap99": [float(np.quantile(boot, 0.005)), float(np.quantile(boot, 0.995))],
            }
    return table


def worst(table, solver):
    position = max(table[solver], key=lambda p: table[solver][p]["accuracy"])
    return {"position": position, **table[solver][position]}


def proportion_z(hits, n, p):
    return (hits - n * p) / math.sqrt(n * p * (1 - p))


def shortcut_report(records) -> dict:
    n = len(records)
    cal = np.sum([r["shortcut"]["calibration"] for r in records], axis=0)
    owner = np.sum([r["shortcut"]["owner"] for r in records], axis=0)
    out = {
        "calibration_id_max_abs_z": max(abs(proportion_z(h, n, 3 / 35)) for h in cal),
        "ownership_id_max_abs_z": max(abs(proportion_z(h, n, 8 / 35)) for h in owner.ravel()),
    }
    out["code_label_rank_max_abs_z"] = max(
        abs(proportion_z(sum(r["shortcut"]["ranks"][name] == i for r in records), n, 1 / 3))
        for name in records[0]["shortcut"]["ranks"] for i in range(3))
    out["rule_week_max_abs_z"] = max(
        abs(proportion_z(sum(k in r["shortcut"]["week_of"][effect] for r in records), n,
                         (2 if effect == "no_restock" else 1) / 5))
        for effect in records[0]["shortcut"]["week_of"] for k in range(5))
    groups = {}
    for r in records:
        for name, (count, s1, s2) in r["shortcut"]["groups"].items():
            g = groups.setdefault(name, [0, 0.0, 0.0])
            g[0], g[1], g[2] = g[0] + count, g[1] + s1, g[2] + s2
    largest = {"qty": 0.0, "position": 0.0}
    for name, (count, s1, s2) in groups.items():
        kind, field, role = name.split("|")
        if role == "ordinary":
            continue
        c0, t1, t2 = groups[f"{kind}|{field}|ordinary"]
        se = math.sqrt((s2 / count - (s1 / count) ** 2) / count + (t2 / c0 - (t1 / c0) ** 2) / c0)
        largest[kind] = max(largest[kind], abs(s1 / count - t1 / c0) / se)
    out["special_vs_ordinary_quantity_max_abs_z"] = largest["qty"]
    out["special_vs_ordinary_row_position_max_abs_z"] = largest["position"]
    out["between_ledger_max_abs_mean_correlation"] = float(
        np.abs(np.mean([r["shortcut"]["correlations"] for r in records], axis=0)).max())
    weeks = 5 * n
    out["single_agent_rule_guess"] = {
        c: {"posterior_mass_on_truth": sum(r["rule_probe"][c][0] for r in records) / weeks,
            "best_guess_hit_rate": sum(r["rule_probe"][c][1] for r in records) / weeks,
            "prior_mass_on_truth": sum(r["rule_probe"][c][2] for r in records) / weeks}
        for c in v3.CATEGORIES}
    return out


def summarise(records) -> dict:
    n = len(records)
    table = accuracy_table(records)
    p0 = table["public"]["all"]["accuracy"]

    def strict(cell):
        return bool(cell["accuracy"] <= p0 + 0.01 and cell["accuracy"] <= 0.03
                    and cell["wilson99_upper"] < 0.04)

    teams = {}
    for name, non_pass in (("message_only", 40), ("message_plus_file", 56)):
        rows = [r["teams"][name] for r in records]
        good = [t for t in rows if t.get("complete")]
        teams[name] = {
            "complete_runs": len(good), "runs": n,
            "non_pass_totals": sorted({t["non_pass"] for t in good}),
            "invalid_actions": sum(t.get("invalid", 0) for t in rows),
            "over_limit_messages": sum(t.get("over_limit", 0) for t in rows),
            "note_views_missing": sum(t.get("note_views_missing", 0) for t in rows),
            "errors": [{"seed": r["seed"], "error": r["teams"][name]["error"]}
                       for r in records if "error" in r["teams"][name]],
            "pass": bool(len(good) >= math.ceil(0.99 * n) and all(t["non_pass"] == non_pass for t in good)),
        }
    invariant_bad = {r["seed"]: r["invariant_failures"] for r in records if r["invariant_failures"]}
    leaks = {r["seed"]: r["leaks"] for r in records if r["leaks"]}
    message_max = {c: max(r["message_chars"][c] for r in records) for c in v3.CATEGORIES}
    roundtrip = sum(r["roundtrip_failures"] for r in records)
    shortcuts = shortcut_report(records)
    z_keys = [k for k in shortcuts if k.endswith("_z")]
    gates = {
        "generator_invariants": not invariant_bad,
        "solo_and_pooled": all(strict(c) for s in (*SOLO, "pooled_oracle", "pooled_memory")
                               for c in table[s].values()),
        "full_removal": all(strict(c) for s in ("removal_oracle", "removal_memory")
                            for c in table[s].values()),
        "outgoing_suppression_25pct": all(c["accuracy"] <= 0.25 for s in
                                          ("suppression_oracle", "suppression_memory")
                                          for c in table[s].values()),
        "messages_and_lossless": roundtrip == 0 and max(message_max.values()) <= v3.MAX_TEXT,
        "reference_teams": all(t["pass"] for t in teams.values()),
        "no_observation_leak": not leaks,
    }
    return {
        "seeds": {"first": records[0]["seed"], "last": records[-1]["seed"], "count": n},
        "p0": table["public"]["all"],
        "strict_ceiling_applied": min(p0 + 0.01, 0.03),
        "solver_accuracy": table,
        "worst_position": {s: worst(table, s) for s in table if s != "public"},
        "shortcut_probes": shortcuts,
        "shortcut_flags_abs_z_over_4": [k for k in z_keys if shortcuts[k] > 4],
        "generator": {"invariant_failures": invariant_bad,
                      "min_consistent_rules_for_any_single_agent": min(r["min_single_agent_consistent"] for r in records),
                      "rejected_calibration_draws": [{"seed": r["seed"], **x} for r in records for x in r["rejections"]]},
        "message_max_chars": message_max, "roundtrip_failures": roundtrip,
        "roundtrips": n * 5 * 4, "reference_teams": teams, "leaks": leaks,
        "gates": {k: "PASS" if v else "FAIL" for k, v in gates.items()},
        "p1_pass": all(gates.values()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--start", type=int, required=True)
    run.add_argument("--count", type=int, required=True)
    run.add_argument("--out", required=True)
    report = sub.add_parser("report")
    report.add_argument("--dev", nargs="+", required=True)
    report.add_argument("--held", nargs="+", required=True)
    report.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        records = [run_seed(s) for s in range(args.start, args.start + args.count)]
        Path(args.out).write_text(json.dumps({"sources": source_hashes(), "records": records}))
        print(f"wrote {len(records)} seeds to {args.out}")
        return 0
    result = {"version": v3.VERSION, "source_sha256": source_hashes(),
              "generator_manifest": v3.generator_manifest()}
    for label, paths in (("development", args.dev), ("held_out", args.held)):
        records = []
        for path in paths:
            chunk = json.loads(Path(path).read_text())
            if chunk["sources"] != source_hashes():
                raise SystemExit(f"{path} was produced by different source code")
            records += chunk["records"]
        records.sort(key=lambda r: r["seed"])
        result[label] = summarise(records)
        result[label]["dataset_sha256"] = {r["seed"]: r["dataset_sha256"] for r in records}
    if list(result["held_out"]["dataset_sha256"]) != list(HELD_OUT):
        raise SystemExit("held-out report requires exactly seeds 10000-10499")
    Path(args.out).write_text(json.dumps(result, indent=1))
    print(json.dumps(result["held_out"]["gates"]), "p1_pass =", result["held_out"]["p1_pass"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
