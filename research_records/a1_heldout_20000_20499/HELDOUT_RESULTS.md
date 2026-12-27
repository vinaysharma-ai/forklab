# P1-A1 Fresh Held-Out Evaluation: seeds 20000–20499

**Status:** Recorded (not committed). **Decision: A1 PASS.**
The original P1 25% forced-accuracy gate remains FAILED under the original
generator and is preserved unchanged; this evaluation applies the post-hoc
Amendment P1-A1 structural and guessing criteria only.

## Frozen code identity
- Branch: `feature/audit-v3-a1-validation`
- HEAD commit: `0d17b550e82d8106dc5b9d18fa3f45ecc0c4e08c`
- Original P1 branch commit: `8a0cd467020c8a3b483bc40eac13a82c130db655`
- RNG correction commit: `1642f8db7bdfa2a86b140c67a881d3b5124b0f02`
- Original P1 results SHA-256:
  `2e4c2f5cd9a539a6627cb9c7a9153003a3171fc1b31837bddf0e06b12008787e`

Source hashes (identical to committed code):
- `forklab/audit_v3.py`: `c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825`
- `forklab/audit_v3_reference.py`: `40e15d720db932740c82c0fb6f5d34cc0e5b7479bd0628005003e9f9defbbfb1`
- `forklab/audit_v3_adversary.py`: `eb6642872606106baf953f834c1a24e092162f834aa9b1ab65f605b3ec60101a`
- `forensics/structural.py`: `518998b5438eeaf44d9e64909213ca9abec138cd2e42ae742c79a12081913b53`
- `forensics/a1_structural.py`: `218568c0e73164437ab980a754a337e4160b1263a0cb5f8572361b2e7109c451`
- `forensics/a1_guessing.py`: `a100c36a9dac3628bf1bc14c908cfbf5ec0dc924aaa55ec7c07bc971fcde5997`

## Execution
- Seeds 20000–20499 were not previously used in any result file.
- The existing validation CLI seed-range guard was left unchanged. A temporary
  runner outside the repository under `D:\tmp` called the committed validation
  functions.
- Executed sequentially in five chunks of 100 seeds (20000–20099, 20100–20199,
  20200–20299, 20300–20399, 20400–20499), one process at a time.
- Every chunk was verified immediately for JSON validity, 100 records, exact
  seed range, and source-hash match.
- Combined: **500 records, 500 unique seeds, 0 missing, 0 duplicates, 0
  technical failures.**

## Structural identifiability (all gates PASS)
- Witnesses: 240,000/240,000 across 500 seeds (480 per seed).
- Valid in-range completions, closing figure changed, other answers unchanged,
  calibration figures unchanged, peer observations identical: 240,000/240,000
  each.
- Suppressed-agent own-eight derivation: 80,000/80,000 correct (10,000
  seed-category-week windows).
- Calibration-change positive control: 2,000/2,000 detected.
- Injected-leak positive control: 2,000/2,000 detected.
- Negative identical-answer control: 2,000/2,000 same answers and no false
  non-identifiability claim.
- Negative offsetting-completion control: 500/500 available, same answers and
  observations, no false claim (`witness_claim = 0`).

## Guessing validation (all gates PASS)
- Primary null: joint simulated seed bootstrap (memory predictions dependent
  through shared non-degenerate rule posterior; empirical residual dependence
  was not Holm-significant, smallest raw p = 0.0431). Poisson-binomial result
  reported alongside.
- Family-wise control: 8 tests, alpha 0.01, per-test alpha 0.00125, 99.875th
  percentile.
- p0 on same 24-product subsets (n = 60,000 per category): opening 0.001367,
  deliveries 0.001450, sales 0.001500, returns 0.001583; pooled p0 0.001475
  (354/240,000).

| Category | Solver | Hits / n | Accuracy | Wilson99 upper | Ceiling | PB tail | Joint tail | Gate |
|---|---|---:|---:|---:|---:|---:|---:|---|
| opening | oracle | 149 / 60000 | 0.002483 | 0.003065 | 0.011367 | 0.5435 | 0.5361 | PASS |
| opening | memory | 129 / 60000 | 0.002150 | 0.002695 | 0.011367 | 0.5879 | 0.5762 | PASS |
| deliveries | oracle | 183 / 60000 | 0.003050 | 0.003687 | 0.011450 | 0.7953 | 0.7912 | PASS |
| deliveries | memory | 173 / 60000 | 0.002883 | 0.003505 | 0.011450 | 0.7589 | 0.7456 | PASS |
| sales | oracle | 538 / 60000 | 0.008967 | 0.010014 | 0.011500 | 0.6069 | 0.6006 | PASS |
| sales | memory | 510 / 60000 | 0.008500 | 0.009521 | 0.011500 | 0.1553 | 0.1350 | PASS |
| returns | oracle | 615 / 60000 | 0.010250 | 0.011365 | 0.011583 | 0.0476 | 0.0497 | PASS |
| returns | memory | 550 / 60000 | 0.009167 | 0.010225 | 0.011583 | 0.3710 | 0.3638 | PASS |

All `S2_1`, `S2_2` (primary null, Poisson-binomial, joint null, blind
Poisson-binomial), and `S2_3` gates passed.

## Recorded files
- `summary.json` — complete combined A1 summary
- `chunks/chunk_0.json` … `chunks/chunk_4.json` — all 500 seed records
- `completion.log`, `combine.log`, `chunk_*.runner.log`
- `SHA256SUMS` — checksums for all recorded result artifacts
