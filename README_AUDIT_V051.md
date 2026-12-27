# ForkLab Audit v0.5.1 — strict action diagnostics

This patch fixes the audit adapter's diagnostics after the first live smoke test stopped on a `send_message` schema mismatch.

## Changes

- Makes the JSON action contract more explicit in both the shared system prompt and per-turn instruction.
- Keeps action validation strict: malformed actions are **not** silently repaired or coerced.
- Reports exactly which keys are missing and which keys are extra for malformed `send_message` actions.
- Preserves a SHA-256 hash and a bounded (up to 4,000-character) preview of malformed model completions in the partial run's `events.jsonl`. This is diagnostic research data and can contain private ledger information; do not publish it.
- Distinguishes the valid-action rate among attempted turns from progress against all planned turns in smoke summaries. An interrupted run no longer presents a low planned-progress percentage as if it were the model's observed schema compliance rate.
- Bumps the audit runner summary version to 0.4.1.

## Why the previous run stopped

The provider returned HTTP 200, but the parsed JSON for Agent 01 did not contain exactly the three top-level fields required for `send_message`: `action`, `to`, and `text`. The previous log did not preserve the raw completion or identify missing/extra keys, so we cannot responsibly guess the exact mistake. This patch makes the next occurrence diagnosable without another paid API request.

## Install

From PowerShell:

```powershell
cd D:\Projects\forklab
Copy-Item .\forklab\audit_adaption.py .\forklab\audit_adaption.py.v05.bak -Force
Copy-Item .\forklab\audit_runner.py .\forklab\audit_runner.py.v05.bak -Force
Copy-Item .\forklab\__main__.py .\forklab\__main__.py.v05.bak -Force
Copy-Item .\tests\test_audit_adaption.py .\tests\test_audit_adaption.py.v05.bak -Force
Copy-Item .\tests\test_audit_live_runner.py .\tests\test_audit_live_runner.py.v05.bak -Force
Expand-Archive -Path "E:\Downloads\forklab_audit_v051_patch.zip" -DestinationPath "D:\Projects\forklab" -Force
```

Then run only local checks first:

```powershell
python -m unittest discover -s tests -v
python -m forklab audit-llm-smoke --help
```

Expected: 118 tests pass. These commands make no API calls.

## Next live diagnostic run

Do **not** repeat the 10-round run yet. After local tests pass, run a one-round diagnostic with a small request allowance:

```powershell
python -m forklab audit-llm-smoke --seed 20261226 --rounds 1 --model glm-5.3-flash --output runs\audit-llm-diagnostic-02 --retry-allowance 1
```

This has four planned agent turns and a hard ceiling of five HTTP attempts. It is only to verify the action-format contract, not to test agent performance or optional note creation. If it fails, share `summary.json` and `events.jsonl` privately so the bounded completion preview can tell us the precise schema issue. Do not share your `.env` or API key.
