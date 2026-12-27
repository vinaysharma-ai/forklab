# ForkLab v0.5 — bounded live Adaption round

This patch adds a bounded live-model command to the existing ForkLab prototype.
It does **not** run a research experiment and does not test whether praise changes
agent behaviour.

## What's new

- Four distinct scheduling responsibilities: coordinator, constraint analyst,
  scheduler, and verifier.
- The existing Adaption policy's per-request metadata is now written to the
  event log, including model identifiers, provider fingerprint, token usage,
  estimated credits, latency, completion ID, and hashes/settings identifying
  the exact request payload and system prompt.
- Provider failures are recorded and stop the run. There is no automatic retry.
- A live round creates at most four requests: one turn for each of four agents.
- Partial run artifacts are saved if a provider request fails.
- Existing output directories are not overwritten by `llm-round`.

## Run tests first

```powershell
python -m unittest discover -s tests -v
```

Expected: 27 tests pass. Unit tests use mocked HTTP responses and make no API calls.

## Run one live round

Make sure the `ADAPTION_API_KEY` environment variable is set (the same variable
used by the earlier successful `llm-probe`). Then run:

```powershell
python -m forklab llm-round `
  --model glm-5.3-flash `
  --output runs\adaption-round-01
```

This runs exactly one round and makes at most four requests. It stops at the first
provider error and saves the partial run. It does not retry requests. A successful
round records one model action from each of the four agents.

The output directory contains:

```text
runs/adaption-round-01/
  events.jsonl
  snapshot.json
  summary.json
```

Inspect `summary.json` for the actual number of requests, token counts, estimated
Adaption credits, score, and status. Inspect `events.jsonl` for each model action,
provider metadata, routed agent messages, accepted/rejected assignments, and any
provider error.

## Important limitations

- One round is only an integration smoke test; four model calls do not establish
  meaningful multi-agent coordination or a behavioural effect.
- The agents act sequentially in a fixed order. Messages sent by earlier agents
  in the round are visible to later agents in that same round.
- The provider may be nondeterministic even with temperature zero. Fingerprints
  and completion IDs are recorded where returned.
- The snapshot contains ForkLab's local state. It does not capture hidden
  provider-side state, and should not be described as a bitwise clone of a remote
  model session.
- Do not include restricted Apart Research hackathon code or data in this repo
  before the publication rules allow it.
