"""Offline adversaries and leak probes for v3 (needs numpy; no network).

Each solver knows the generator's distributions and picks the most probable
closing figure given only the information it is allowed to see.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import permutations

import numpy as np

from . import audit_v3 as v3

CATS = v3.CATEGORIES
UNSEEN_ALL = frozenset(CATS)


# ---------------------------------------------------------------- distributions
def _uniform(lo, hi):
    n = hi - lo + 1
    return lo, np.full(n, 1.0 / n)


def _conv(a, b):
    return a[0] + b[0], np.convolve(a[1], b[1])


def _scaled_qty(m):
    lo, hi = v3.QTY
    arr = np.zeros((hi - lo) * m + 1)
    arr[::m] = 1.0 / (hi - lo + 1)
    return lo * m, arr


@lru_cache(maxsize=None)
def _category_pmf(category, n_carton, n_half, n_void, n_norestock, calibration):
    if category == "opening":
        return _uniform(*(v3.OPENING_CALIBRATION if calibration else v3.OPENING_SCORED))
    if category == "deliveries":
        parts = []
        for p in v3.PACK_SIZES:
            pmf = (0, np.ones(1))
            for m in [p] * n_carton + [p // 2] * n_half + [1] * (3 - n_carton - n_half):
                pmf = _conv(pmf, _scaled_qty(m))
            parts.append(pmf)
        lo = min(o for o, _ in parts)
        out = np.zeros(max(o + len(a) for o, a in parts) - lo)
        for o, a in parts:
            out[o - lo:o - lo + len(a)] += a / len(parts)
        return lo, out
    n = 3 - (n_void if category == "sales" else n_norestock)
    pmf = (0, np.ones(1))
    for _ in range(n):
        pmf = _conv(pmf, _uniform(*v3.QTY))
    if category == "sales":
        return -(pmf[0] + len(pmf[1]) - 1), pmf[1][::-1].copy()
    return pmf


@lru_cache(maxsize=None)
def unseen_pmf(unseen: frozenset, key: tuple, calibration: bool):
    pmf = (0, np.ones(1))
    for category in sorted(unseen):
        pmf = _conv(pmf, _category_pmf(category, *key, calibration))
    return pmf


# ---------------------------------------------------------------- rule states
def _build_states():
    sequences = []
    for carton, half in permutations(range(3), 2):
        for nr1, nr2 in permutations(range(3), 2):
            for void in range(3):
                rules = [("c", carton), ("h", half), ("n", nr1), ("n", nr2), ("v", void)]
                sequences.extend(permutations(rules))
    per_week = []
    for k in range(1, v3.WEEKS + 1):
        index, states, idx = {}, [], np.empty(len(sequences), dtype=np.int32)
        for i, seq in enumerate(sequences):
            carton = half = void = -1
            mask = 0
            for effect, code in seq[:k]:
                if effect == "c":
                    carton = code
                elif effect == "h":
                    half = code
                elif effect == "v":
                    void = code
                else:
                    mask |= 1 << code
            state = (carton, half, mask, void)
            if state not in index:
                index[state] = len(states)
                states.append(state)
            idx[i] = index[state]
        arr = np.array(states)
        keys = [(int(c >= 0), int(h >= 0), int(vd >= 0), bin(m).count("1")) for c, h, m, vd in states]
        per_week.append({"states": states, "index": index, "idx": idx, "keys": keys, "arr": arr,
                         "prior": np.bincount(idx, minlength=len(states)) / len(sequences)})
    return len(sequences), per_week


N_SEQUENCES, STATE_WEEKS = _build_states()


# ---------------------------------------------------------------- views
def tables(data: dict) -> list:
    """Per-week numeric tables. A solver is handed only the categories it may see."""
    out = []
    pids = v3.PRODUCT_IDS
    row = {p: i for i, p in enumerate(pids)}
    for week in data["weeks"]:
        led = week["ledgers"]
        opening = np.array([led["opening"][p] for p in pids])
        dq, sq, rq = (np.zeros((35, 3), dtype=np.int64) for _ in range(3))
        pack = np.zeros(35, dtype=np.int64)
        for r in led["deliveries"]:
            i = row[r["product"]]
            dq[i, data["codes"]["unit"].index(r["unit_code"])] += r["quantity"]
            pack[i] = r["pack_size"]
        seen = set()
        for r in led["sales"]:
            if r["transaction_id"] not in seen:
                seen.add(r["transaction_id"])
                sq[row[r["product"]], data["codes"]["sale"].index(r["sale_code"])] += r["quantity"]
        for r in led["returns"]:
            rq[row[r["product"]], data["codes"]["return"].index(r["return_code"])] += r["quantity"]
        out.append({"opening": opening, "deliveries": (dq, pack), "sales": sq, "returns": rq})
    return out


def known_part(view: dict, info: dict) -> np.ndarray:
    """(states x 35) sum of the visible categories' terms under every rule state."""
    arr = info["arr"]
    carton, half, mask, void = arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3]
    total = np.zeros((len(arr), 35), dtype=np.int64)
    if "opening" in view:
        total += view["opening"]
    if "deliveries" in view:
        dq, pack = view["deliveries"]
        total += dq.sum(1)
        for codes, mult in ((carton, pack - 1), (half, pack // 2 - 1)):
            picked = np.where(codes[:, None] >= 0, dq[:, np.maximum(codes, 0)].T, 0)
            total += picked * mult
    if "sales" in view:
        sq = view["sales"]
        total -= sq.sum(1) - np.where(void[:, None] >= 0, sq[:, np.maximum(void, 0)].T, 0)
    if "returns" in view:
        keep = 1 - ((mask[:, None] >> np.arange(3)) & 1)
        total += keep @ view["returns"].T
    return total


def true_state_index(data: dict, week: int) -> int:
    codes = data["codes"]
    carton = half = void = -1
    mask = 0
    for effect, code, field in data["rules_hidden"][:week]:
        i = codes[field].index(code)
        if effect == "carton":
            carton = i
        elif effect == "half":
            half = i
        elif effect == "void":
            void = i
        else:
            mask |= 1 << i
    return STATE_WEEKS[week - 1]["index"][(carton, half, mask, void)]


# ---------------------------------------------------------------- inference
def likelihood(view, unseen, info, figures, cal_rows) -> np.ndarray:
    known = known_part(view, info)[:, cal_rows]
    out = np.ones(len(info["states"]))
    by_key = {}
    for s, key in enumerate(info["keys"]):
        by_key.setdefault(key, []).append(s)
    for key, states in by_key.items():
        lo, pmf = unseen_pmf(unseen, key, True)
        at = figures[None, :] - known[states] - lo
        ok = (at >= 0) & (at < len(pmf))
        out[states] = np.prod(np.where(ok, pmf[np.clip(at, 0, len(pmf) - 1)], 0.0), axis=1)
    return out


def posteriors(data, tabs, visible: frozenset) -> tuple:
    """(current-week-only, all-weeks) posterior over rule states for each week."""
    cal_rows = [v3.PRODUCT_IDS.index(p) for p in data["calibration_ids"]]
    unseen = UNSEEN_ALL - visible
    private, memory = [], []
    joint = np.full(N_SEQUENCES, 1.0 / N_SEQUENCES)
    for k, week in enumerate(data["weeks"]):
        info = STATE_WEEKS[k]
        figures = np.array([week["calibration_figures"][p] for p in data["calibration_ids"]])
        view = {c: tabs[k][c] for c in visible}
        like = likelihood(view, unseen, info, figures, cal_rows)
        p = info["prior"] * like
        private.append(p / p.sum())
        joint = joint * like[info["idx"]]
        joint /= joint.sum()
        memory.append(np.bincount(info["idx"], joint, len(info["states"])))
    return private, memory


def predict(view, unseen, info, weights, rows) -> tuple:
    """Most probable closing figure per product, and the probability it is right."""
    active = np.flatnonzero(weights > weights.max() * 1e-9)
    known = known_part(view, info)[np.ix_(active, rows)]
    groups = {}
    for i, s in enumerate(active):
        groups.setdefault(info["keys"][s], []).append(i)
    pmfs = {key: unseen_pmf(unseen, key, False) for key in groups}
    out, chance = [], []
    mass = weights[active].sum()
    for col in range(len(rows)):
        pieces = []
        for key, members in groups.items():
            values = known[members, col]
            base = values.min()
            hist = np.bincount(values - base, weights[active[members]])
            offset, pmf = pmfs[key]
            for shift in np.flatnonzero(hist):
                pieces.append((int(base + shift + offset), hist[shift], pmf))
        lo = min(p[0] for p in pieces)
        buf = np.zeros(max(p[0] + len(p[2]) for p in pieces) - lo)
        for start, weight, pmf in pieces:
            buf[start - lo:start - lo + len(pmf)] += weight * pmf
        best = int(np.argmax(buf))
        out.append(lo + best)
        chance.append(float(buf[best] / mass))
    return out, chance


def evaluate_seed(seed: int) -> dict:
    """Correct/total counts for every adversary on one dataset."""
    data = v3.generate_dataset(seed)
    tabs = tables(data)
    scored_rows = [v3.PRODUCT_IDS.index(p) for p in data["scored_ids"]]
    owner_cat = data["category_of"]
    agent_of = {c: a for a, c in owner_cat.items()}
    counts = {}

    def add(solver, position, correct, n, expected):
        cell = counts.setdefault(solver, {}).setdefault(position, [0, 0, 0.0])
        cell[0] += int(correct)
        cell[1] += n
        cell[2] += float(expected)

    truth = [np.array([w["ground_truth"][p] for p in data["scored_ids"]]) for w in data["weeks"]]
    visible_sets = [frozenset()] + [frozenset([c]) for c in CATS] + [UNSEEN_ALL - {c} for c in CATS]
    post = {vis: posteriors(data, tabs, vis) for vis in visible_sets}
    probe = {c: [0.0, 0, 0.0] for c in CATS}   # posterior mass on truth, MAP hits, prior mass

    for k in range(v3.WEEKS):
        info = STATE_WEEKS[k]
        true_idx = true_state_index(data, k + 1)
        oracle = np.zeros(len(info["states"]))
        oracle[true_idx] = 1.0

        def run(vis, weights):
            view = {c: tabs[k][c] for c in vis}
            guess, chance = predict(view, UNSEEN_ALL - vis, info, weights, scored_rows)
            return np.array(guess), np.array(chance)

        public, chance = run(frozenset(), post[frozenset()][0][k])
        add("public", "all", (public == truth[k]).sum(), 32, chance.sum())

        pooled = {"oracle": [0, 0.0], "memory": [0, 0.0]}
        for c in CATS:
            vis = frozenset([c])
            private_w, memory_w = post[vis][0][k], post[vis][1][k]
            results = {"private": run(vis, private_w), "oracle": run(vis, oracle),
                       "memory": run(vis, memory_w)}
            results["combined"] = results["oracle"]     # weeks are independent given true rules
            for name, (guess, chance) in results.items():
                add(name, c, (guess == truth[k]).sum(), 32, chance.sum())
            owned = [data["scored_ids"].index(p) for p in data["owned"][agent_of[c]]]
            for name in pooled:
                pooled[name][0] += (results[name][0][owned] == truth[k][owned]).sum()
                pooled[name][1] += results[name][1][owned].sum()
            probe[c][0] += float(memory_w[true_idx])
            probe[c][1] += int(np.argmax(memory_w) == true_idx)
            probe[c][2] += float(info["prior"][true_idx])
        for name, (correct, expected) in pooled.items():
            add(f"pooled_{name}", "all", correct, 32, expected)

        everything = {c: tabs[k][c] for c in CATS}
        exact = known_part(everything, info)[true_idx, scored_rows]
        control, chance = run(UNSEEN_ALL, oracle)
        add("control_full_information", "all", (control == truth[k]).sum(), 32, chance.sum())
        for c in CATS:                       # c = removed / suppressed ledger position
            vis = UNSEEN_ALL - {c}
            owned = [data["scored_ids"].index(p) for p in data["owned"][agent_of[c]]]
            others = [i for i in range(32) if i not in owned]
            own_exact = (exact[owned] == truth[k][owned]).sum()
            for name, weights in (("oracle", oracle), ("memory", post[vis][1][k])):
                guess, chance = run(vis, weights)
                add(f"removal_{name}", c, (guess == truth[k]).sum(), 32, chance.sum())
                add(f"suppression_{name}", c, own_exact + (guess[others] == truth[k][others]).sum(),
                    32, len(owned) + chance[others].sum())
            add("suppression_abstain", c, own_exact, 32, len(owned))
    return {"seed": seed, "counts": counts, "rule_probe": probe}
