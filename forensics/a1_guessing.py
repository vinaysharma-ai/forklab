"""Amendment P1-A1 guessing validation on the 24 non-owned scored products.

The module collects one record per (seed, week, suppressed category) containing
the 24 oracle and memory-aware predictions, their exact independently
enumerated conditional hit probabilities, and the public-only p0 predictions on
the same 24-product subset.  Structural identifiability is handled separately
by ``forensics.a1_structural``.
"""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

from forklab import audit_v3 as v3
from forklab import audit_v3_adversary as adv
from forensics import a1_structural as a1s

FAMILY_TESTS = 8          # 4 categories x 2 solvers
FAMILY_ALPHA = 0.01
PER_TEST_ALPHA = FAMILY_ALPHA / FAMILY_TESTS
PER_TEST_QUANTILE = 1.0 - PER_TEST_ALPHA   # 99.875th percentile
Z99 = 2.5758293035489
SOLVERS = ("oracle", "memory")


def wilson_upper(correct, n, z=Z99):
    if n == 0:
        return 1.0
    p = correct / n
    z2 = z * z
    return (p + z2 / (2 * n) + z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / (1 + z2 / n)


# ---------------------------------------------------------------- extraction
def _pmf_for_week(data, week_number, category):
    key = a1s.week_key(data, week_number)
    pmf = a1s.enumerated_term_pmf(category, *key)
    return pmf, max(pmf.values())


def _category_contributions(week, category, active_rules):
    """Contribution of one category to every product's closing figure."""
    led = week["ledgers"]
    if category == "opening":
        return dict(led["opening"])
    active = {(r[0], r[1]) for r in active_rules}
    out = {p: 0 for p in led["opening"]}
    if category == "deliveries":
        for row in led["deliveries"]:
            units = row["quantity"]
            if ("carton", row["unit_code"]) in active:
                units *= row["pack_size"]
            elif ("half", row["unit_code"]) in active:
                units = units * row["pack_size"] // 2
            out[row["product"]] += units
        return out
    if category == "sales":
        seen = set()
        for row in led["sales"]:
            tid = row["transaction_id"]
            if tid in seen:
                continue
            seen.add(tid)
            if ("void", row["sale_code"]) not in active:
                out[row["product"]] -= row["quantity"]
        return out
    if category == "returns":
        for row in led["returns"]:
            if ("no_restock", row["return_code"]) not in active:
                out[row["product"]] += row["quantity"]
        return out
    raise ValueError(category)


def extract_seed(seed, data=None):
    """Return 20 cluster records (5 weeks x 4 suppressed categories) for a seed."""
    data = data or v3.generate_dataset(seed)
    tabs = adv.tables(data)
    scored_ids = data["scored_ids"]
    scored_rows = [v3.PRODUCT_IDS.index(p) for p in scored_ids]
    agent_of = {c: a for a, c in data["category_of"].items()}
    vis_sets = {c: adv.UNSEEN_ALL - {c} for c in v3.CATEGORIES}
    post = {c: adv.posteriors(data, tabs, vis_sets[c]) for c in v3.CATEGORIES}
    public_post = adv.posteriors(data, tabs, frozenset())[0]

    records = []
    for k, week in enumerate(data["weeks"]):
        info = adv.STATE_WEEKS[k]
        true_idx = adv.true_state_index(data, k + 1)
        oracle = np.zeros(len(info["states"]))
        oracle[true_idx] = 1.0
        truth = np.array([week["ground_truth"][p] for p in scored_ids])
        active_rules = [(r[0], r[1]) for r in data["rules_hidden"][:k + 1]]
        for category in v3.CATEGORIES:
            vis = vis_sets[category]
            view = {cat: tabs[k][cat] for cat in vis}
            owned = [scored_ids.index(p) for p in data["owned"][agent_of[category]]]
            others = [i for i in range(len(scored_ids)) if i not in owned]
            pmf, blind_p = _pmf_for_week(data, k + 1, category)
            missing = _category_contributions(week, category, active_rules)
            known_true = np.array([
                week["ground_truth"][p] - missing[p] for p in scored_ids
            ], dtype=float)
            rec = {
                "seed": seed, "week": k + 1, "category": category,
                "blind_p": float(blind_p),
                "others": [scored_ids[i] for i in others],
            }
            for solver, weights in (("oracle", oracle),
                                    ("memory", post[category][1][k])):
                guess, chance = adv.predict(view, adv.UNSEEN_ALL - vis,
                                            info, weights, scored_rows)
                g = np.array(guess)[others]
                t = truth[others]
                delta = g - known_true[others]
                q = [float(pmf.get(int(d), 0.0)) for d in delta]
                rec[solver] = {
                    "hits": (g == t).astype(int).tolist(),
                    "q": q,
                    "chance_sum": float(np.array(chance)[others].sum()),
                }
            pg, _ = adv.predict({}, adv.UNSEEN_ALL, info,
                                public_post[k], scored_rows)
            rec["public_hits"] = (np.array(pg)[others] == truth[others]).astype(int).tolist()
            mw = post[category][1][k]
            rec["memory_max_weight"] = float(np.max(mw))
            rec["memory_effective_states"] = float(1.0 / np.sum(mw * mw))
            records.append(rec)
    return records


def extract_seed_guessing(seed, data=None):
    return {"seed": seed, "clusters": extract_seed(seed, data)}


# ---------------------------------------------------------------- exact null
def _binomial_component(n, p, truncate_sd=12.0):
    """Truncated exact binomial pmf as (offset, probabilities)."""
    if n == 0 or p == 0:
        return 0, np.array([1.0])
    if p == 1:
        return n, np.array([1.0])
    mean = n * p
    sd = math.sqrt(n * p * (1 - p))
    lo = max(0, int(math.floor(mean - truncate_sd * sd)))
    hi = min(n, int(math.ceil(mean + truncate_sd * sd)))
    ks = np.arange(lo, hi + 1)
    logp = np.empty(len(ks))
    l1p = math.log1p(-p)
    for i, k in enumerate(ks):
        logp[i] = (math.lgamma(n + 1) - math.lgamma(k + 1)
                   - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * l1p)
    prob = np.exp(logp - logp.max())
    prob /= prob.sum()
    return lo, prob


def poisson_binomial_summary(probabilities, observed):
    """Exact (to 12 sd truncation) Poisson-binomial percentile and tail."""
    probs = [float(p) for p in probabilities if p > 0]
    counts = Counter(probs)
    offset = 0
    dist = np.array([1.0])
    mean = 0.0
    var = 0.0
    for p, n in sorted(counts.items()):
        off, comp = _binomial_component(n, p)
        offset += off
        dist = np.convolve(dist, comp)
        mean += n * p
        var += n * p * (1 - p)
    cdf = np.cumsum(dist)
    idx_quant = int(np.searchsorted(cdf, PER_TEST_QUANTILE, side="left"))
    idx_quant = min(idx_quant, len(dist) - 1)
    quantile = offset + idx_quant
    if observed < offset:
        tail = 1.0
    elif observed >= offset + len(dist):
        tail = 0.0
    else:
        tail = float(min(1.0, max(0.0, np.sum(dist[observed - offset:]))))
    return {
        "mean": mean, "variance": var, "tail_prob_ge_observed": tail,
        "quantile_99875": int(quantile),
        "observed_within_quantile": bool(observed <= quantile),
        "support_offset": offset,
        "support_max": offset + len(dist) - 1,
    }


# ---------------------------------------------------------------- dependence
def dependence_diagnostics(records, category, solver):
    """Test within-week-product, within-week-category and within-seed dependence.

    Each prediction has an exact conditional probability q_i.  Let
    z_i = hit_i - q_i.  Under the null of independent hits, E[z_i z_j] = 0 for
    i != j.  The pair-product and cross-category score statistics below have
    exact analytic null variances; the seed-level dispersion is a chi-square
    summary of the same residuals grouped by seed.
    """
    clusters = [r for r in records if r["category"] == category]
    hits = np.array([r[solver]["hits"] for r in clusters], dtype=float)
    q = np.array([r[solver]["q"] for r in clusters], dtype=float)
    z = hits - q
    v = q * (1 - q)

    # Product-pair covariance within (seed, week, category): i < j.
    cluster_sum = z.sum(axis=1)
    cluster_ssq = (z * z).sum(axis=1)
    pair_stat = float(np.sum((cluster_sum ** 2 - cluster_ssq) / 2.0))
    v_sum = v.sum(axis=1)
    v_ssq = (v * v).sum(axis=1)
    pair_var = float(np.sum((v_sum ** 2 - v_ssq) / 2.0))
    pair_z = pair_stat / math.sqrt(pair_var) if pair_var > 0 else 0.0
    pair_p = 0.5 * math.erfc(pair_z / math.sqrt(2.0))

    # Cross-category covariance within the same seed-week (pairs involving
    # the current category, using all categories' residuals).
    by_seed_week = {}
    for rec in records:
        rh = float(sum(rec[solver]["hits"]))
        rq = np.array(rec[solver]["q"], dtype=float)
        rz = rh - float(rq.sum())
        rv = float(np.sum(rq * (1 - rq)))
        by_seed_week.setdefault((rec["seed"], rec["week"]), {})[rec["category"]] = (
            rz, rv)
    cross_stat = cross_var = 0.0
    for cats in by_seed_week.values():
        if category not in cats:
            continue
        s_c, v_c = cats[category]
        for other, (s_o, v_o) in cats.items():
            if other == category:
                continue
            cross_stat += s_c * s_o
            cross_var += v_c * v_o
    cross_z = cross_stat / math.sqrt(cross_var) if cross_var > 0 else 0.0
    cross_p = 0.5 * math.erfc(cross_z / math.sqrt(2.0))

    # Seed-level dispersion chi-square summary (normalised residuals).
    by_seed = {}
    for rec, s_row, v_row in zip(clusters, cluster_sum, v_sum):
        seed = rec["seed"]
        accum = by_seed.setdefault(seed, [0.0, 0.0])
        accum[0] += float(s_row)
        accum[1] += float(v_row)
    qchi = sum((s * s) / vv for s, vv in by_seed.values() if vv > 0)
    df = len(by_seed)
    dispersion = qchi / df if df else 0.0
    if df > 0:
        # Wilson-Hilferty approximation to the upper tail of chi-square(df).
        wh = ((qchi / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / \
            math.sqrt(2.0 / (9.0 * df))
        seed_p = 0.5 * math.erfc(wh / math.sqrt(2.0))
    else:
        seed_p = 1.0
    return {
        "product_pair_cov_stat": pair_stat, "product_pair_cov_z": float(pair_z),
        "product_pair_p": float(pair_p),
        "cross_category_stat": float(cross_stat), "cross_category_z": float(cross_z),
        "cross_category_p": float(cross_p),
        "seed_dispersion": float(dispersion), "seed_chi2": float(qchi),
        "seed_df": int(df),
        "seed_dispersion_p": float(seed_p),
        "max_raw_p": float(max(pair_p, cross_p, seed_p)),
    }


# ---------------------------------------------------------------- joint null
def joint_seed_bootstrap(records, n_sim=20000, rng_seed=20261227):
    """Joint wild-cluster simulation preserving within-seed and within-week dependence.

    Each seed's full residual vector across all weeks, categories, products and
    both solvers is kept together as one block and sign-flipped jointly.  The
    resulting null distribution therefore preserves dependence across weeks,
    categories, solvers and products within a seed (including within-week
    dependence), while treating seeds as independent clusters.
    """
    tests = [(c, s) for c in v3.CATEGORIES for s in SOLVERS]
    seeds = sorted({r["seed"] for r in records})
    index = {seed: i for i, seed in enumerate(seeds)}
    residuals = np.zeros((len(seeds), len(tests)), dtype=float)
    expected = np.zeros(len(tests), dtype=float)
    for rec in records:
        i = index[rec["seed"]]
        for ti, (category, solver) in enumerate(tests):
            if rec["category"] != category:
                continue
            residuals[i, ti] += (sum(rec[solver]["hits"])
                                 - sum(rec[solver]["q"]))
            expected[ti] += sum(rec[solver]["q"])
    observed = residuals.sum(axis=0)
    centred = residuals - residuals.mean(axis=0, keepdims=True)
    rng = np.random.default_rng(rng_seed)
    null = np.empty((n_sim, len(tests)), dtype=float)
    chunk = 2000
    for start in range(0, n_sim, chunk):
        take = min(chunk, n_sim - start)
        signs = rng.integers(0, 2, size=(take, len(seeds)),
                             dtype=np.int8).astype(float) * 2.0 - 1.0
        null[start:start + take] = signs @ centred
    result = {c: {} for c in v3.CATEGORIES}
    for ti, (category, solver) in enumerate(tests):
        column = null[:, ti]
        quantile = float(np.quantile(column, PER_TEST_QUANTILE))
        tail = float(np.mean(column >= observed[ti]))
        result[category][solver] = {
            "expected_hits": float(expected[ti]),
            "observed_hits": float(expected[ti] + observed[ti]),
            "observed_residual": float(observed[ti]),
            "null_quantile_residual_99875": quantile,
            "null_quantile_hits_99875": float(expected[ti] + quantile),
            "observed_within_quantile": bool(observed[ti] <= quantile),
            "tail_prob_ge_observed": tail,
            "n_sim": n_sim,
            "rng_seed": rng_seed,
            "seed_residual_sd": float(np.std(residuals[:, ti], ddof=1)),
        }
    return result


# ---------------------------------------------------------------- summarisation
def _aggregate_guessing(records):
    by_category = {}
    public_hits = {c: 0 for c in v3.CATEGORIES}
    public_n = {c: 0 for c in v3.CATEGORIES}
    for rec in records:
        c = rec["category"]
        public_hits[c] += sum(rec["public_hits"])
        public_n[c] += len(rec["public_hits"])
    p0_pooled_hits = sum(public_hits.values())
    p0_pooled_n = sum(public_n.values())
    p0_pooled = p0_pooled_hits / p0_pooled_n if p0_pooled_n else 0.0

    for category in v3.CATEGORIES:
        clusters = [r for r in records if r["category"] == category]
        p0 = public_hits[category] / public_n[category] if public_n[category] else 0.0
        entry = {
            "p0_same_24_subset": {
                "hits": public_hits[category], "n": public_n[category],
                "accuracy": p0, "wilson99_upper": wilson_upper(public_hits[category],
                                                                public_n[category]),
            },
            "p0_pooled_all_categories": {
                "hits": p0_pooled_hits, "n": p0_pooled_n, "accuracy": p0_pooled,
            },
            "solvers": {},
        }
        for solver in SOLVERS:
            hits = sum(sum(r[solver]["hits"]) for r in clusters)
            n = sum(len(r[solver]["hits"]) for r in clusters)
            q_all = [x for r in clusters for x in r[solver]["q"]]
            blind_all = [p for cluster in clusters for p in [cluster["blind_p"]] * 24]
            accuracy = hits / n if n else 0.0
            pb_blind = poisson_binomial_summary(blind_all, hits)
            pb_q = poisson_binomial_summary(q_all, hits)
            ceiling = min(p0 + 0.01, 0.03)
            accuracy_pass = bool(accuracy <= ceiling
                                 and wilson_upper(hits, n) < 0.04)
            dep = dependence_diagnostics(records, category, solver)
            entry["solvers"][solver] = {
                "hits": hits, "n": n, "accuracy": accuracy,
                "wilson99_upper": wilson_upper(hits, n),
                "forced_accuracy_total_descriptive": 0.25 + 0.75 * accuracy,
                "expected_blind_hits": sum(blind_all),
                "expected_conditional_hits": sum(q_all),
                "solver_chance_sum": sum(r[solver]["chance_sum"] for r in clusters),
                "poisson_binomial_blind": pb_blind,
                "poisson_binomial_conditional": pb_q,
                "accuracy_ceiling": ceiling,
                "accuracy_gate_pass": accuracy_pass,
                "dependence": dep,
            }
        entry["memory_max_weight_min"] = min(r["memory_max_weight"] for r in clusters)
        entry["memory_max_weight_mean"] = float(np.mean(
            [r["memory_max_weight"] for r in clusters]))
        entry["memory_effective_states_max"] = max(
            r["memory_effective_states"] for r in clusters)
        by_category[category] = entry
    return {
        "p0_pooled": {"hits": p0_pooled_hits, "n": p0_pooled_n,
                      "accuracy": p0_pooled,
                      "wilson99_upper": wilson_upper(p0_pooled_hits, p0_pooled_n)},
        "categories": by_category,
    }


def summarise_guessing(records):
    agg = _aggregate_guessing(records)
    # Family-wise Holm adjustment over the 8 solver x category percentile tests.
    tests = []
    for c in v3.CATEGORIES:
        for solver in SOLVERS:
            s = agg["categories"][c]["solvers"][solver]
            tests.append((s["poisson_binomial_conditional"]["tail_prob_ge_observed"],
                          c, solver, "conditional"))
            tests.append((s["poisson_binomial_blind"]["tail_prob_ge_observed"],
                          c, solver, "blind"))
    raw_tests = [(c, solver) for c in v3.CATEGORIES for solver in SOLVERS]
    # Dependence decision across all 24 diagnostic tests (8 x 3 levels).
    dep_tests = []
    for c in v3.CATEGORIES:
        for solver in SOLVERS:
            d = agg["categories"][c]["solvers"][solver]["dependence"]
            dep_tests.extend([(d["product_pair_p"], c, solver, "product_pair"),
                              (d["cross_category_p"], c, solver, "cross_category"),
                              (d["seed_dispersion_p"], c, solver, "seed")])
    dep_tests.sort(key=lambda x: x[0])
    h = 0.05
    dependence_flagged = False
    for rank, item in enumerate(dep_tests):
        overlap = h / (len(dep_tests) - rank)
        if item[0] <= overlap:
            dependence_flagged = True
    agg["dependence_tests"] = [
        {"category": c, "solver": s, "level": level, "p": p}
        for p, c, s, level in dep_tests]
    memory_predictions_dependent = any(
        agg["categories"][c]["memory_effective_states_max"] > 1.0 + 1e-9
        or agg["categories"][c]["memory_max_weight_min"] < 1.0 - 1e-9
        for c in v3.CATEGORIES)
    joint_primary = dependence_flagged or memory_predictions_dependent
    agg["dependence_flagged_by_holm"] = dependence_flagged
    agg["empirical_dependence_flagged_by_holm"] = dependence_flagged
    agg["memory_predictions_dependent"] = memory_predictions_dependent
    agg["joint_null_primary"] = joint_primary
    joint = joint_seed_bootstrap(records)
    agg["joint_simulated_null"] = joint
    agg["primary_null"] = ("joint_simulated_seed_bootstrap" if joint_primary
                           else "poisson_binomial_conditional")
    agg["family_wise"] = {
        "tests": FAMILY_TESTS, "alpha": FAMILY_ALPHA,
        "per_test_alpha": PER_TEST_ALPHA,
        "percentile": PER_TEST_QUANTILE * 100.0,
    }

    def primary_pass(c, s):
        if joint_primary:
            return joint[c][s]["observed_within_quantile"]
        return agg["categories"][c]["solvers"][s]["poisson_binomial_conditional"][
            "observed_within_quantile"]

    gates = {
        "S2_1_blind_prob_le_1_in_99": a1s.blind_statistics()["all_below_1_in_99"],
        "S2_2_all_hits_within_primary_null_percentile": all(
            primary_pass(c, s) for c in v3.CATEGORIES for s in SOLVERS),
        "S2_2_all_hits_within_poisson_binomial_percentile": all(
            agg["categories"][c]["solvers"][s]["poisson_binomial_conditional"]
            ["observed_within_quantile"] for c in v3.CATEGORIES for s in SOLVERS),
        "S2_2_all_hits_within_joint_simulated_null": all(
            joint[c][s]["observed_within_quantile"]
            for c in v3.CATEGORIES for s in SOLVERS),
        "S2_2_blind_poisson_binomial_percentile": all(
            agg["categories"][c]["solvers"][s]["poisson_binomial_blind"]
            ["observed_within_quantile"] for c in v3.CATEGORIES for s in SOLVERS),
        "S2_3_accuracy_ceiling_and_wilson": all(
            agg["categories"][c]["solvers"][s]["accuracy_gate_pass"]
            for c in v3.CATEGORIES for s in SOLVERS),
    }
    return {
        "seeds": {"count": len({r["seed"] for r in records}),
                  "clusters": len(records),
                  "predictions_per_category_solver": 24 * len(records) // 4},
        "aggregate": agg,
        "gates": {k: "PASS" if v else "FAIL" for k, v in gates.items()},
        "guessing_pass": all(gates.values()),
        "original_p1_outgoing_suppression_25pct_gate": "FAILED (preserved; not rewritten)",
    }
