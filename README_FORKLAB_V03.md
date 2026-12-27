# ForkLab v0.3 — mock-first scheduling runner

This patch connects the v0.2 scheduling task to the snapshot/fork state model.
It adds a pluggable agent-policy interface and a deterministic scripted policy.

**No API calls are made. No Adaption credits are consumed.** The scripted policy
is for testing the observation/action/validation/event pipeline only; it is not
evidence about real LLM behaviour.

## Install

Extract this ZIP into the root of the existing `D:\Projects\forklab` folder and
allow the `forklab` and `tests` folders to merge. The ZIP adds:

- `forklab/runner.py`
- `tests/test_runner.py`
- a replacement `forklab/__main__.py` adding the `schedule-demo` command

## Test

```powershell
cd D:\Projects\forklab
python -m unittest discover -s tests -v
```

The expected total is 18 tests: 4 snapshot/fork tests, 9 scheduling tests, and
5 runner tests.

## Run the local scheduling demo

```powershell
python -m forklab schedule-demo --output runs\schedule-demo
```

Expected properties:

- four simulated agents, four rounds, sixteen agent turns;
- agent messages are routed to other agents' inboxes;
- ten valid shift assignments are accepted;
- the deterministic task checker reports a complete schedule with score 99.0;
- `events.jsonl`, `final_snapshot.json`, and `summary.json` are written.

The scripted policy follows a fixed plan. It does not model creativity,
spontaneous behaviour, praise effects, or LLM reasoning.
