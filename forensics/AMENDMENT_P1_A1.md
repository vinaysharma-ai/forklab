# Amendment P1-A1: outgoing-suppression gate

**Status: DRAFT. Not adopted and not tested on fresh seeds.**

## Original result (stands)
P1 FAILED the predeclared gate "forced accuracy <= 25%" (worst 25.738%, returns).
This amendment does not change that result.
Original results file SHA-256: 2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e

## Disclosure
Every threshold below was written after seeing development and held-out results.

## Why
The suppressed agent derives its 8 of 32 figures, so forced accuracy is 0.25 + 0.75g,
where g is accuracy on the other 24. Any lucky guess (g > 0) breaks a 25% ceiling.

## Definitions
- Determinable: every completion consistent with an agent's information gives the same figure.
- Forced accuracy: share correct when every figure must be answered, guesses included.

## Replacement for this gate only
All other P1 gates are unchanged.

S1, structural (all must hold)
1. For every seed, week, suppressed category and non-owned product: a second in-range
   completion with a different figure.
2. The three communicating agents' observations are identical across both worlds.
3. The suppressed agent derives its own 8 from its observations.
4. Positive controls (changed calibration product, injected leak) are detected in every case.

S2, guessing on the 24 (all must hold)
1. Enumerated blind probability is at most 1/99 in every rule state.
2. For each category and solver (oracle, memory): hits do not exceed the 99.875th percentile
   of the Poisson-binomial distribution of the enumerated probabilities (1% family-wide).
3. Accuracy <= min(p0 + 1 point, 3%), with Wilson 99% upper bound < 4%.

## Threat model
Agents have no code execution and are not told the seed. Live seeds are drawn secretly from a
large random range. With a public generator and a small seed range, figures ARE determinable.

## Validation procedure
1. Decide on the two generator stream flaws first (below).
2. Commit code and this amendment.
3. Run all P1 gates once on seeds 20000-20499. Report the old 25% figure alongside.
4. No tuning on those seeds. A failure stands.

## Open decision: generator stream flaws (not fixed)
- One stream shuffles sales, deliveries and returns rows.
- One per-product stream draws all four categories.
Recommended: fix as a separately recorded generator change before step 2. It is not a way of
passing this gate. The P1 results above apply to the unfixed generator.
