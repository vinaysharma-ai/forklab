# ForkLab v0.2 patch — deterministic scheduling task

This patch adds a deterministic, zero-API scheduling task environment and tests.
It does not change the existing snapshot/fork engine.

## Install

Extract the ZIP into the root of your existing `D:\Projects\forklab` folder.
Allow the `forklab` and `tests` folders to merge. The ZIP only adds:

- `forklab/scheduling.py`
- `tests/test_scheduling.py`

## Test

```powershell
cd D:\Projects\forklab
python -m unittest discover -s tests -v
```

The existing four snapshot/fork tests plus eight scheduling tests should pass.

## What this adds

- 5-day, 2-shift schedule with 5 workers
- deterministic availability, no-double-booking and weekly-shift constraints
- a deterministic progress/fairness/preference scorer
- validated `assign`, `message`, and `pass` action envelopes
- schedule restoration that revalidates every assignment

No API calls are made. No model behaviour is measured. The environment is a
technical foundation for later model-agent turns, not a validated experiment.
