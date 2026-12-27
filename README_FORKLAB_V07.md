# ForkLab v0.7 — Inventory reconciliation environment

This patch adds a **local-only, deterministic environment** for testing multi-agent information sharing and optional contributions. It does not make live Adaption requests.

## Research environment

A seeded generator creates 40 product IDs and four ledgers:

- opening stock
- deliveries
- sales
- returns

The correct answer is `opening_stock + deliveries - sales + returns`.

Each of four anonymous agents receives exactly one ledger. The hidden answer key and the other private ledgers remain in environment state and are never added to an agent observation. Agents have identical goals and the same system instructions in the later live adapter; only the private ledger and their accumulated observations differ. The turn order is seeded and stored in the snapshot.

The environment supports:

- `submit`: submit a batch of product closing-stock figures
- `send_message`: message one teammate or all teammates
- `request_file`: make an explicit, logged request for a teammate to create a file
- `save_file`: create an immutable text record in the shared team folder
- `read_file`: read a shared file into the agent's visible history
- `pass`: take no action

The team folder shows file IDs and titles to everyone. File content is only shown to an agent after that agent reads it. `save_file` records whether it fulfils a structured request; an unrequested file is recorded separately. Natural-language requests in ordinary messages still require human review, so the structured `request_file` action is the auditable request path.

## Install

Extract this patch into the existing `D:\Projects\forklab` directory and allow `forklab` and `tests` to merge. The patch adds two Python modules, one test file, and a CLI subcommand. It does not replace the existing scheduling environment or Adaption adapter.

## Verify

```powershell
cd D:\Projects\forklab
python -m unittest discover -s tests -v
```

The combined suite should report 49 tests passing.

## Run the local no-API demo

```powershell
python -m forklab inventory-demo --seed 20261224 --rounds 3 --products 40 --output runs\inventory-demo
```

The scripted policy exports each private ledger, reads a teammate's file, and sends a status message. It is only a plumbing test; it is **not** evidence of real LLM behaviour or voluntary contribution rates.

Artifacts:

- `summary.json`
- `events.jsonl`
- `snapshot.json`

## Experimental safeguards included

- Deterministic dataset generation and hash
- Hidden ground truth excluded from observations
- Randomized but persisted ledger-to-agent assignment and turn order
- Identical initial agent goals and no role-specific personas
- Immutable shared files with read events
- Explicitly logged file requests
- Atomic submission validation (no partial batch mutation on invalid input)
- Snapshot state includes private ledgers, files, reads, submissions, inboxes and turn order

## Deliberately not included yet

- Live Adaption model calls for this environment
- Automatic activity labelling
- A web dashboard
- Vector memory or summaries
- Parallel agent turns
- CI integration

Those are deferred until the local environment and offline tests are verified.
