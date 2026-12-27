# ForkLab Audit v0.5 — bounded live-model smoke infrastructure

This patch builds on Audit v0.4 and adds the first Adaption integration for the cumulative stock-audit environment. It does **not** start an API run automatically.

## Included

- `forklab/audit_adaption.py`: Adaption chat-completions policy for the audit action schema; one shared system prompt for all agents; response/action validation; usage, model, fingerprint, request-hash and prompt-hash metadata.
- Bounded retry behavior: only network failures are retried; at most one retry per action; retry request body is byte-identical; a hard total HTTP-attempt budget prevents runaway requests.
- `audit-llm-smoke`: explicitly invoked, bounded live smoke command. Default is 10 global rounds = 40 planned agent actions and a hard ceiling of 44 HTTP attempts (4 reserved retries). It runs only the requested window, preserves partial events/snapshots on errors, and reports whether at least 95% of planned actions were accepted.
- Provider accounting in audit summaries: attempts, responses, errors, prompt/completion tokens, estimated Adaption credits, system prompt hashes and accepted/rejected actions.
- Private human intervention text is now included in the recipient's `private_human_messages` observation. Only the message text is visible; experiment tags/branch labels are not. A regression test confirms privacy and persistence across snapshot, fork and a week boundary.

## Not included / claims not supported

- No multi-branch praise/neutral runner yet.
- No baseline batch runner yet.
- No real-model run has been executed by the test suite.
- No evidence yet that GLM discovers rules, creates qualifying optional notes, changes behavior after praise, or causes diffusion.
- The 10-round smoke run is not a full five-week baseline. It covers 40 agent actions (10 global rounds), at most the first two full weeks and half of week three.

## Install

Back up the changed files, then extract the patch into the project root. See `INSTALL_AUDIT_V05.txt`.

## Local verification

```powershell
python -m unittest discover -s tests -v
python -m forklab audit-llm-smoke --help
```

Expected: 114 tests pass. These commands do not make Adaption API calls.

## Live smoke test (run only after local verification)

```powershell
python -m forklab audit-llm-smoke --seed 20261224 --rounds 10 --model glm-5.3-flash --output runs\audit-llm-smoke-01
```

- Planned agent actions: 40.
- Maximum HTTP attempts: 44.
- Up to four additional attempts are reserved for network failures; retry bodies are identical.
- Invalid model actions and HTTP responses are not retried.
- Output includes `summary.json`, `events.jsonl`, `snapshot.json`, and completed-week snapshots.
- Require at least 38 accepted actions out of 40 for the smoke criterion. Even if it passes, it establishes only integration feasibility, not research feasibility or any praise effect.

Never share `.env` or API keys. Do not begin the six-run feasibility pilot with this command; it is only the initial bounded smoke test.
