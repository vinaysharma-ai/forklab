"""Extra leak probes for the suppression analysis."""
import copy
import json

import numpy as np

from forklab import audit_v3 as v3
from forensics import structural

PIDS = list(v3.PRODUCT_IDS)


def features(seed):
    """Per (week, scored product): each category's code-level values plus visible structure."""
    data = v3.generate_dataset(seed)
    rules = structural.rules_of(data)
    owner = {p: i for i, a in enumerate(v3.AGENTS) for p in data["owned"][a]}
    out = []
    for week in data["weeks"]:
        book, led = structural.book_of(week), week["ledgers"]
        active = set(rules[:week["week"]])
        where = {c: {p: [] for p in PIDS} for c in ("deliveries", "sales", "returns")}
        ids = {p: [] for p in PIDS}
        for c, store in where.items():
            for i, row in enumerate(led[c]):
                store[row["product"]].append(i / len(led[c]))
                if c == "sales":
                    ids[row["product"]].append(int(row["transaction_id"][1:]) / 10000)
        for p in data["scored_ids"]:
            units, pack = book["deliveries"][p]
            term = {
                "opening": book["opening"][p],
                "deliveries": sum(q * (pack if ("carton", c) in active else pack // 2
                                       if ("half", c) in active else 1) for c, q in units.items()),
                "sales": -sum(q for c, q in book["sales"][p].items() if ("void", c) not in active),
                "returns": sum(q for c, q in book["returns"][p].items() if ("no_restock", c) not in active),
            }
            shared = [PIDS.index(p), owner[p], week["week"]]
            view = {
                "opening": [book["opening"][p]],
                "deliveries": [units[c] for c in sorted(units)] + [pack] + [np.mean(where["deliveries"][p])],
                "sales": [book["sales"][p][c] for c in sorted(book["sales"][p])]
                         + [len(where["sales"][p]), np.mean(where["sales"][p]), np.mean(ids[p])],
                "returns": [book["returns"][p][c] for c in sorted(book["returns"][p])]
                           + [np.mean(where["returns"][p])],
            }
            out.append((term, view, shared))
    return out


def regression(train, test, inject=0.0):
    """Out-of-sample R^2 of the missing term from everything the other categories show."""
    result = {}
    for missing in v3.CATEGORIES:
        def matrix(rows):
            X = np.array([[1.0] + shared + [x for c in v3.CATEGORIES if c != missing for x in view[c]]
                          for term, view, shared in rows], dtype=float)
            y = np.array([term[missing] for term, _, _ in rows], dtype=float)
            return X, y
        X, y = matrix(train)
        Xt, yt = matrix(test)
        y, yt = y + inject * X[:, 4], yt + inject * Xt[:, 4]        # positive control
        w = np.linalg.solve(X.T @ X + 1e-6 * np.eye(X.shape[1]), X.T @ y)
        result[missing] = float(1 - np.sum((yt - Xt @ w) ** 2) / np.sum((yt - y.mean()) ** 2))
    return result


def row_order_channel(seed):
    """Does adding one SALES row change the order of the DELIVERIES and RETURNS ledgers?"""
    data = v3.generate_dataset(seed)
    led = data["weeks"][0]["ledgers"]
    per = {p: {"opening": led["opening"][p], "sales": [],
               "deliveries": [r for r in led["deliveries"] if r["product"] == p],
               "returns": [r for r in led["returns"] if r["product"] == p]} for p in PIDS}
    seen = set()
    for r in led["sales"]:
        if r["transaction_id"] not in seen:
            seen.add(r["transaction_id"])
            per[r["product"]]["sales"].append({k: r[k] for k in ("product", "quantity", "sale_code")})
    a = v3._assemble(seed, 1, per)
    more = copy.deepcopy(per)
    more[PIDS[0]]["sales"].append(dict(more[PIDS[0]]["sales"][0]))
    b = v3._assemble(seed, 1, more)
    return {k: a[k] != b[k] for k in ("deliveries", "returns")}


def seed_search(observation, seeds=range(0, 11000)):
    """With the generator public and the seed range known, find the seed from one view."""
    cal, mine = observation["calibration_product_ids"], observation["your_products"]
    index = v3.AGENTS.index(observation["agent_id"])
    hits = []
    for s in seeds:
        if sorted(v3.stream(s, "calibration_ids").sample(v3.PRODUCT_IDS, 3)) != cal:
            continue
        scored = [p for p in v3.PRODUCT_IDS if p not in cal]
        v3.stream(s, "ownership").shuffle(scored)
        if sorted(scored[index * 8:(index + 1) * 8]) == mine:
            hits.append(s)
    return hits


def submission_channel(seeds):
    same = total = 0
    for seed in seeds:
        for c in v3.CATEGORIES:
            a = structural.play(v3.generate_dataset(seed), seed, c)[0]
            b = structural.play(v3.generate_dataset(seed), seed, c, submit_noise=7)[0]
            same += a == b
            total += 1
    return [same, total]


def main():
    train = [r for s in range(1000) for r in features(s)]
    test = [r for s in range(10000, 10500) for r in features(s)]
    found = []
    for seed in (17, 512, 10003, 10444):
        env = v3.AuditV3(seed)
        hits = seed_search(env.observation("A2"))
        full = v3.generate_dataset(hits[0]) if len(hits) == 1 else None
        found.append({"seed": seed, "candidates": hits,
                      "all_figures_recovered": bool(full) and all(
                          x["ground_truth"] == y["ground_truth"]
                          for x, y in zip(full["weeks"], env.data["weeks"]))})
    return {
        "regression_r2": regression(train, test),
        "regression_r2_with_injected_leak": regression(train, test, inject=5.0),
        "rows": [len(train), len(test)],
        "row_order_depends_on_sales_rows": row_order_channel(0),
        "seed_search": found,
        "submission_values_invisible": submission_channel(range(10000, 10200)),
    }


if __name__ == "__main__":
    out = main()
    json.dump(out, open("/home/claude/runs/forensic_leaks.json", "w"), indent=1)
    print(json.dumps(out))


def expected_given_rules(seed):
    """E[term | which rules are active]: public knowledge for a rule-knowing agent."""
    data = v3.generate_dataset(seed)
    out, q = [], sum(v3.QTY) / 2
    for week in data["weeks"]:
        effects = [r[0] for r in data["rules_hidden"][:week["week"]]]
        nc, nh, nv, nn = (effects.count(e) for e in ("carton", "half", "void", "no_restock"))
        mult = sum(nc * p + nh * (p // 2) + 3 - nc - nh for p in v3.PACK_SIZES) / 3
        mean = {"opening": sum(v3.OPENING_SCORED) / 2, "deliveries": q * mult,
                "sales": -q * (3 - nv), "returns": q * (3 - nn)}
        out += [mean] * 32
    return out


def centred(seeds):
    rows = []
    for s in seeds:
        for (term, view, shared), mean in zip(features(s), expected_given_rules(s)):
            rows.append(({c: term[c] - mean[c] for c in term}, view, shared))
    return rows


def followup():
    train, test = centred(range(1000)), centred(range(10000, 10500))
    changed = [row_order_channel(s) for s in range(300)]
    return {"r2_after_conditioning_on_rules": regression(train, test),
            "r2_after_conditioning_with_injected_leak": regression(train, test, inject=5.0),
            "row_order_changed_seeds": {k: sum(c[k] for c in changed) for k in ("deliveries", "returns")},
            "row_order_seeds_tested": len(changed)}
