# AT2 frozen-generator acceptance namespace: seeds 30000–30499

**Status:** namespace reserved by `forklab/audit_v3_at2.py`. **Not executed.**
Seeds 30000–30499 are provisionally reserved for the R1 AT2 validation block;
external seed freshness must be confirmed by the maintainer before running the
full 500-seed block.

Frozen generator identity:

- Environment: `cumulative_stock_audit_v3`
- Generator version: `cumulative_stock_audit_v3_rngfix_1`
- `forklab/audit_v3.py` SHA-256:
  `c4b9139a7098db60cb5f8d3ca3b18e1fb2b355ee1101476c66966e850d9f7825`

Planned runner commands (run only after freshness confirmation):

```text
python -m forklab.audit_v3_at2 run --start 30000 --count 100 --out-dir research_records/at2_frozen_generator_30000_30499
python -m forklab.audit_v3_at2 combine --start 30000 --count 500 --out-dir research_records/at2_frozen_generator_30000_30499
```

Chunks can be run in any order; existing valid per-seed files are resumed
without duplication. The combined namespace will contain per-seed JSON files
(`seeds/seed_XXXXX.json`), chunk indices (`chunks/chunk_*.json`),
`summary.json`, `completion.log`, and `SHA256SUMS`. No results have been
generated in this namespace yet.
