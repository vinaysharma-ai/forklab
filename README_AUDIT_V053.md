# ForkLab cumulative stock-audit live adapter v0.5.3

This is a patch for an existing ForkLab installation that already has the v0.5.2 audit adapter installed.

## Why this patch exists

The v0.5.2 live diagnostic showed that function calling was being used correctly, but GLM-5.3-Flash returned `finish_reason: "length"` at the 700-token completion limit. The partial tool arguments contained only `{"to":"all"}`, so the action could not be accepted.

## Changes

- Raises the default `max_completion_tokens` from 700 to 1,400.
- Tightens message guidance to target 200 characters and avoid dumping ledger rows.
- Reports a clear completion-limit truncation diagnosis when the provider ends a function call with `finish_reason: "length"`.
- Bumps the audit runner version marker to 0.4.3.
- Preserves the hard HTTP request budget and does not retry malformed/incomplete model actions.

## Installation

Back up and replace only the three included files in the existing `D:\Projects\forklab` folder. From PowerShell:

```powershell
cd D:\Projects\forklab
Copy-Item .\forklab\audit_adaption.py .\forklab\audit_adaption.py.v052.bak -Force
Copy-Item .\forklab\audit_runner.py .\forklab\audit_runner.py.v052.bak -Force
Copy-Item .\tests\test_audit_adaption.py .\tests\test_audit_adaption.py.v052.bak -Force
Expand-Archive -Path "E:\Downloads\forklab_audit_v053_patch.zip" -DestinationPath "D:\Projects\forklab" -Force
python -m unittest discover -s tests -v
```

Expected: 121 tests pass. The tests are offline and do not use Adaption credits.

## Bounded live diagnostic

Only after all tests pass, run one round with no network retries:

```powershell
python -m forklab audit-llm-smoke --seed 20261228 --rounds 1 --model glm-5.3-flash --output runs\audit-llm-diagnostic-04 --retry-allowance 0
```

This permits at most four HTTP attempts (one per agent) and is only an action-contract smoke test. It is not a research baseline, not a full five-week run, and not evidence about optional file creation or the praise hypothesis. Because the completion allowance is larger, a call that reaches the cap could consume more credits; inspect the `estimated_adaption_credits` field afterwards.

Share only `summary.json` and `events.jsonl` for debugging. Do not share `.env` or API keys. Event logs may include private ledger rows; keep them private.
