"""Split archived P1 suppression counts into the 8 own and 24 other products."""
import glob
import json
import math

from forklab import audit_v3 as v3


def load(pattern):
    rows = []
    for path in sorted(glob.glob(pattern)):
        rows += json.load(open(path))
    return rows


def main(archive="/home/claude/archive", fx="/home/claude/runs"):
    out = {}
    for split, records_glob, fx_glob in (("held_out", "held*.json", "fx_h*.json"),
                                         ("development", "dev*.json", "fx_d*.json")):
        records = []
        for path in sorted(glob.glob(f"{archive}/{records_glob}")):
            records += json.load(open(path))["records"]
        checks = load(f"{fx}/{fx_glob}")
        block = {"checks": len(checks),
                 "identical_observations": sum(c["observations_identical"] for c in checks),
                 "witnessed_products": sum(c["witnessed"] for c in checks),
                 "required_witnesses": sum(c["needed"] for c in checks),
                 "witness_in_range": sum(c["witness_in_range"] for c in checks),
                 "calibration_unchanged": sum(c["calibration_unchanged"] for c in checks),
                 "own_derived_from_observations": [sum(c["own_right"] for c in checks),
                                                   sum(c["own_total"] for c in checks)],
                 "min_values_of_missing_term": min(min(c["values"]) for c in checks),
                 "categories": {}}
        for cat in v3.CATEGORIES:
            mine = [c for c in checks if c["category"] == cat]
            blind = sum(24 * p for c in mine for p in c["p"]) / (len(mine) * 120)
            entry = {"enumerated_blind_probability": blind,
                     "max_weekly_probability": max(max(c["p"]) for c in mine)}
            for solver in ("oracle", "memory"):
                hits = n = 0
                own = own_n = 0
                pred = var = 0.0
                for r in records:
                    s = r["counts"][f"suppression_{solver}"][cat]
                    a = r["counts"]["suppression_abstain"][cat]
                    own += a[0]
                    own_n += a[2]
                    hits += s[0] - a[0]
                    n += s[1] * 3 // 4
                    e = s[2] - a[2]
                    pred += e
                    var += e * (1 - e / 120)
                entry[solver] = {"own8": own / own_n, "other24": hits / n,
                                 "other24_hits": hits, "other24_n": n,
                                 "solver_predicted": pred / n, "z": (hits - pred) / math.sqrt(var),
                                 "total": 0.25 + 0.75 * hits / n}
            block["categories"][cat] = entry
        out[split] = block
    return out


if __name__ == "__main__":
    json.dump(main(), open("/home/claude/runs/forensic_summary.json", "w"), indent=1)
