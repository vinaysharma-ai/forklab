# ForkLab cumulative stock-audit environment v0.1.1

This is a narrow correction to the offline v0.1 environment. It makes no model or network calls and does not change the CLI, runner, event schema, or existing inventory environment.

## Fix in v0.1.1

The sales generator now explicitly distinguishes two cases:

1. **Repeated transaction ID:** an exact duplicate record. It counts once.
2. **Same product and same quantity, but a different transaction ID:** a separate real sale. It counts independently.

The generator creates seven exact duplicate copies and five additional real transactions per week. Transaction IDs use compact labels so the ledger remains easier to serialize within the 400-character message limit. The additional real transactions avoid the week-five voided-sale products.

Regression tests check both cases and the 100-seed generator test verifies the distinction across seeds.

## Validation performed

- Full existing test suite: 77 tests passed.
- Generator invariants: checked across 1,000 seeds.
- No negative closing stock.
- No closing stock equal to opening stock.
- Naive arithmetic gets no more than 12/40 products correct in any generated week.
- Same-product/equal-quantity sales with distinct IDs are present.

These tests validate generator properties, not multi-agent inference, task solvability, or the praise hypothesis.

## Install

From `D:\Projects\forklab`, run:

```powershell
Copy-Item .\forklab\audit.py .\forklab\audit.py.v010.bak
Copy-Item .\tests\test_audit.py .\tests\test_audit.py.v010.bak
Expand-Archive -Path "E:\Downloads\forklab_audit_v011_patch.zip" -DestinationPath "D:\Projects\forklab" -Force
python -m unittest discover -s tests -v
python -m forklab audit-check --seed 20261224
```

This patch only replaces `forklab/audit.py` and `tests/test_audit.py`. It does not touch `__main__.py`, your previous runs, the existing API adapter, or your Adaption key.

## Still not implemented

- Scripted message-only solver and independent calibration-inference test.
- Adaption live audit policy.
- Optional-note qualification and coder workflow.
- Audit-specific praise/neutral branch orchestration.

Do not make live Adaption calls yet.
