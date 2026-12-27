# ForkLab Audit — No-Communication Baseline Check

This patch adds a deterministic, offline adversarial baseline for the v0.6.0
product-portfolio stock-audit environment. It does **not** change the task,
agent prompts, intervention, artifact gates, or generated datasets.

## Why this exists

Before using a multi-agent task to study social influence, test whether the task
can be solved without any inter-agent communication. In this v0.6.0 probe,
each of four isolated solvers receives only its own ten products' four ledger
categories. No calibration answers, messages, files, shared rule history,
other portfolios, or hidden rule map are passed to the solver.

The Week-1 solver multiplies delivery quantity by the visible `pack_size` when
`pack_size > 1`, deduplicates repeated transaction IDs, and counts Week-1
returns. In the v0.6.0 generator, each-unit rows always have `pack_size=1`,
while carton rows have `pack_size` 6, 12, or 24. This makes the hidden
carton-code mapping unnecessary to infer.

## Run it

```powershell
cd D:\Projects\forklab
python -m forklab audit-solo-check --seeds 500 --start-seed 0 --max-accuracy 0.40 --output runs\audit-solo-check-v060
```

The command makes **zero API calls** and writes:

- `runs\audit-solo-check-v060\summary.json`

A completed diagnostic can report `teamwork_necessity_gate.status: FAIL`.
That is an expected diagnostic outcome when the environment permits a strong
no-communication baseline; the command itself still completed successfully.

## Reproduced v0.6.0 result

Across seeds 0–499:

- Mean Week-1 exact accuracy: 100% (40/40)
- Minimum and maximum per-seed accuracy: 100%
- Each agent's mean accuracy on its own ten products: 10/10
- Messages, files, calibration answers, shared history and hidden rules passed
to solver: none
- Teamwork-necessity gate (maximum allowed accuracy 40%): **FAIL**

This is a scripted analytical baseline, not evidence about LLM behaviour and
not proof against every possible solver. It demonstrates that the current
visible data design does not require teamwork for Week 1.

## Files changed

- `forklab/audit_solo.py` — isolated solver and 500-seed diagnostic.
- `forklab/__main__.py` — `audit-solo-check` CLI command.
- `tests/test_audit_solo.py` — tests that reproduce and preserve the finding.

No environment behavior or artifact-screening criteria are modified.
