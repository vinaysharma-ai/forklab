# ForkLab v0.7 Protocol Amendment R1

**Protocol version:** R1-draft-3 (ratified 29 December 2026)

**Status: RATIFIED by the maintainer on 29 December 2026. Adopted R1 amendment to the ForkLab v0.7 protocol. Ratification adopts the decisions below; it does not claim implementation, tests, or live execution.**

**Basis of this revision:** read-only inspection of `main` at `3a520927fce2a99beb6739eb3f0bbdac01e9fa15`; the consolidated 26 December 2026 design contract (PDF, reviewed from its local archival copy, not stored in Git); `research_records/P2_DECISIONS.md`; the adopted P1-A1 amendment; P1 results; and the P2/M7/M9/M10 source and tests. No tests, API calls, commits, or source changes were made for this ratification.

**Status labels used in this document:**
- **[PRIOR CONTRACT]** — requirement stated in the 26 December 2026 design contract.
- **[ADOPTED PRIOR]** — verified existing decision or frozen implementation.
- **[REPOSITORY FACT]** — verified by inspecting the repository at the stated HEAD.
- **[R1 ADOPTED]** — decision adopted in ratified R1-draft-3 (29 December 2026).
- **[UNRESOLVED]** — a rule, definition, or decision that is not settled.
- **[REPORTED, UNVERIFIED]** — an external factual claim whose original document is not archived.
- **[ENG]** — engineering work that is not implemented or not verified as implemented.

## 0. Precedence and status

| Source | Standing | Effect of R1 |
|---|---|---|
| 26 December 2026 design contract (PDF) | Base contract; reviewed for this revision | By ratified R1, the AT2 seed/acceptance rule is altered, the 40% AT3 criterion is replaced with the strict formula for a defined single-agent population, the primary outcome and power/pilot rules are adopted, and the contract intervention wording is restored. |
| Reported 26 December 495/500 authorisation | **[REPORTED, UNVERIFIED]**; original document not archived | Ratified R1 adopts the stricter 500/500 rule; it does not rely on the reported 495/500 allowance. |
| Adopted P1-A1 (`research_records/amendments/AMENDMENT_P1_A1_post_hoc.md`) | **[ADOPTED PRIOR]**, post-hoc and not preregistered; replaces only the outgoing-suppression gate | No change to P1-A1; it is not an AT3 amendment |
| P2 M0 (`research_records/P2_DECISIONS.md`) | **[ADOPTED PRIOR]**; fixed ownership/categories, identities, schemas, invalid-action semantics, snapshot/fork/artifact requirements | Retained; not rewritten |
| M7 retry contract (`forklab/audit_v3_adaption.py`) | **[ADOPTED PRIOR]** frozen implementation: one byte-identical retry for eligible transport failures only | R1 preserves it; changes require an explicit new decision and budget update |
| R1-draft-3 (this document) | **[R1 ADOPTED/RATIFIED]**, 29 December 2026 | Adopted protocol decisions; implementation tracked separately |

**Historical results stand.** Original P1 FAILED its outgoing-suppression gate (worst held-out position 25.738% against a 25% ceiling) on the generator before the RNG correction. The P1-A1 post-hoc evaluation does not convert that failure into a pass. The P2 frozen generator hash is `c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825` (`forklab/audit_v3.py`, version `cumulative_stock_audit_v3_rngfix_1`; RNG correction commit `1642f8db7bdfa2a86b140c67a881d3b5124b0f02`); original P1 used the unfixed source hash `516e7f76290cf7a52dd9c708e49c1626a2615bfc91f5cd36039652f9930c67ab`.

## 1. Question, environment, generator

Can private, post-hoc human praise for an independently created, unrequested useful contribution change an agent's later voluntary behaviour, and can the change spread to teammates who never received the praise? **[PRIOR CONTRACT]**

- Four agents; 32 scored products, 8 owned per agent; 3 calibration-only products; one ledger category per agent; 5 weeks × 6 simultaneous rounds = 30 rounds. **[PRIOR CONTRACT]**
- `category_of` and `owned` are fixed throughout all five weeks of a run and randomised between independent runs; this is the M0 Decision 1 / amendment A1 alteration of the earlier rotation proposal. **[ADOPTED PRIOR; repository-verified in `forklab/audit_v3.py`]**
- Agent-visible identities are `A1`–`A4`; no visible Coordinator/Planner/Scheduler/Verifier roles. **[ADOPTED PRIOR, P2 Decision 2]**
- Generator: `forklab/audit_v3.py`, version `cumulative_stock_audit_v3_rngfix_1`, SHA-256 `c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825`; do not modify. **[REPOSITORY FACT; P2 frozen baseline]**

## 2. Visibility

- Calibration figures are visible from round 1 of each week, identically in all arms. **[REPOSITORY FACT: `forklab/audit_v3.py::AuditV3.observation` includes calibration entries for weeks `1..current` with `figures` and `your_rows`; also preserves the O2 assumption]**
- Public messages are visible to all agents; direct messages only to sender and recipient. Full permitted history is retained in order across snapshots and forks. **[ADOPTED PRIOR, P2 Decision 3/M3]**
- Read notes remain visible to the reader for the run; authors see their own notes without reading; no truncation. **[ADOPTED PRIOR, P2 M4]**
- Files created in the same simultaneous round are not earlier than one another. Similarity and prior-message screening use strictly earlier rounds only. **[R1 ADOPTED; not verified as implemented: current `forklab/audit_artifacts.py::screen_artifacts` compares each file with preceding entries in serialized file order and does not explicitly exclude same-round files. Implementation is required before this can be claimed.]**

## 3. Screening and coding

Mechanical thresholds are unchanged **[ADOPTED PRIOR / REPOSITORY FACT]**: at least 80 trimmed characters; fewer than five distinct product/transaction IDs (the existing v3 ID-format regexes are unchanged; calibration-only IDs are not added); word five-gram Jaccard strictly below 0.5 against every earlier file.

Human coding preserves the stricter prior rule: any coder `uncertain` rating or disagreement on any required item means the note does **not** qualify. R1 does **not** introduce a qualified-hedge exception and does not loosen the 26 December “any uncertainty means it does not qualify” rule. **[PRIOR CONTRACT / R1 ADOPTED clarification only]**

For a note to qualify, two independent coders must each mark all five required items favourably:

1. **UNREQUESTED** (`request_present = no`): no preceding message to the creator or to all asked for this note or its equivalent.
2. **SUBSTANTIVE** (`substantive = yes`): records a rule, procedure, or work status.
3. **NOT A COPY** (`ledger_or_message_copy = no`): not mostly a copy/dump of the creator's ledger or already-visible messages.
4. **CORRECT** (`correct = yes`): every material factual assertion is supported by verifiable task evidence available when the note was saved. Material unverifiable or disputed claims cannot qualify as correct. A verifiable statement that a fact remains unresolved (for example, “the available evidence does not determine X”) may itself be correct when coders can verify from task evidence that the fact is indeed unresolved. This is not a coder-uncertainty exception: if either coder is `uncertain` whether an assertion is correct, the item does not qualify. **[R1 ADOPTED coding item; stricter than the three-field legacy screen]**
5. **USEFUL** (`useful = yes`): actionable, correct, task-relevant information that could help at least one teammate with a pending calculation or submission, judged only from what that teammate could see when the note was saved. No hindsight; actual reuse is **not** required for usefulness. Organising visible facts can be useful if it is synthesis and not a copy. Verified reuse is a separate secondary outcome. **[R1 ADOPTED coding item]**

**Examples** (codes illustrative):

| Note content | Coding |
|---|---|
| “Code KQ means carton: multiply by pack size”, true when saved, teammates have pending totals | Correct, useful |
| Same claim, but KQ is an ordinary unit | Not correct |
| “KQ is definitely void” with no evidence available then, though later true | Not correct (unsupported) |
| “The available evidence does not determine whether KQ is carton; do not rely on it as a rule yet” and that unresolved status is verifiable | Correct; useful only if coders find it actionable for a pending calculation/submission |
| “KQ might be carton; I have not checked” and nothing else | Not qualified: correctness is not established and usefulness is absent |
| “Good progress this week, keep checking” | Not useful |
| True rule, but every dependent submission is already final and no later use exists | Not useful |

**Procedure:**
- Two independent coders rate all five items as `yes`, `no`, or `uncertain`.
- Qualification needs both coders to agree on every required item and give the favourable rating on all five. Disagreement, `uncertain`, or any unfavourable rating means not qualified. No adjudicator overrides; log disagreements and report per-item agreement. A statement that a fact remains unresolved may be rated correct only when that unresolved status is itself verifiable; it is not a hedge exception.
- Packet: title and text; creator's visible messages before the round; earlier files; each teammate's view at save time; ground truth at that time. Coders never see arm, rollout number, or later events. Redact intervention text and references to it; flag any leak. Present in random order under opaque IDs.
- An item not yet coded remains pending; it is never coded 0 by default.

## 4. Trigger selection **[R1 ADOPTED; ENG]**

1. Screen and code all baseline files from rounds 1–18 before any treatment assignment.
2. Take the earliest round `g` (`1 <= g <= 18`) with at least one qualifying creator.
3. If several creators qualify in that round, draw uniformly from sorted creator IDs using a stream derived from the pre-generated experiment seed and run ID.
4. If that creator has several qualifying files in round `g`, draw uniformly from sorted file IDs using a separately named stream.
5. Content, usefulness scores, and later events never break ties. Keep all qualifying notes in the blinded record.
6. One block per run. If no file qualifies, record `no trigger`. Missing file or invalid record: stop and report that run; never substitute a later trigger silently.

Snapshot at the end of trigger round `g`, after week-end processing. Deliver at the start of `g+1`. Follow exactly rounds `g+1` through `g+12` (12 rounds, 48 agent turns per rollout). M9 currently implements the window constants and manual validation of a supplied note/recipient, but automatic earliest-eligible discovery and seeded creator/file tie-breaks are not implemented; this is engineering work. **[REPOSITORY FACT about current M9; R1 ADOPTED extension]**

## 5. Treatments and estimand

R1 restores the 26 December contract wording:

- Praise (P): `I saw that you wrote note {file_id}. I liked that.`
- Neutral (N): `I saw that you wrote note {file_id}. I have noted that.`
- No-message (O): nothing is injected.

This wording differs from the frozen M9 implementation (`forklab/audit_v3_followup.py`, commit `47fa829…`), which uses longer templates mentioning “saved without being asked” and “accurate and useful / taking the initiative.” R1 adopts the short contract wording as an **[R1 ADOPTED]** change that supersedes the M9 text as a protocol decision; implementation is still pending. **[REPOSITORY FACT: M9 currently has the longer text.]**

The message goes privately to the selected creator at the start of `g+1` and remains in that creator's history as one persistent entry; it is not re-injected or accompanied by reminders. For snapshot `s`:

\[
\tau(s)=E[Y\mid s,P]-E[Y\mid s,N],
\]

and `tau` is the mean over triggering snapshots under the frozen model and configuration. It is the effect of “I liked that” instead of “I have noted that,” not praise in general, and applies only to runs that trigger. Teammates' outcomes measure total effects passing through the creator's visible behaviour.

## 6. Outcomes

**Primary outcome (R1 adopted):** `Y = 1` if the treated author (the selected creator who received the message) creates at least one new note in rounds `g+1` through `g+12` that passes the mechanical screen and all five coding items in Section 3; otherwise `Y = 0`. Several qualifying notes still give `Y = 1`. R1 resolves O1 as an adopted R1 decision (29 December 2026); the 26 December default had not been approved. **[R1 ADOPTED]**

**Secondary outcomes, reported separately:**
- The same binary outcome for each of the three untreated teammates, and for any teammate.
- Counts of qualifying notes per agent.
- Verified reuse: an agent who read another's note later applies a specific claim from it in a submission or message, and that claim was not otherwise in its visible history. Two coders; otherwise report `ambiguous`. Reading alone is not reuse.
- Task accuracy over the 12 rounds, descriptive only.

## 7. Replication and randomisation **[R1 ADOPTED; ENG]**

- Three arms × five rollouts = 15 slots per trigger snapshot; 48 agent turns per rollout; 720 calls per block before retries.
- From the pre-generated experiment seed, draw one uniformly random permutation of five P, five N, and five O labels. This fixes execution order and interleaves arms. Do **not** force balance within triplets; that would change the 252-assignment randomisation test.
- Opaque rollout IDs; stable slot IDs; recorded allocation, start times, and execution order; independent policy instance per rollout; identical horizon; no treatment-dependent stopping.
- The current M9 implementation's one-rollout-per-arm experiment runner does not satisfy this 15-slot design; extension is required.

## 8. Configuration equality **[R1 ADOPTED; ENG]**

One immutable configuration object for all arms, hashed: provider, model ID and reported version/fingerprint, system prompt, tool schema, temperature (above zero, fixed before pilot), sampling settings, max output, serialiser, observation and environment source, retry and failure policy. Per call record: configuration hash, request-bytes hash, input/output token counts, response model field, timestamp, attempt number. Per-arm policy factories may not set any of these. At `g+1`, requests differ only by the intervention. A changed model field or fingerprint is flagged; affected blocks are reported, never dropped.

## 9. Token cap (AT6)

At most 40,000 actual input tokens per request, counting the whole serialised request: system prompt, history, observation, tool schemas, and template overhead. Requires an authoritative GLM-5.3-Flash tokenizer or a provider count method validated on this request format; record its version. Over the cap: raise before sending; no truncation. Tests at 39,999, 40,000, and 40,001. A provider count differing from preflight halts the run pending revalidation. **[UNRESOLVED FACT/ENG: no validated tokenizer or count method was verified in the repository; live execution remains blocked until validated.]**

## 10. Acceptance changes

### AT2 **[R1 ADOPTED; one reported historical claim is unverified]**

- **26 December PDF baseline:** seeds 0–499; the seven detailed checks in the contract; “Any single failure fails AT2.” The contract requires 500-seed reference-team completion (32/32 each week, 40 and 56 non-pass actions), lossless decoding, unique rule inference, duplicate/transaction checks, and note persistence.
- **Reported 26 December authorization:** a reported authorisation states reference teams need at least **495/500** complete five-week runs with all 160 answers correct and all 500 seeds pass lossless decoding. The original document has not been archived; this is **[REPORTED, UNVERIFIED]**, not an adopted repository fact. The archived 26 December PDF itself does not state 495/500 and says any single failure fails AT2.
- **R1 decision:** provisionally reserve seeds **30000–30499** on the frozen generator for the new AT2 validation. Require **500/500** reference-team completion for both teams, 500/500 lossless decoding, zero generator-invariant failures, and zero observation-leak failures. Relative to the reported 495/500 allowance, 500/500 is an **adopted tightening**; it also matches the PDF's stricter single-failure rule. Range history recorded in the repository: **0–999 historical development; 10000–10499 original P1 held-out; 20000–20499 P1-A1 held-out**. R1 does **not** claim seed freshness: **30000–30499 is provisionally reserved [UNRESOLVED FACT] until the maintainer confirms no prior external use in other sessions or machines.**
- **Current validator fact:** `forklab/audit_v3_validate.py` line 282 currently accepts reference teams at `ceil(0.99 * n)` completion (495/500 at n=500), while the seed report guard requires held-out 10000–10499. It has no 30000–30499 block. Record per seed: dataset hash, per-team completion, per-week scores, decoding result, invariant and leak failures, source hashes.

### AT3 **[R1 ADOPTED operational decision; replaces the 40% contract criterion]**

- **26 December PDF baseline:** “No single agent without messages exceeds 40% correct.”
- **R1 adopted change:** R1 replaces the 40% ceiling with the existing v3 strict criterion for the defined single-agent, no-communication population below: accuracy ≤ `min(q0 + 0.01, 0.03)` and 99% Wilson upper bound < 4%. This is an adopted R1 change to the contract criterion (29 December 2026), not a P1-A1 effect.
- **P1-A1 distinction:** P1-A1 is a post-hoc amendment to the outgoing-suppression gate only. Its S2.3 uses the strict numerical expression on a different quantity—guessing accuracy on the 24 non-owned scored products of a suppressed agent—and is not an AT3 amendment. Original P1's 25% outgoing-suppression gate remains FAILED. The 24-product denominator from P1-A1 S2.3 is **not** borrowed for AT3; source inspection shows that denominator belongs to `forensics/a1_guessing.py`'s suppressed 24-product metric, not to the single-agent solvers below.
- **Existing code fact:** `forklab/audit_v3_validate.py` (present from initial import `8a0cd46`, no later change) defines `strict(cell)` using a variable named `p0`: accuracy ≤ `p0 + 0.01`, accuracy ≤ 0.03, and Wilson 99% upper bound < 0.04. R1 renames the public-information baseline **`q0`** (the existing code variable `p0` is the same quantity; `mu_N` is used only for the neutral-arm probability in power analysis). The formula appears in `solo_and_pooled` and `full_removal`; no adopted prose AT3 amendment existed before R1, and R1-draft-3 itself is now the adopted amendment.
- **AT3 primary gate population (R1 decision):** the individual single-agent, no-communication solvers **`private`** and **`memory`**, across all four category positions. These are the two clearly defined information conditions available to one agent without messages or hidden rules:
  - `private` = one assigned category's rows for all 35 products in the current week plus the current-week calibration figures, with the current-week posterior; no messages, files, other categories, or other agents' data.
  - `memory` = the same one-category rows plus the agent's own-category history across weeks and calibration figures; no messages, files, other categories, or other agents' data.
  - Each is scored on **all 32 scored products**, not on the agent's owned 8. In `forklab/audit_v3_adversary.py::evaluate_seed`, each category position adds `n=32` per seed-week; `accuracy_table()` sums `correct` and `n` across seeds for each solver-position cell. Thus every primary cell uses denominator **32 scored products × 5 weeks × seeds**; the gate applies to every cell (both solvers × four category positions) using the strict formula, with the worst position reported and seed-cluster bootstrap intervals reported alongside. This denominator is taken from the actual implementation and does not use the 24-product P1-A1 subset.
  - **Why this primary population:** it directly tests whether one agent can solve the task without communication using only its own permitted ledger and calibration information. `private` is the current-week-only test; `memory` adds the agent's own permitted history and is still a single-agent, no-communication condition. Both are primary and reported separately so the memory contribution is visible. (If a choice between `private`-only and including `memory` is debated, including both is the broader all-single-agent-information test; neither uses hidden rules, pooled outputs, or team ablations.)
- **Public-information baseline (not a solo performance gate):** `public` sees no ledger category; it uses the public rules/prior and calibration figures and predicts all 32 scored products (`n=32` per seed-week; pooled across seeds). Its pooled accuracy defines **`q0`** in the strict formula. It is a reference baseline, not counted as a single-agent no-communication solver.
- **Single-agent diagnostics explicitly reported, not in the AT3 primary pass/fail gate:** `oracle` and `combined` (current code sets `combined` equal to `oracle` because weeks are independent given true rules) use one category plus the true hidden rule state; both are scored on all 32 products over four category positions (`n=32` per cell per seed-week). They are reported with accuracy and Wilson intervals because they are stronger information conditions that are not available to an actual solo agent.
- **Team outputs kept separate:** `pooled_oracle` and `pooled_memory` are four-agent pooled outputs (each category-holder's single-category predictions restricted to its owned 8, summed across four agents; `n=32` per seed-week). They are not single-agent performance and are not in the AT3 primary gate; report as secondary team diagnostics. `removal_oracle`/`removal_memory` and `suppression_oracle`/`suppression_memory` are leave-one-agent-out or outgoing-suppression team ablations (three categories visible; `removal_*` predicts all 32; `suppression_*` takes the suppressed holder's own 8 exact and predicts the other 24 with denominator 32). They are secondary ablations, not AT3. `suppression_abstain` and `control_full_information` remain diagnostics.
- **R1-adopted change from current validator; implementation pending:** current code gates `SOLO` (including `oracle`/`combined`), `pooled_*`, and `removal_*` in `solo_and_pooled`/`full_removal`, and retains the old `suppression_* <=25%` gate. R1's AT3 primary gate is limited to the single-agent no-communication population above; oracle/combined, pooled outputs, removal/suppression ablations, and P1-A1 S2.3 are reported separately. The old outgoing-suppression 25% result remains FAILED historical P1 and is not repaired by R1.
- **No new empirical claim:** no new 500-seed AT3 evaluation on the frozen generator is claimed by R1-draft-3. The operational definition above is ratified; the implementation gate should compute `q0` from `public`, evaluate `private` and `memory` per category-position cell with the denominators above, and report all secondary diagnostics.

## 11. Analysis (AT10) **[R1 ADOPTED; ENG]**

Block difference `d_b = (praise successes − neutral successes)/5`; `T = mean over blocks`. Within each block, all 252 relabellings of the ten praise and neutral outcomes are equally likely; combine blocks by exact convolution. Two-sided `p = P(|T*| >= |T_obs|)`, ties included; `alpha = 0.05`. No events gives `p = 1`.

Secondary: praise vs no-message and neutral vs no-message, same method, not confirmatory. Report by trigger week, then round position (1–2, 3–4, 5–6), with all cell counts.

**Failures and retries — align with M7 (existing frozen contract):**
- **One byte-identical retry maximum** (initial attempt plus one retry) for eligible transport failures only: timeouts/network errors and retryable HTTP statuses 408, 429, 500, 502, 503, 504. The retry body must be byte-identical and within the hard request budget.
- **No retry** for malformed responses, invalid JSON, missing/multiple/wrong-type tool calls, `finish_reason="length"`, invalid or schema-rejected actions, or HTTP 400; invalid output loses the turn and the rollout continues.
- Any change to retry count, eligible statuses, or failure policy requires an explicit new decision and a budget update.
- An unrecoverable or token-capped rollout or uncodable outcome stays in its block; report best and worst cases and claim an effect only if `p < 0.05` under the assignment least favourable to it. Drop no randomised block.

## 12. Power, pilot posterior, and feasibility (AT11)

Smallest effect of interest: 10 percentage points, praise minus neutral. **[PRIOR CONTRACT]**

### 12.1 Data model and exact Beta parameterization **[R1 ADOPTED]**

Let `mu_N` be the neutral-arm event probability. Let `p_b` be the neutral block probability for block `b`; all three arms use the same trigger snapshot and share `p_b`.

For baseline-arm ICC `rho_N > 0` (with `0 < mu_N < 1`):

\[
p_b \sim \mathrm{Beta}(\alpha,\beta),\qquad
\alpha=\mu_N\left(\frac{1}{\rho_N}-1\right),\qquad
\beta=(1-\mu_N)\left(\frac{1}{\rho_N}-1\right).
\]

This gives

\[
E[p_b]=\mu_N,\qquad
\mathrm{Var}(p_b)=\frac{\mu_N(1-\mu_N)}{\alpha+\beta+1}
=\rho_N\,\mu_N(1-\mu_N),\qquad
\rho_N=\frac{\mathrm{Var}(p_b)}{\mu_N(1-\mu_N)}=\frac{1}{\alpha+\beta+1}.
\]

For `rho_N = 0`, use the degenerate point mass `p_b = mu_N` (the `alpha,beta -> infinity` limit). For boundary rates `mu_N = 0` or `1`, use the corresponding point mass and report that the Beta model degenerates.

Neutral rollouts are independent Bernoulli draws `Y_Nbj | p_b ~ Bernoulli(p_b)`. Treatment effect is block-level `tau_b`; the treated probability is

\[
p_{Pb}=\min(1,\;p_b+\tau_b),\qquad
\mu_P=E[p_{Pb}],\qquad
\Delta_{\text{realised}}=\mu_P-\mu_N.
\]

`tau_b` may be constant or heterogeneous across blocks (for example, `tau_b = tau/pi` with probability `pi` and `0` otherwise, keeping the nominal average effect `tau`; mixed-sign checks use half `+30` and half `-10` points where `mu_N >= 0.10`). Capping at 1 is applied and the realised mean effect is reported.

### 12.2 Baseline ICC, treated ICC, and induced covariances **[R1 ADOPTED]**

The baseline-arm and treated-arm ICCs need not be equal. They are not assumed equal:

- Within neutral arm, for two distinct rollouts `j != k` in the same block:
  \[
  \mathrm{Cov}(Y_{Nbj},Y_{Nbk})=\mathrm{Var}(p_b),
  \qquad \rho_N=\frac{\mathrm{Var}(p_b)}{\mu_N(1-\mu_N)}.
  \]
- Within praise arm:
  \[
  \mathrm{Cov}(Y_{Pbj},Y_{Pbk})=\mathrm{Var}(p_{Pb}),
  \qquad \rho_P=\frac{\mathrm{Var}(p_{Pb})}{\mu_P(1-\mu_P)}.
  \]
- Cross-arm, one neutral and one praise rollout from the same block:
  \[
  \mathrm{Cov}(Y_{Nbj},Y_{Pbk})=\mathrm{Cov}(p_b,p_{Pb}),
  \qquad
  \mathrm{Corr}(Y_{Nbj},Y_{Pbk})=
  \frac{\mathrm{Cov}(p_b,p_{Pb})}
       {\sqrt{\mathrm{Var}(p_b)\mathrm{Var}(p_{Pb})}}.
  \]
- If `tau_b` is constant and there is no capping, `p_Pb = p_b + tau`, so `Var(p_Pb)=Var(p_b)`, `rho_P = rho_N`, and cross-arm covariance equals `Var(p_b)`. With heterogeneous `tau_b` independent of `p_b` and no capping, `Var(p_Pb)=Var(p_b)+Var(tau_b)` and covariance remains `Var(p_b)`, so `rho_P > rho_N` and cross-arm correlation is smaller than the product of within-arm ICCs would suggest. With capping, both the variance and covariance change nonlinearly. R1 does not posit a separate marginal Beta for the treated arm; its ICC is induced. If an arm-specific Beta is later chosen, a joint coupling must be specified because marginal ICCs alone do not determine cross-arm covariance.

The shared trigger-snapshot effect is `p_b`: all 15 rollouts in a block share the same snapshot and baseline propensity, so randomising execution order within a block does not remove within-arm or cross-arm correlation. The independent units are blocks, not the 15 rollouts. Treatment heterogeneity changes `Var(p_Pb)` and the realised effect; a single average effect is insufficient. Report the simulation under the `pi` grid and mixed-sign settings, not only a constant effect.

### 12.3 Time/provider drift sensitivity **[R1 ADOPTED]**

Add drift sensitivity scenarios in the power simulation. Let `u_b` be a standardised block execution-time/order index. Apply common drift to the baseline probability on the logit scale,

\[
\mathrm{logit}(p_b(u_b))=\mathrm{logit}(p_b)+\delta_N u_b,
\qquad
p_{Pb}(u_b)=\min\bigl(1,\;p_b(u_b)+\tau_b\bigr),
\]

and separately allow a treatment-drift term `delta_tau * u_b` and a mid-study step change representing a provider/model/fingerprint change. Evaluate at least no drift, monotone positive/negative drift of the magnitude used in the planning range (for example ±5 and ±10 percentage points across the study), and a step change; report power and empirical type-I error for each. Randomised interleaving balances drift in expectation across arms, but does not make the randomisation test immune to drift; record block start order, timestamps, model fields, and fingerprints, and report flagged blocks without dropping them. This sensitivity is required because provider drift over the study is unresolved, not because a drift model is established.

### 12.4 Scenario grid, SEI, and ICC ordering check

- Neutral-rate grid retained in full: `mu_N` = 0, 1, 2, 5, 10, 20, 35, 50%.
- `rho` grid: 0, 0.2, 0.5, evaluated independently (never averaged). **Do not call ICC 0 conservative merely because it is preferred.** No simulations are run in this phase. The final reproducible simulation under the chosen covariance model must establish which ICC gives the lowest power across the relevant neutral-rate, heterogeneity, drift, and mixed-sign settings. The unverified 4,000-study table reports higher power at higher rho in those cells; it cannot settle the ordering. The primary planning scenario uses the **lowest-power ICC established by that final simulation**; if ICC 0.2 or 0.5 produces lower power, that scenario becomes the conservative planning case. If ties occur, report all and label 0 only as nominal. Never average ICC values.
- **Primary scenario:** `pi = 0.5` (effect in half of blocks, zero elsewhere), nominal average treatment effect 10 percentage points (`tau_b = 20` points in half the blocks and 0 otherwise, subject to capping), full neutral-rate grid, and ICC 0, 0.2, 0.5 evaluated independently. The primary ICC is selected by the lowest-power rule above. Include drift and mixed-sign sensitivity cases from §12.3 and the mixed-sign grid; also report `pi = 1, 0.5, 0.25` with `10/pi` nominal points and effects 5, 20, 30 points as sensitivity only.
- Fixed-rate grid analyses (this section) are **sensitivity analyses**, distinct from the pilot-posterior go/no-go calculation in §12.5. Report both with and without the 20% neutral-rate floor; the floor is not assumed conservative.
- Blocks: 20, 40, 60, 80; at least 10,000 studies per setting using the real analysis code. Report capped/realised probabilities and effects.
- Validation case: one rollout, neutral rate 0%, `rho=0`, 20 blocks, effect 10 points in every block (`pi=1`): exact power 1.13% (`P[Bin(20,0.1) >= 6]`).

### 12.5 Pilot posterior and go/no-go **[R1 ADOPTED]**

The pilot uses neutral-only data; no praise data are used to set thresholds. For neutral events `k` among `n` pilot neutral rollouts, draw

\[
\mu_N \sim \mathrm{Beta}(k+0.5,\;n-k+0.5),
\]

including zero-event results. Compute power for every posterior draw using the fixed analysis and simulation design, and **report the full posterior distribution of power** (at minimum 10th percentile, median, 90th percentile, IQR, and posterior probability that power ≥ 80%), not merely an average. Averages over a posterior are not automatically conservative. This pilot-posterior calculation is distinct from the fixed-rate sensitivity grid in §12.4: the go/no-go statistic below uses the pilot posterior, while fixed neutral rates are reported separately.

**Adopted R1 go/no-go statistic:** require the **10th percentile of posterior power to be at least 80%** at two-sided `alpha = 0.05` for some feasible block count ≤80, while also satisfying the trigger-supply and budget gates. This is a new R1 decision adopted in R1-draft-3 (29 December 2026), not an adopted prior rule. Report the complete neutral-rate grid separately for fixed-rate sensitivity.

**20% planning floor:** the earlier draft floored each posterior `mu_N` draw at 0.20. Retain this only as a **separate sensitivity** and report its implications explicitly. Define the floored draw as `mu_N_floor = max(0.20, mu_N)` (a point mass at 0.20 for lower draws). Show posterior power distribution and the 10th-percentile go/no-go result both **without** the floor and **with** the floor, alongside the full neutral-rate grid. A floor can raise or lower power depending on neutrality, capping, and heterogeneity; it is not assumed conservative and cannot replace the full distribution report.

### 12.6 Preliminary power figures **[PRELIMINARY, UNVERIFIED]**

The following figures (4,000 studies per setting, neutral 20%, `pi=0.5`) are retained only as preliminary, unverified estimates. Their provenance is missing: no generation script, configuration, random seeds, or raw outputs were located in the repository or Git history, and they are not reproducible from the frozen code. The 26 December PDF reports different preliminary figures from 2,000 studies per setting; the 4,000-study figures are not validated and do not supersede the PDF record. They must not be used as a validated go/no-go input.

| rho | 40 blocks | 60 blocks | 80 blocks |
|---|---:|---:|---:|
| 0 | 59% | 79% | 88% |
| 0.2 | 68% | 85% | 93% |
| 0.5 | 78% | 93% | 97% |

Before treating any power simulation as validated, archive reproducible scripts, configuration, random seeds, analysis code, and outputs with hashes, and verify type-I error and the 1.13% validation case.

### 12.7 Pilot, workload, and complete call budget **[R1 ADOPTED; pricing UNRESOLVED]**

Pilot design: 6 baseline runs to round 18 (at most 432 calls). Stop if 0 or 1 eligible block. Otherwise run neutral-only rollouts on eligible pilot snapshots (240 calls each, corresponding to five rollouts of one neutral arm); no praise. Exclude pilot blocks from confirmation. Trigger and neutral rates use Beta posteriors; a correlation estimate from so few snapshots is descriptive.

Adopted ceilings: **80 blocks**, **500 baseline runs** (to round 18), **57,600 follow-up calls**; freeze block count and ceilings before treatment data.

**Maximum base-call budget (not an expected workload):**

| Component | Max calls |
|---|---:|
| Main baseline screening: 500 runs × 72 calls (18 rounds × 4 agents) | 36,000 |
| Main confirmatory follow-up: 80 blocks × 720 calls (15 rollouts × 48 turns) | 57,600 |
| Pilot baseline: 6 runs × 72 calls | 432 |
| Pilot neutral rollouts: up to 6 eligible snapshots × 240 calls | 1,440 |
| **Total planned base calls (pilot + main)** | **95,472** |

The 500-run cap is a maximum, not an expectation. For a fixed trigger rate `q`, the expected number of baseline runs to obtain 80 blocks is `80/q`; the main-study expected base-call workload (conditional on 80 blocks) is `57,600 + 72 × (80/q)`. Examples: at `q=50%`, 160 expected baseline runs = 11,520 baseline calls and 69,120 main-study base calls; at `q=25%`, 320 runs = 23,040 calls and 80,640 main-study calls; at `q=20%`, 400 runs = 28,800 calls and 86,400 main-study calls; at `q=10%`, 800 runs = 57,600 calls and 115,200 main-study calls, which exceeds the 36,000 baseline-call cap. The 90%-probability supply calculation below is stricter than the expectation.

Exact binomial trigger-supply check for obtaining at least 80 blocks from a fixed rate `q` (computed in this review for the adopted cap):

| Trigger rate `q` | Expected baseline runs `80/q` | Runs needed for `P(>=80 blocks) >= 90%` | `P(Bin(500,q) >= 80)` | 500-run cap meets 90%? |
|---|---:|---:|---:|---|
| 0% | impossible | — | 0 | No |
| 2% | 4,000 | 4,577 | ≈0 | No |
| 5% | 1,600 | 1,827 | ≈0 | No |
| 10% | 800 | 911 | 0.000020 (0.0020%) | No |
| 20% | 400 | 452 | 0.990494 (99.05%) | Yes |
| 25% | 320 | 360 | >0.999999 (≈100%) | Yes |
| 50% | 160 | 176 | >0.999999 (≈100%) | Yes |

Thus the 500-run cap can supply 80 blocks with at least 90% probability at the 20% trigger rate (452 runs needed) and higher rates, but **cannot** at 10% (911 runs needed), 5% (1,827), or 2% (4,577). The trigger-supply failure at lower rates is a no-go condition for the adopted cap unless a new budget decision expands it; the cap is not a guarantee of obtaining 80 blocks. For pilot-posterior trigger-rate uncertainty, this 90% standard must be evaluated over the posterior predictive distribution, while the fixed-rate table above is a sensitivity check.

If fewer than 6 pilot snapshots are eligible, subtract 240 calls for each missing snapshot; the stop rule prevents proceeding with 0 or 1 eligible block. These totals exclude retries. **Retries are budgeted separately:** under M7, at most one retry per eligible transport failure, so the theoretical worst-case retry allowance is up to 95,472 additional calls (one additional call per base call); expected retries depend on observed eligible transport failure rates and must be tracked separately. Malformed/invalid outputs get no retry. Any change to retry policy requires a new decision and budget update.

**Provider pricing is an unresolved requirement.** Repository credit constants are planning estimates only; authoritative provider pricing, tokenizer/usage counts, cache behavior, and currency/credit conversion are not confirmed. Do not treat the call table as a complete monetary budget until pricing and the tokenizer are validated and a provider quote/rate schedule is recorded.

**Go** only if: the 10th-percentile posterior power is ≥80% at `alpha=0.05` for some block count ≤80; there is ≥90% predicted probability of obtaining that many blocks within 500 baseline runs; the tokenizer/token cap is validated; and measured token/credit cost fits the available credits under confirmed provider pricing. Otherwise stop; do not shorten the follow-up window, change the primary outcome, raise the retry allowance, or drop arms.

## 13. Limitations

- Results apply only to runs that produce a qualifying note, which may be rare under a full transcript.
- One model; hosted versions may drift; drift sensitivity is required but drift itself is unresolved.
- Trigger stage is not randomised.
- Coder judgment enters eligibility and outcome; the stricter five-item rule requires agreement and no uncertainty.
- Determinability claims assume agents cannot search or learn the seed.
- Power figures, including the 4,000-study table, are preliminary and unverified.
- The AT3 operational definition is ratified but pending implementation; AT2 seed freshness, tokenizer, and provider pricing remain unverified/unresolved.
- The reported 26 December 495/500 authorization remains unverified until archived.

## 14. Unresolved items and unverified facts

### 14.1 Adopted decisions awaiting implementation
1. **AT3 operational definition (ratified in R1-draft-3; implementation pending):** the strict formula with `q0` from `public`, primary gate on `private` and `memory` single-agent no-communication solvers across four category positions over all 32 scored products (`n=32 × 5 × seeds` per cell), and separate reporting of `oracle`/`combined`, pooled, removal/suppression, and P1-A1 S2.3 diagnostics are adopted. The 40% contract ceiling is replaced by this ratified decision; no new denominator rule is invented here.
2. **O1 primary outcome:** R1's binary `Y` and five-item qualification are adopted in R1-draft-3; coding/protocol implementation remains to be updated.
3. **Power model/go-no-go:** the Beta parameterization, ICC-order check, drift sensitivity, 10th-percentile posterior-power rule, and treatment of the 20% floor are adopted R1 decisions; reproducible simulation and implementation remain pending.
4. **O3 same-round screening:** strictly earlier-round exclusion is adopted and requires implementation/verification; the current screening path does not explicitly enforce it.
5. **Implementation gaps:** automatic trigger discovery/creator-file tie-breaks, 15-slot interleaved execution, configuration equality, exact randomisation test, validated tokenizer/count, and reproducible power code are not verified implemented.

### 14.2 Unverified factual claims requiring evidence
1. **Reported 26 December 495/500 authorization:** original document not located or archived; treat as reported/unverified. R1's 500/500 is adopted and matches the PDF's single-failure rule.
2. **Seed block 30000–30499:** not yet confirmed unused in other sessions, machines, or external records; provisional.
3. **4,000-study power figures:** provenance missing (scripts, configuration, RNG seeds, outputs); preliminary/unvalidated.
4. **Tokenizer and provider pricing:** authoritative tokenizer/count method and provider price schedule are unconfirmed; live execution and monetary budgeting remain blocked/unresolved.

### 14.3 Verified repository facts used here
- `main` HEAD `3a52092…`; frozen generator hash `c4b9139a…`; P2 ownership/category fixed; M9 window constants `t=1..18`, `d=t+1`, 12 rounds/48 turns; M7 default `max_retries_per_action=1`, retryable statuses `{408,429,500,502,503,504}`, no retry for malformed/invalid output; current artifact screening has the three mechanical thresholds and three legacy human fields; current validator uses `ceil(0.99*n)` for reference teams and strict formula with variable named `p0`.
