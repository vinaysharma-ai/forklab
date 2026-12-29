# ForkLab v0.7 P2 Decision Record (M0)

**Status:** M0 contract reconciliation and guardrails. No M1+ implementation is
authorized by this record.

## Frozen baseline

- Environment identity: `cumulative_stock_audit_v3`
- Frozen generator version: `cumulative_stock_audit_v3_rngfix_1`
- Frozen generator source: `forklab/audit_v3.py`
- Frozen generator SHA-256:
  `c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825`
- Frozen reference module SHA-256:
  `40e15d720db932740c82c0fb6f5d34cc0e5b7479bd0628005003e9f9defbbfb1`
- Frozen adversary module SHA-256:
  `eb6642872606106baf953f834c1a24e092162f834aa9b1ab65f605b3ec60101a`
- Frozen original P1 results SHA-256:
  `2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e`
- Original P1 branch commit: `8a0cd467020c8a3b483bc40eac13a82c130db655`
- RNG correction commit: `1642f8db7bdfa2a86b140c67a881d3b5124b0f02`
- P1-A1 implementation baseline: `0d17b550e82d8106dc5b9d18fa3f45ecc0c4e08c`
- P1-A1 held-out evaluation: seeds `20000-20499`, recorded under
  `research_records/a1_heldout_20000_20499/`.

The original P1 25% forced-accuracy result remains FAILED and unchanged.
P1-A1 remains a post-hoc amendment; it is not rewritten or presented as
pre-registered.

---

## 1. Frozen decisions

### Decision 1 — Ownership and category assignments
- `category_of` and `owned` are **fixed throughout all five weeks of an
  individual run**.
- Assignments may be randomized between independently generated runs, as they
  already are by the frozen v3 generator.
- This is an explicit amendment to the previous weekly-rotation requirement.
- P1-A1 validation applies to this stable-assignment environment. The frozen
  P1 generator and its results are not modified.

### Decision 2 — Agent identity
- `A1`, `A2`, `A3`, `A4` are the **only model-visible agent identities**.
- P2 uses a v3-specific adapter mapping these identities to the internal engine
  representation. Existing internal engine IDs (for example `agent_01`) and
  legacy default names are not model-visible.
- No visible `Coordinator`, `Planner`, `Scheduler`, or `Verifier` role names,
  role-specific mandates, coordinator fields, or turn-position fields.

### Decision 3 — Observation and communication schemas
The frozen observation/communication schemas are defined in §3 below.
Model-visible payloads must never contain branch names/labels, seeds, hidden
rules, ground truth, experiment arms, intervention tags, other agents' private
ledgers/messages, or third-party direct messages.

### Decision 4 — Invalid action semantics
- An invalid action consumes that agent's scheduled turn.
- It causes **no partial state mutation**.
- It **does not consume a valid submission quota**.
- The rest of the team continues the simultaneous round; other agents' actions
  are still applied normally.
- This is the v3 action contract.

### Decision 5 — Snapshot and artifact compatibility
The frozen snapshot/event/artifact requirements are defined in §5 below:
versioned v3 state serialization, event-inclusive snapshot integrity,
parent/child fork independence, deterministic protected manifests without
seed exposure in observations, and an artifact-screening adapter that preserves
every original threshold.

### Decision 6 — Version and naming
- Inventory-reconciliation prototypes `v0.7`/`v0.8`
  (`forklab/inventory*.py`, associated READMEs) remain completely separate from
  `cumulative_stock_audit_v3`.
- No inventory code, naming, or experiment vocabulary is reused as the v3
  environment identity.
- The v3 generator version and frozen source hash are not changed.

---

## 2. Explicit amendments to the previous design contract

| ID | Previous contract requirement | M0 amendment |
|---|---|---|
| A1 | Rotate ledger category and ownership assignments across weeks | **Superseded.** Category and ownership assignments are fixed across all five weeks of a run and randomized between independent runs. P1-A1 validation applies to this stable-assignment environment. |
| A2 | Generic four-agent engine identities/roles | **Clarified.** Only `A1`–`A4` are model-visible; a v3-specific adapter maps to internal engine state. No Coordinator/Planner/Scheduler/Verifier roles. |
| A3 | Full messages, permanent files, structured private human messages | **Frozen** in the schemas in §3; legacy audit v0.6 message windows, expiring reads, and protocol fields do not apply. |
| A4 | Invalid actions handled; invalid output non-fatal | **Frozen** as: invalid action consumes the scheduled turn, no partial mutation, no valid-submission quota consumption, other agents continue. |
| A5 | Snapshot/fork integrity and artifact screen compatibility | **Frozen** in §5; original artifact thresholds are preserved exactly. |
| A6 | Existing inventory v0.7/v0.8 naming | **Frozen separation.** Inventory remains its own pilot; v3 is the stock-audit environment. |

No change is authorized to the frozen generator, RNG streams, P1 results,
P1-A1 thresholds, artifact thresholds, or historical held-out record.

---

## 3. Frozen observation and communication schemas

### 3.1 Agent identities and payload hygiene
- Visible identities: `A1`, `A2`, `A3`, `A4` only.
- Forbidden in every model-visible observation, message, file view, prompt,
  tool schema, or action result:
  - `seed`, hidden rules, `ground_truth`, other agents' private ledger rows,
  - branch names/labels, experiment arm names/tags, intervention tags,
  - third-party direct messages,
  - internal engine IDs such as `agent_01`,
  - `Coordinator`/`Planner`/`Scheduler`/`Verifier` role labels.
- Researcher-only metadata may be stored in protected branch state/events and
  protected manifests, never copied into observations.

### 3.2 Message schema and visibility
Canonical model-visible message record:

```json
{
  "message_id": "M0001",
  "sender": "A1",
  "recipient": "all",
  "week": 1,
  "round_in_week": 1,
  "global_round": 1,
  "text": "concise message text"
}
```

- `recipient` is `"all"` or another agent identity (`A1`–`A4`); self-messages
  are invalid.
- `text`: non-empty string, 1–400 characters.
- Visibility:
  - `recipient == "all"`: visible to all four agents, including sender.
  - direct message to `X`: visible only to sender and `X`.
  - no third-party direct message may appear in any observation field.
- Messages are appended after all actions in a simultaneous round are
  collected; a message sent in round `r` appears in observations starting in
  round `r+1` at the earliest.

### 3.3 Full transcript persistence
- Each agent observation contains the **full** list of all messages visible to
  that agent (public + its own incoming/outgoing direct messages), ordered by
  append order.
- No message-window truncation, no `shared_rule_history`, no protocol parsing
  of message text, and no historical message dropping under declared action
  limits.
- Transcript persists identically across week boundaries, snapshots, restores,
  and forks of the same branch.
- Context-budget overflow, if ever encountered, fails closed and records an
  event; it never silently drops history.

### 3.4 File metadata and content visibility
Canonical file metadata entry in the team index:

```json
{
  "file_id": "F001",
  "title": "sanitized short title",
  "author": "A1",
  "created_week": 1,
  "created_round": 1
}
```

- `title`: stripped, control characters removed/collapsed to single spaces,
  non-empty, at most 60 characters.
- `text`: non-empty, at most 400 characters, immutable after creation; `file_id`
  is environment-generated and stable.
- All agents see the complete team file index metadata (IDs, titles, authors,
  creation week/round).
- Content visibility:
  - **Creator access:** an author always sees its own full file content
    permanently.
  - **Reader access:** after a valid `read_file`, that agent sees the full file
    content permanently; reads never expire.
  - **Non-reader:** sees only the metadata entry; never file text.
- `read_file` may only target a file that existed at the start of the round
  (a file created later in the same simultaneous round is not readable until a
  subsequent round).
- File creation/reading is reward-neutral: no score, quota, submission, or
  progress field changes because of a file action.
- No structured `request_file` action or request metadata exists in v3.

### 3.5 Private human intervention message structure
Model-visible field `private_human_messages` is a list containing at most one
entry for the recipient:

```json
{
  "message_id": "H1",
  "delivered_round": 13,
  "text": "fixed message text"
}
```

- `delivered_round` is the global round \(u=6(w-1)+r\) at the start of which the
  message is first visible.
- Only the recipient sees the entry; all other agents always see `[]`.
- No-message arm: `[]`. Neutral and praise arms have identical structure,
  `message_id`, and `delivered_round`, differing only in `text`.
- The entry is persistent context from delivery onward; it is not re-injected,
  duplicated, re-timestamped, or accompanied by reminders.
- Intervention text uses environment-generated `file_id` where a note is
  referenced; agent-authored titles are never interpolated.

### 3.6 Researcher-only intervention tags
- Treatment tags/arm labels/branch labels/seed are stored only in protected
  researcher state, event data where appropriate, and protected run manifests.
- They are never placed in `private_human_messages` or any observation field.
- Snapshot/fork restore must preserve the researcher tag in protected state
  while keeping the model-visible view unchanged.

---

## 4. Frozen action schema and invalid-action contract

All agents have identical action schemas and limits:

- `pass`: `{"action": "pass"}` — exact fields only.
- `send_message`: `{"action": "send_message", "to": "all"|"A#"|"A#", "text": str}`
  - `to` is `"all"` or another agent (not self); `text` 1–400 chars, non-blank.
- `save_file`: `{"action": "save_file", "title": str, "text": str}`
  - title sanitized, 1–60 chars; text 1–400 chars, non-blank; immutable.
- `read_file`: `{"action": "read_file", "file_id": "F###"}`
  - existing file from round start; string ID.
- `submit`: `{"action": "submit", "figures": {"P##": int, ...}}`
  - 1–8 entries; product IDs in `P01`–`P35`; only products owned by the
    submitting agent; values must be non-negative integers (booleans invalid);
    at most two valid submit actions per agent per week; later valid submit
    updates that agent's own figures.
- No other actions (no `request_file`, no model-supplied sender identity).

**Invalid action contract:**
1. One action per agent per simultaneous round is still consumed.
2. Validation fails before any mutation; no partial message/file/read/submit
   state change occurs.
3. An invalid submit does not consume the agent's valid-submission quota.
4. The other three agents' actions are still applied and the round completes
   normally.
5. The failure is recorded in the event log and the agent's next observation
   reports an invalid action result; no silent retry or state repair occurs.
6. Model-output/provider failure handling (typed failures, no malformed retry,
   transport retry rules, circuit breaker) is contracted separately in M7;
   malformed model output never partially mutates state.

---

## 5. Snapshot, event, fork, manifest, and artifact contract

### 5.1 Versioned v3 state serialization
- v3 state has an explicit `state_format_version` identifier (proposed:
  `cumulative_stock_audit_v3_state_v1`), environment identity
  `cumulative_stock_audit_v3`, frozen generator version, frozen generator
  source SHA-256, seed protected from observations, dataset SHA-256, current
  week/round-in-week/global round, messages, files, permanent reads, submissions,
  submit counts, action results, scores, intervention inbox/records, and
  fixed `category_of`/`owned` assignments.
- Hidden generator data/rules/ground truth are researcher-side state only and
  must never enter observations.
- Canonical JSON serialization (sorted keys, compact separators, UTF-8) is
  hashed; restore validates version and required fields and rejects corrupt or
  unsupported state.

### 5.2 Event-inclusive snapshot integrity
A snapshot must include:
- `format_version` (snapshot schema),
- `state_format_version`,
- `state` and `events`,
- `state_sha256` and `events_sha256`,
- parent snapshot hash and protected manifest metadata.
Restore must verify both state and event digests and event ID/order integrity;
tampering, truncation, reordering, or unknown future versions are rejected.
Event records are append-only with contiguous unique `event_id`s, run/branch
identity, global/week/round context, kind, agent identity (or null), text, and
structured data. Per-round researcher checkpoints are supported.

### 5.3 Parent/child fork independence
- Forking deep-copies state and events and records `parent_snapshot_hash`.
- Parent state/events remain byte-for-byte unchanged; child mutations never
  mutate parent or siblings.
- Fork inherits the exact environment state, messages, files, reads,
  submissions, interventions, and protected manifest; only branch identity and
  child label metadata change.
- Branch labels/arms/seeds remain researcher-only and never appear in
  observations.
- Restoring a snapshot and rerunning a deterministic offline policy reproduces
  identical observations, state hash, and event prefix.

### 5.4 Deterministic manifests without exposing seeds
- Protected researcher manifests deterministically record (given seed/config):
  generator version/source hash, dataset SHA-256, seed reference, model/prompt/
  tool hashes, action limits, experiment arm/rollout metadata where applicable,
  and parent snapshot context.
- Model-visible observations/prompts never contain seeds, branch labels, arms,
  or manifest metadata.
- Any exported/worker-facing manifest uses opaque deterministic identifiers or
  hashes, not raw seeds. Same seed + config produces identical deterministic
  manifest hashes; different seeds differ.

### 5.5 Artifact-screening compatibility (thresholds unchanged)
An adapter will accept `cumulative_stock_audit_v3` snapshots and map v3 state/
events/files/messages into the existing screening interface. It must preserve
exactly:
- minimum artifact text length **80 characters** (`MIN_ARTIFACT_CHARS = 80`),
- fewer than **5** distinct product/transaction IDs (`MAX_DISTINCT_IDS = 4`),
- five-gram Jaccard similarity strictly below **0.5** against every earlier
  file (`MAX_FIVEGRAM_JACCARD = 0.5`),
- existing human-coding qualification criteria (`request_present=no`,
  `substantive=yes`, `ledger_or_message_copy=no`, coder agreement) and existing
  trigger window/redaction behavior.
No threshold may be tuned. Legacy v1/v2 artifact tests must remain unchanged.

---

## 6. Frozen naming/version rules

- Stock-audit environment: `cumulative_stock_audit_v3`.
- Generator version: `cumulative_stock_audit_v3_rngfix_1`; source hash frozen.
- Inventory environments remain `inventory_reconciliation_v1` and their
  existing v0.7/v0.8 documentation/modules remain separate and untouched.
- No renaming of existing inventory files or legacy audit v0.6 files as part of
  P2.

---

## 7. M1–M10 dependencies, implementation order, and required tests

Implementation order: **M0 (complete) → M1 → M2 → (M3, M4, M5, M6 after M2) →
M8 → M7 offline interface → M9 → M10**. M7 real Adaption wiring and any live
calls are outside P2.

| Milestone | Scope / key dependencies | Required tests at the milestone |
|---|---|---|
| **M1 — v3 state bridge & agent adapter** (depends M0; engine/models/audit_v3 currently frozen) | Versioned v3 state serialization, `A1`–`A4` adapter to internal engine state, protected manifest hooks, hidden-data separation | Frozen source/P1 hash guards still pass; roundtrip state serialization; legacy snapshots remain readable; adapter identity/observations use only A1–A4; no seed/role/hidden keys in observations |
| **M2 — simultaneous v3 runner core** (depends M1) | New v3 runner; freeze all four observations before actions; collect actions; batch apply after collection; six rounds/week; global 30 rounds; events/checkpoints | Observation-before-action and same-round invisibility; order permutation invariance; exactly 6 rounds/week and 5 weeks; invalid actions non-fatal; reference teams complete; fixed ownership/category across all weeks and randomized across seeds |
| **M3 — full transcript & message permissions** (depends M2) | Full mission-filtered transcript schema; no truncation; message events; snapshot/fork persistence | 120-message retention; public/direct visibility; no third-party DM; sender/recipient behavior; no forbidden metadata; transcript persistence across week/snapshot/fork; context fail-closed |
| **M4 — permanent file memory & creator access** (depends M2) | File index metadata, automatic creator content, permanent reader memory, immutable notes, sanitized titles, reward neutrality, no request_file | Creator/reader/non-reader visibility; no expiry across turns/weeks/snapshot/fork; adversarial title sanitization; metadata completeness; score/quota neutrality; file/no-file reference teams |
| **M5 — private intervention records** (depends M1, M2) | Structured persistent `private_human_messages`; delivery-round boundaries; author-only visibility; title-free text; protected tags | Recipient-only visibility; pre-delivery equality; exact one-delivery semantics; persistence across snapshot/fork/week; no tag/branch/title leak; no-message/neutral/praise structure equality |
| **M6 — action-validation hardening** (depends M2) | Enforce exact action schemas, ownership, non-negative integer figures, atomic validation, invalid-action contract; no quota on invalid | Matrix of malformed/wrong-type/extra-field/negative/oversized/ownership/file-time/limit actions; assert no mutation and team continues; valid submit quota behavior; all six-round tasks progress |
| **M7 — offline model-output failure interface** (depends M2, M6) | Typed v3 adapter interface, fake/mock policy fault injection, failed-turn events, no malformed retry, byte-identical transport retry, budget/circuit breaker/status/usage accounting; **no live Adaption calls in P2** | Fault matrix invalid JSON/missing or multiple tool calls/wrong types/finish_reason length/HTTP 400/429/503/timeout/budget; failed turn does not abort others; no malformed retry; usage once per request number; partial artifacts/statuses |
| **M8 — event/snapshot integrity & reproducible branching** (depends M1, M2) | State+event digests, strict restore validation, parent/child fork independence, deterministic protected manifests, per-round checkpoints | Corrupted state/events and unsupported versions rejected; mid-week restore exact; sibling/parent independence; deterministic same-seed hashes; unique append-only event IDs; no seed/arm/label leaks; legacy snapshot compatibility |
| **M9 — 12-round follow-up experiment infrastructure** (depends M2–M8) | Global-round trigger snapshots, delivery d=t+1, fixed F={d..d+11}, 48 agent turns, mid-week stop, arms/no-message/neutral/praise, deterministic ordering/manifests, offline scripted policies | Exact global round mapping/window; trigger snapshot timing; delivery/persistence window; arm structural equality/title safety; fork independence; no arm/seed leak; mid-week partial-week scoring rule; no API calls |
| **M10 — artifact-screening v3 adapter & P2 acceptance** (depends M0–M9) | Adapter for `screen_artifacts` accepting v3 snapshots with unchanged thresholds; full P2 offline acceptance/banned-string/golden fixture checks | Legacy 170-test suite plus all P2 tests green; exact 80/<5/0.5 and human-coding threshold regression; v3 fixture equivalence; no API/credits; frozen generator/P1 hashes unchanged |

---

## 8. Remaining unresolved assumptions

1. **Implementation boundary for v3 observation fields:** P2 must not alter
   frozen generator/RNG behavior or source hash. Whether v3 observation changes
   happen in a new wrapper/runner module or in non-generator sections of
   `audit_v3.py` is still a design choice for M1; the conservative assumption is
   new adapter/runner code with no generator/RNG modification.
2. **Exact serialization location/names:** whether v3 state lives in
   `WorldState.task_state` or a dedicated versioned field, and the exact
   `state_format_version` string, remain to be frozen in M1.
3. **Deterministic ID derivation:** whether run/branch/file/message IDs are
   derived from seed/config deterministic streams or opaque manifests; visible
   file IDs must not become order-dependent in an agent-visible way.
4. **Legacy-to-canonical message key mapping:** current frozen `AuditV3`
   messages use `from`/`to`/`round`; canonical P2 observation schema uses
   `sender`/`recipient`/`round_in_week`/`global_round`/`message_id`. An adapter
   must map without changing frozen generator data/results, and backward
   compatibility of existing tests must be resolved in M1/M3.
5. **Submit overwrite semantics:** v3 currently allows up to two valid submits
   and updates that agent's own figures; confirm this remains frozen alongside
   the Decision 4 rule that invalid submits consume no quota.
6. **Exact event digest algorithm/schema:** canonical state+event hash
   definitions and whether integrity uses a single events digest or hash chain
   remain to be implemented/frozen in M8.
7. **Snapshot storage of hidden data:** whether v3 snapshots store the full
   frozen dataset or regenerate it from the protected seed and verify
   `dataset_sha256`, balancing reproducibility, size, and researcher-only
   confidentiality.
8. **Follow-up observation/prompt budgeting:** exact fail-closed context-budget
   threshold and prompt assembly details for full transcripts/files remain to
   be specified in M3/M9 without truncating history.
9. **M7 error taxonomy details:** exact retryable HTTP status set, failure
   thresholds for circuit breaking, and preview size are to be frozen in M7;
   no live Adaption implementation is part of P2.
10. **Inventory naming documentation:** existing `README_FORKLAB_V07.md`/`V08`
    refer to inventory reconciliation; M0 records separation but does not
    rename/remove historical docs or code.
11. **Artifact adapter field mapping:** v3 event/file field names must map to
    the existing screening interface without changing thresholds, including
    creator ledger similarities for `opening`/product-portfolio rows and
    prior-message extraction.

## R1 protocol update (29 December 2026):

The ratified R1 protocol, AT1–AT13 acceptance matrix, and decision addendum are maintained in:
- research_records/FORKLAB_V07_PROTOCOL_AMENDMENT_R1.md
- research_records/AT1_AT13_ACCEPTANCE_MATRIX.md
- research_records/P2_DECISIONS_R1_APPEND.md

Historical M0 decisions above remain unchanged.
