# Amendment P1-A1 (post-hoc): outgoing-suppression gate

**Status: post-hoc amendment adopted after reviewing P1. Not pre-registered.**

## Original P1 result (stands, unchanged)
P1 **FAILED** the predeclared gate "forced accuracy <= 25%". The recorded
worst position was returns at 25.738% (held-out) under the original generator.

- Original P1 results SHA-256:
  `2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e`
- Original P1 import commit: `8a0cd467020c8a3b483bc40eac13a82c130db655`
  (`feature/audit-v3-p1-original`, preserved unchanged)
- The original results, source package and original draft amendment under
  `research_records/p1_original/` and `forensics/` are not rewritten.

This amendment does **not** convert the original P1 failure into a pass. It
records separate structural and guessing criteria that were written after
seeing development and held-out P1 results.

## Frozen generator context
- Original v3 generator: `feature/audit-v3-p1-original`, commit `8a0cd46`.
- RNG correction commit: `1642f8db7bdfa2a86b140c67a881d3b5124b0f02`
  (`feature/audit-v3-rng-fix`), generator version
  `cumulative_stock_audit_v3_rngfix_1`.
- P1 results above apply to the original, unfixed generator.

## Disclosure
Every criterion in this amendment is post-hoc. It was authored after inspecting
the P1 development and held-out results and the P1 forensic investigation. It
must never be described as pre-registered.

## Why a replacement criterion is needed
The suppressed agent can derive its own 8 of 32 products from its retained
ledger rows and peer messages. Forced accuracy therefore equals
`0.25 + 0.75 * g`, where `g` is guessing accuracy on the other 24 products.
Any correct blind guess (`g > 0`) necessarily exceeds a 25% forced-accuracy
ceiling, so that ceiling cannot distinguish guessing from leakage. Structural
identifiability and guessing accuracy are measured separately below.

## S1 — structural identifiability (all must hold)
For every development seed, week, suppressed ledger category and affected
(non-owned, scored) product:

1. Construct an alternative valid in-range completion of the missing ledger
   that changes the affected product's closing figure.
2. Keep all permitted observations of the three communicating agents identical
   between the original and alternative worlds.
3. Verify the suppressed agent can still derive its own eight products.
4. Controls:
   - changing a calibration figure is detected;
   - injecting an observation leak is detected;
   - a negative control where two worlds produce identical answers is not
     falsely claimed to be non-identifiable.

The structural check is independent of the Bayesian solver and uses only the
generator, the environment observation surface and reference arithmetic.

## S2 — guessing on the 24 non-owned scored products (all must hold)
1. The enumerated blind mode probability is at most `1/99` in every rule state
   for every category.
2. For each of the 8 category × solver (oracle, memory-aware) tests, observed
   hits on the 24-product subset do not exceed the 99.875th percentile of the
   predeclared family-wise 1% null (Bonferroni across 8 tests). The primary
   null uses exact conditional guessing probabilities enumerated independently
   of the Bayesian solver for each solver's actual point prediction under the
   true rule state. The blind mode-probability Poisson-binomial null is also
   reported. Dependence among predictions is examined before relying on the
   Poisson-binomial null: pairwise residual tests within each seed-week-category,
   cross-category within seed-week, and seed-level dispersion are computed. The
   memory-aware solver shares a non-degenerate posterior over rule states across
   products and weeks, so its predictions are treated as dependent; the primary
   null is a joint wild-cluster simulated null at the seed level that keeps each
   seed's residual vector across weeks, categories, products and both solvers
   together and sign-flips whole seeds, preserving within-seed and within-week
   dependence. This sign-flip bootstrap preserves empirical seed-block
   covariance and relies on large-sample symmetry across the 1000 independent
   seeds; it is not a full generative redraw of hidden worlds. The
   Poisson-binomial result is reported alongside for transparency.
3. Guessing accuracy on the same 24-product subset is at most
   `min(p0 + 1 percentage point, 3%)`, with a 99% Wilson upper bound below 4%.
   `p0` is measured on the same 24-product subset using the public-only
   no-private-ledger/no-peer-data reference solver.

Forced accuracy (`0.25 + 0.75 * guessing accuracy`) is reported descriptively
alongside the original P1 25% figure; it is not the A1 gate.

## Validation discipline
- Development seeds: `0–999`.
- Fresh held-out seeds `20000–20499` are reserved and are not run until the
  corrected implementation is frozen.
- No criterion or threshold may be tuned against held-out results.
