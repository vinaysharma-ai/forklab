# ForkLab v0.6 — role-specific prompts and bounded multi-round runs

This patch extends the supplied v0.5 source. It does not use the API during tests.

## What changed

- `AgentState` now has a separate `role` field, while retaining the natural-language `goal`.
- Existing snapshots that predate the role field remain restorable. Snapshot hashes are verified against the exact serialized state before schema defaults are applied.
- The runner records `agent_role` in each observation and uses explicit role identifiers: `coordinator`, `constraint_analyst`, `scheduler`, and `verifier`.
- Adaption now constructs a role-specific system prompt for each agent. The shared action protocol remains common, but each role receives its own bounded mandate.
- Provider metadata records `agent_role` and the hash of that role-specific system prompt.
- New command: `llm-run`, which supports one or two sequential rounds. With four agents, that means a maximum of eight inference requests. There are no automatic retries.
- Existing `llm-round` remains available and still performs at most four requests.

## Important interpretation of v0.5 logs

In v0.5, all agents shared the same generic system prompt, so identical `system_prompt_sha256` values were expected. Their role/goal text was already included in their separate user payloads, and the request payload hashes differed. This did not prove that roles were ignored. v0.6 makes roles explicit and gives each role a distinct system-level mandate so the role configuration is easier to inspect and audit.

## Run local tests (no API calls)

```powershell
python -m unittest discover -s tests -v
```

Expected: 30 tests pass.

## Run the existing no-API demonstration

```powershell
python -m forklab schedule-demo --output runs\schedule-demo-v06
```

This must continue to complete with the scripted policy and consume no Adaption credits.

## Run the bounded live integration check

The command below performs two sequential rounds: four agents per round, for at most eight requests total. It stops on the first provider failure, saves partial artifacts, and never retries.

```powershell
python -m forklab llm-run `
  --rounds 2 `
  --model glm-5.3-flash `
  --output runs\adaption-run-02
```

For a one-round run, use `--rounds 1`. The CLI only accepts 1 or 2 rounds in this release.

The output directory contains:

```text
runs/adaption-run-02/
  events.jsonl
  snapshot.json
  summary.json
```

`summary.json` includes the requested number of rounds, request upper bound, role mapping, per-agent role prompt hashes, actual attempted requests, recorded responses, token counts, estimated Adaption credits, task evaluation and snapshot hash.

## Interpretation and limitations

- This is still an integration smoke test, not a controlled intervention study.
- Agents act sequentially in a fixed order. Earlier agents' messages are visible to later agents during the same round. This creates an order effect; future research runs need a preregistered or counterbalanced turn order.
- A role-specific prompt hash proves which prompt text was sent, not that the model followed its role.
- A provider fingerprint is useful provenance but is not a guarantee that the backend weights are permanently pinned.
- The local snapshot captures ForkLab state, not hidden remote provider state. The runner rebuilds each request from the local state and history.
- A completed one- or two-round scheduling task does not establish praise effects, social emergence, or causation.
- Do not add restricted Apart Research hackathon code or data to this repository until publication restrictions are lifted.

## No personal spending

No new Python dependencies, database, hosting service or API calls are required for the tests and local demo. The live `llm-run` command uses the existing Adaption API key and consumes up to eight requests when explicitly run.
