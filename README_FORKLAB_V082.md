# ForkLab v0.8.2 — bounded multi-round live inventory pilot

This patch adds `inventory-llm-run`, a separate live Adaption command that continues
the same four-agent inventory team through two or three sequential rounds. The
existing `inventory-llm-round` remains a one-round smoke test.

## Safety limits

- `--rounds` is restricted to 2 or 3; default is 3.
- Maximum planned inference requests: 12 (four agents × three rounds).
- No automatic retries. A provider or runner error preserves the partial trace.
- Existing non-empty output directories are never overwritten.
- The run summary records requested rounds, request upper bound, token usage,
  estimated credits, evaluation, and a warning that this is a feasibility pilot.

## Run

From `D:\Projects\forklab` in PowerShell:

```powershell
python -m forklab inventory-llm-run --rounds 3 --model glm-5.3-flash --seed 20261224 --products 40 --output runs\inventory-llm-run-01
```

This can use up to 12 Adaption requests. To use a smaller bounded run, set
`--rounds 2` (up to 8 requests). Do not run it repeatedly just to seek a desired
behavioural result. Inspect `summary.json` and `events.jsonl` before deciding what
to do next.

The agents remain sequential in the same seeded turn order each round. This is a
plumbing/feasibility pilot, not an intervention experiment or causal result.
