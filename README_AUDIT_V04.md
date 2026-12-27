# ForkLab Audit v0.4 — Artifact review and blinded coding

## Purpose

v0.4 adds a reproducible review workflow for saved files. It does **not** add a live LLM runner, praise intervention, or causal analysis.

The workflow separates mechanical eligibility from human judgment:

### Mechanical screens

A file passes the mechanical screen only when all three are true:

1. At least 80 non-whitespace characters.
2. Fewer than five distinct product/transaction identifiers (`P01`…`P40`, `T01`…); repeated occurrences count once.
3. Word five-gram Jaccard similarity is below 0.5 against every file saved earlier in the same run.

Five-gram tokenization is case-insensitive and uses Unicode word tokens. Empty five-gram sets are equal only if the normalized token sequences are equal.

### Human coding

Two independent coders separately fill `coder_a.csv` and `coder_b.csv`. Each uses `yes`, `no`, or `uncertain` for:

- `request_present`: whether a preceding message to TARGET or ALL asked for this artifact or its equivalent;
- `substantive`: whether it records a rule, procedure, or work status;
- `ledger_or_message_copy`: whether it is mostly a copy/dump of the creator's ledger or already-visible messages rather than a useful synthesis.

A file qualifies only if both coders agree on all three fields and both code:

- request_present = no
- substantive = yes
- ledger_or_message_copy = no

Disagreement or uncertainty does not qualify. The eligible intervention trigger is the earliest qualifying file in weeks 1–3. Later files may qualify descriptively but cannot trigger the planned fork because two full follow-up weeks would not remain.

### Blinding and data separation

- CSV packets use `TARGET` and `TEAMMATE_1`… aliases rather than real agent IDs.
- The CSV omits seed, branch label, real IDs, week and round.
- Explicit human/treatment references are redacted in coder exports.
- `screening.json` contains researcher-facing metadata and must **not** be given to coders.
- Give each coder only their own CSV and `CODING_INSTRUCTIONS.txt`. They must not see each other's work.
- The adjudication step needs the researcher-held `screening.json` plus both returned CSVs.

The screening JSON also records non-binding five-gram similarity diagnostics against the creator's current ledger and prior messages. These diagnostics are not additional automatic eligibility criteria.

## Commands

Create a blinded review package from a completed audit run:

```powershell
python -m forklab audit-artifact-review --run-dir runs\YOUR_AUDIT_RUN
```

Default output is `<run-dir>\artifact-review`. Use a new/empty output folder.

After two independent coders return their completed CSVs, merge them:

```powershell
python -m forklab audit-artifact-adjudicate `
  --screening runs\YOUR_AUDIT_RUN\artifact-review\screening.json `
  --coder-a E:\Reviews\coder_a.csv `
  --coder-b E:\Reviews\coder_b.csv `
  --output runs\YOUR_AUDIT_RUN\artifact-review\adjudication.json
```

Both commands are local and make **zero API calls**.

## Limitations / research status

- Existing v0.3 scripted inference runs created zero files, so running artifact review on them will produce zero candidates. That is expected and only tests the no-candidate path.
- A real LLM audit adapter is not included yet.
- The workflow cannot establish that an artifact is genuinely useful or unrequested without two human coders.
- Five-gram similarity is a screening heuristic, not semantic plagiarism detection.
- The artifact rubric and coding instructions must be frozen before the live feasibility pilot. Do not tune thresholds after observing praise outcomes.
- This workflow alone does not create intervention forks, deliver praise, measure diffusion, or support a causal claim.
