# ForkLab v0.6.1 patch

This patch fixes a live-run structured-action mismatch discovered during the first multi-agent Adaption run.

## What changed

- A `message` action may include a `sender` field only when it exactly matches the current agent ID. The adapter strips it before returning the action; the runner remains the source of sender identity.
- A model response that arrives but fails action validation retains its HTTP metadata and token usage on the error event. Summary accounting includes those rejected-but-received responses, because they may still be billable.
- The shared system prompt explicitly tells agents not to provide `sender` themselves.
- Adds regression tests for matching sender normalization, sender impersonation rejection and failed-response usage accounting.
- Runner summary version is now `0.3.1`.

## Install

From PowerShell, first back up the project:

```powershell
Copy-Item "D:\Projectsorklab" "D:\Projectsorklab-backup-v061" -Recurse
```

Then extract this ZIP into `D:\Projectsorklab`, allowing files to be overwritten.

## Verify (no API calls)

```powershell
cd D:\Projectsorklab
python -m unittest discover -s tests -v
```

Expected: 33 tests pass.

## Next live check

Only after tests pass, run one round (maximum four requests) using a fresh output folder:

```powershell
python -m forklab llm-round `
  --model glm-5.3-flash `
  --output runsdaption-round-02
```

Do not reuse the previous `runsdaption-run-02` folder. It contains the preserved failed run.

This patch does not run any live requests during tests.
