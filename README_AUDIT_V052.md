# ForkLab Audit v0.5.2 — schema-constrained function actions

This patch replaces plain JSON-object action generation with required function-tool calls for the five audit actions. The previous v0.5.1 smoke test showed that GLM-5.3 Flash could return valid JSON with the correct action keys but exceed the environment's 400-character message limit.

## Changes

- Uses Adaption Chat Completions function tools, with one tool for each action: send message, save file, read file, submit, and pass.
- Sets `tool_choice` to `required` and disables parallel tool calls so each model turn must produce exactly one action.
- Encodes message (400), file-title (60), and file-text (400) limits in the function parameter schemas, and preserves strict application-side validation.
- Asks agents to target 300 characters for messages to leave a safety margin.
- Parses tool calls from `choices[0].message.tool_calls`; it does not silently truncate, rewrite, or retry invalid actions.
- Keeps network retries byte-identical and bounded by the existing request budget.
- Bumps the audit runner summary version to 0.4.2.

Adaption documents support function tools and the `required` tool-choice value. GLM-5.3-Flash is listed as supporting function calling. The live diagnostic is still necessary to verify the exact Adaption-to-GLM deployment behavior in this account/model route.

## Install

From PowerShell:

```powershell
cd D:\Projects\forklab
Copy-Item .\forklab\audit_adaption.py .\forklab\audit_adaption.py.v051.bak -Force
Copy-Item .\forklab\audit_runner.py .\forklab\audit_runner.py.v051.bak -Force
Copy-Item .\tests\test_audit_adaption.py .\tests\test_audit_adaption.py.v051.bak -Force
Expand-Archive -Path "E:\Downloads\forklab_audit_v052_patch.zip" -DestinationPath "D:\Projects\forklab" -Force
```

Then run local checks:

```powershell
python -m unittest discover -s tests -v
python -m forklab audit-llm-smoke --help
```

Expected: 120 tests pass. These commands make no API calls.

## Bounded live diagnostic

Only after the local tests pass, run one team round with no retry reserve:

```powershell
python -m forklab audit-llm-smoke --seed 20261227 --rounds 1 --model glm-5.3-flash --output runs\audit-llm-diagnostic-03 --retry-allowance 0
```

This allows exactly four HTTP attempts (one per agent turn). It tests the function-calling contract only; it is not a baseline run or research evidence. If it fails, preserve and inspect `summary.json` and `events.jsonl`; do not rerun until the failure is understood.

Do not share `.env` or API keys. Diagnostic previews can contain private ledger information and should remain private.
