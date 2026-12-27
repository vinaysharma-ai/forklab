# ForkLab cumulative stock-audit environment v0.1

This is the first **offline environment implementation** for the five-week audit design. It makes no model or network calls.

## What exists in this patch

- Five independently generated weekly datasets, each with 40 products.
- Four ledgers per week: opening, deliveries, sales, and returns.
- Seeded hidden code meanings and one newly introduced rule per week.
- Three calibration products per week. A generator-side check verifies that the calibration identifies the newly introduced rule uniquely when the four ledgers are combined.
- Seeded ledger assignment, rotated across weeks so every agent receives every ledger type during the first four weeks.
- Seeded turn order with the first agent rotated each round.
- Four rounds per week, with one action per agent per round.
- Agent observations containing only the agent's current private ledger, relevant messages, the file index, recently read files, anonymous submissions, past calibrations, and the agent's last two actions/results.
- Action validation for messages, files, file reads, submissions, and passing.
- Six-message window, 400-character messages and file bodies, 60-character file titles, two submit actions per agent per week, and batches of at most eight products.
- Last-write-wins submissions with overwrite logging.
- Separate coverage, submitted-answer accuracy, and full-dataset accuracy metrics.
- Week-boundary snapshots and JSONL event recording.

## Rules that are fixed from the start

Repeated copies of the same transaction ID count once. This is a disclosed data-integrity convention, not one of the five hidden weekly rules. Duplicate rows are exact copies in the generated data. Different transaction IDs count as separate sales even when their quantities match.

The hidden rules accumulate:

1. A seeded unit code means cartons; each quantity is multiplied by pack size.
2. A seeded return code means damaged and is not restocked.
3. A third unit code means half a carton.
4. A second return code is non-restockable.
5. A seeded sale code means voided and is excluded.

Weekly stock records are generated independently. A week's opening stock is not copied from the previous week's closing stock. Accounting-rule knowledge is what carries forward.

## Commands

Run from the project root:

```powershell
python -m forklab audit-check --seed 20261224
```

This checks and prints the five-week generator report. It makes no API calls.

```powershell
python -m forklab audit-pass-demo --seed 20261224 --rounds 20 --output runs\audit-pass-demo
```

This exercises all 20 rounds, five weekly boundaries, event logs, and snapshots with agents that only pass. It is a plumbing test, not a solver and not evidence about LLM behaviour.

Run the full regression suite:

```powershell
python -m unittest discover -s tests -v
```

## Important: what is not implemented yet

This patch does **not** contain:

- A scripted message-only solver that reaches 40/40 within the 11-of-16-turn limit.
- The Adaption live policy for this new environment.
- Identical-request retry logic for provider/network errors.
- The artifact qualification and blinded human-coding workflow.
- The week-boundary praise/neutral fork orchestration.

Do not spend Adaption credits on this environment yet. The next required offline milestone is the message-only scripted solver and its 40/40, turn-budget, and null-fork tests.

The existing inventory environment and its live commands are unchanged.
