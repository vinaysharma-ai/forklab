# ForkLab v0.8 — Live inventory adapter

This patch adds a bounded live Adaption runner for the v0.7 inventory environment.

## What it does
- Four agents use one identical system prompt; each receives only its private ledger plus currently visible messages/files/progress.
- The model can send a message, request a file, save/read a file, submit figures, or pass.
- The environment remains the authority for stateful validation and scoring.
- At most one round is run: maximum four requests, no retries.
- Successful and rejected responses preserve provider metadata and token/credit estimates where the provider returned usage.
- If a provider/action error occurs, partial `events.jsonl`, `snapshot.json`, and `summary.json` are still written.

## Install
Extract the patch into `D:\Projects\forklab` and merge/overwrite files.

## Verify without API calls
```powershell
cd D:\Projects\forklab
python -m unittest discover -s tests -v
```

## One-round live smoke test (maximum four API requests)
```powershell
python -m forklab inventory-llm-round `
  --model glm-5.3-flash `
  --seed 20261224 `
  --products 40 `
  --output runs\inventory-llm-round-01
```

This is only an integration smoke test. It does not test praise, social propagation, or causal effects. Use a new output directory for every run.


## Important terminology
`files_without_structured_request` only means no explicit `request_file` action was linked to the file. It does **not** prove the file was voluntary: an ordinary teammate message may have requested it in natural language. The pilot must manually review the preceding conversation before calling a file unrequested. The scripted demo intentionally creates files and must never be used to estimate spontaneous contribution rates.
