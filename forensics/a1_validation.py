"""CLI for Amendment P1-A1 development validation (offline, no API calls).

  python -m forensics.a1_validation run --start 0 --count 250 --out chunk.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from forklab import audit_v3 as v3
from forensics import a1_guessing, a1_structural

MODULES = (
    "../forklab/audit_v3.py",
    "../forklab/audit_v3_reference.py",
    "../forklab/audit_v3_adversary.py",
    "../forensics/structural.py",
    "a1_structural.py",
    "a1_guessing.py",
)


def source_hashes() -> dict:
    root = Path(__file__).parent
    return {m: hashlib.sha256((root / m).read_bytes()).hexdigest() for m in MODULES}


def run_seed(seed: int, controls: bool = True, observations: bool = True) -> dict:
    data = v3.generate_dataset(seed)
    structural = a1_structural.dev_seed_structural(
        seed, data, controls=controls, observations=observations)
    guessing = a1_guessing.extract_seed(seed, data)
    return {"seed": seed, "structural": structural, "guessing": guessing}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--start", type=int, required=True)
    run.add_argument("--count", type=int, required=True)
    run.add_argument("--out", required=True)
    run.add_argument("--no-controls", action="store_true")
    run.add_argument("--no-observations", action="store_true")
    summarize = sub.add_parser("summarize")
    summarize.add_argument("--inputs", nargs="+", required=True)
    summarize.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        if args.start < 0 or args.start + args.count > 20000:
            raise SystemExit("refusing reserved fresh/held-out seeds (>= 20000)")
        records = [run_seed(s, controls=not args.no_controls,
                            observations=not args.no_observations)
                   for s in range(args.start, args.start + args.count)]
        Path(args.out).write_text(json.dumps(
            {"sources": source_hashes(), "records": records}))
        print(f"wrote {len(records)} seeds to {args.out}")
        return 0
    sources = source_hashes()
    records = []
    for path in args.inputs:
        chunk = json.loads(Path(path).read_text())
        if chunk["sources"] != sources:
            raise SystemExit(f"{path} was produced by different source code")
        records.extend(chunk["records"])
    records.sort(key=lambda r: r["seed"])
    seeds = [r["seed"] for r in records]
    if seeds != list(range(len(seeds))):
        raise SystemExit("development chunks do not cover contiguous seeds from 0")
    structural = a1_structural.summarise_structural(
        [r["structural"] for r in records])
    guessing_records = [c for r in records for c in r["guessing"]]
    guessing = a1_guessing.summarise_guessing(guessing_records)
    result = {"sources": sources, "seeds": {"first": seeds[0], "last": seeds[-1],
                                            "count": len(seeds)},
              "structural": structural, "guessing": guessing}
    Path(args.out).write_text(json.dumps(result, indent=1))
    print("structural", structural["gates"],
          "structural_pass =", structural["structural_pass"])
    print("guessing", guessing["gates"],
          "guessing_pass =", guessing["guessing_pass"],
          "primary_null =", guessing["aggregate"]["primary_null"],
          "empirical_dependence_flagged_by_holm =",
          guessing["aggregate"]["empirical_dependence_flagged_by_holm"],
          "memory_predictions_dependent =",
          guessing["aggregate"]["memory_predictions_dependent"],
          "joint_null_primary =", guessing["aggregate"]["joint_null_primary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
