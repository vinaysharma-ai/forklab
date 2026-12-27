# ForkLab cumulative stock-audit v0.2

This release adds a calibration-timing correction, distributed calibration-inference checks, and an offline known-rules message-only solver benchmark.

## Important timing correction

The previous v0.1/v0.1.1 timing revealed a week's calibration only after that week's score was locked, even though the new hidden rule already affected that week's records. Agents therefore could not know the new rule while solving that same week.

In v0.2:

- Week 1's three-product calibration is visible before the first agent action.
- At the end of week N, the score for week N is locked and the calibration for week N+1 is revealed before week N+1 actions begin.
- Each agent sees the three correct calibration figures and only its own ledger rows for those products. The four agents collectively hold the four-ledger evidence needed to infer the new rule.
- Past calibrations and each agent's own calibration rows remain available in later observations.
- Previous v0.1.0/v0.1.1 snapshot states receive safe defaults and a current-week calibration when loaded.

This is an intentional clarification of the experimental design: the calibration reveals the new rule before the week in which that rule must be used.

## New offline components

### 1. Distributed calibration inference

`forklab/audit_solver.py` includes `infer_new_rule_from_observations`. It pools only the four agent observations—one private ledger excerpt per agent—and tests candidate code meanings against the revealed calibration figures.

Regression tests verify that all five rules can be uniquely recovered from the distributed evidence across 30 seeds. A separate extended development check was also run across 100 seeds (500 week-level inferences).

`encode_calibration_evidence_message` checks that each agent's three-product evidence can be serialized within the 400-character message limit. It is a serialization test, not a behavioural policy.

### 2. Known-rules message-only solver

The command `audit-solve-demo` runs a deterministic scripted team. The policy receives the hidden rule mapping from the test harness, computes its own ledger contribution, and shares one compact <=400-character message per agent. It then submits batches of no more than eight product figures per action.

For the reference seed, the solver:

- submitted all 40 products correctly in all five weeks;
- completed the full set of submissions by the ninth individual agent turn in each week (threshold: 11 of 16);
- used 20 public messages across five weeks;
- created zero files and read zero files;
- incurred zero action rejections and zero overwrites.

This is an **oracle benchmark**. It proves that the environment's message and submission mechanics permit a correct solution when the rules are already known. It does not prove that an LLM can infer rules, that optional files will occur, or anything about praise or social behaviour.

## Validation performed

- Full existing test suite: 83 tests passed.
- Calibration rule inference from distributed observations: 30 seeds x 5 weeks in regression tests.
- Extended development check: 100 seeds x 5 weeks = 500 known-rule solves and 500 calibration inferences passed.
- All encoded ledger-contribution messages stayed within 400 characters over 100 seeds x 5 weeks x 4 agents.
- Calibration evidence messages stayed within 400 characters in regression tests.
- No Adaption calls were made.

These checks do not replace a future real-model feasibility pilot.

## Install

From `D:\Projects\forklab`, back up the four replaced Python files and extract `forklab_audit_v02_patch.zip` into the project root.

Then run:

```powershell
python -m unittest discover -s tests -v
python -m forklab audit-solve-demo --seed 20261224 --output runs\audit-solve-demo-v02
```

Both commands are local and make no API calls. The output directory must not already contain files.

## Still not implemented

- An Adaption policy for the new audit environment.
- Natural voluntary-file qualification and the two-coder workflow.
- Audit-specific intervention forking with praise, neutral acknowledgement, and neutral-noise branches.
- A full multi-agent LLM pilot.
- Preregistration, power analysis, or causal claims.

Do not run live Adaption experiments yet.
