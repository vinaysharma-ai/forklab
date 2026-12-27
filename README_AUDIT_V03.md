# ForkLab Audit v0.3

## What changed

v0.3 adds an offline, message-driven reference team that does **not** receive the hidden rule map. It also rotates the first-player opportunity across week boundaries, not only within each week's four rounds.

The policy operates as follows each week:

1. Each of the four agents sends a compact `HIST1` message containing only its own calibration observations and the correct figures revealed by the environment.
2. After all four messages arrive, the first agent in the next round infers the five cumulative rule mappings from the four agents' distributed evidence and broadcasts the inferred mappings with its current ledger contribution in a `RUL1` message.
3. The other three agents publish their current ledger contribution in `AUD1` messages.
4. The four agents submit their first 8-product batches. One agent submits the final 8-product batch on its next turn.

The reference protocol completes each week by individual turn 13 (within the 16 available turns), with 40/40 correct figures, zero file reads, zero files created, zero rejected actions, and zero overwrites in the tested seeds. This is a transparent protocol benchmark, not a model-behaviour result.

## Important limitation: the 11-turn target

The earlier design target was 40/40 within 11 of 16 turns. The non-oracle reference protocol currently completes by turn **13**, not 11. It requires four calibration-history messages, four ledger-contribution messages, and five submission actions. We have updated the offline development acceptance check to require completion by turn 13 so the team can be validated under the current communication rules before any live experiment. This change must be documented before the feasibility pilot is preregistered; do not silently represent it as meeting the original 11-turn target.

The separate v0.2 oracle solver (which is given the hidden mappings) still completes by turn 9. Do not use that as evidence that agents can infer rules.

## What this does prove

- The five rule mappings can be recovered from the four agents' calibration evidence when exchanged as public messages.
- The reference protocol uses the actual message window and 400-character message cap.
- The team can reconstruct the weekly figures using messages only, without persistent files.
- The task's submissions, weekly scoring, turn limits, and snapshots work together across five weeks.
- The first-player opportunity is rotated across weeks.

## What this does not prove

- It is not an LLM run.
- It does not establish that an LLM will infer rules reliably.
- It does not show that agents spontaneously save optional notes.
- It provides no evidence about praise, creator response, team diffusion, or causal effects.

## Run it

```powershell
python -m unittest discover -s tests -v
python -m forklab audit-infer-demo --seed 20261224 --output runs\audit-infer-demo-v03
```

Both commands are local and make **zero Adaption API calls**. The output directory must not already contain files; choose a new output path for each run.

## Files changed in this patch

- `forklab/audit.py`
- `forklab/audit_solver.py`
- `forklab/audit_runner.py`
- `forklab/__main__.py`
- `tests/test_audit.py`
- `tests/test_audit_solver.py`

## Research status

The next scientific gate is not more mock runs. It is an independent review of the environment and an LLM smoke test after a real audit adapter, note qualification, intervention/fork handling, retry policy, and branch-equivalence checks have been implemented and all offline tests pass. No Adaption calls are made by this patch.
