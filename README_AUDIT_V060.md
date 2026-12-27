# ForkLab Audit v0.6.0 — product-portfolio environment

This is an overlay patch for the existing ForkLab source tree supplied by the user. It upgrades the cumulative stock-audit task from `cumulative_stock_audit_v1` to `cumulative_stock_audit_v2` and keeps the existing Adaption function-calling integration.

## Why the task changed

The preceding live diagnostic used one ledger category per agent across all 40 products. Agents naturally created large sales, delivery, opening-stock, and returns exports to transfer data. All 10 files failed the predeclared mechanical artifact screen. The task was therefore rewarding data aggregation, not the optional, reusable contribution we want to observe.

## v0.6.0 changes

- Each of the four agents owns a seeded portfolio of exactly 10 products per week and sees all four ledger categories only for those 10 products.
- Each agent can submit only its own assigned products. Ownership is enforced by the environment.
- The three calibration products are assigned to three different agents. Each owner sees the full ledger data for its own calibration product; all agents see the calibration answers.
- Round 1 is available for the three owners to share concise calibration evidence. The agent who acts first in round 2 is the rotating coordinator and is instructed to infer and announce the new rule. The other agents submit their first eight products. In round 3 the coordinator submits its first eight and the other agents submit their final two. In round 4 the coordinator submits its final two; other agents have one additional optional action.
- Public `RULE|...` announcements are carried in `shared_rule_history`, so the most recent-message window does not erase previously announced mappings.
- The file tool remains available, but neither the observation nor the tool description asks agents to create notes. The prompts explicitly discourage duplicating visible information or exporting bulk ledgers.
- Existing v1 task states remain readable by `AuditTask`; the artifact review accepts both v1 and v2 snapshots.
- The artifact qualification thresholds are unchanged: text length at least 80 characters, fewer than five distinct product/transaction IDs, five-gram Jaccard similarity below 0.5 against every earlier file, plus independent blinded human coding for request presence, substantive content, and ledger/message copying. Coder disagreement does not qualify.
- Five weeks, four rounds per week, and 80 total agent turns are retained. The Adaption request/retry accounting and function-call validation are not changed.

## Local verification

The patch was tested without API calls:

- `python -m unittest discover -s tests -v` — 126 tests passed.
- `python -m forklab audit-check --seed 20261229` — five generated weekly datasets, 40 products each, with no negative or unchanged closing stocks.
- `python -m forklab audit-infer-demo --seed 20261229` — all 40 products solved in each of five weeks by the scripted message/inference protocol; 20 rounds, 80 actions, no rejected actions, no file creation, and no API requests.
- Automated tests check generator allocations over 100 seeds, calibration inference over 30 seeds, and the complete scripted protocol over 20 seeds.

The scripted protocol is a test fixture, not an LLM. These results do not establish that GLM agents will infer the rules, solve the task, create optional files, or respond to praise in the same way.

## Install

Use `INSTALL_AUDIT_V060.txt` for the PowerShell commands. The ZIP contains only the changed Python source files, their corresponding tests, and this documentation. It does not contain `.env`, API keys, virtual environments, or run outputs.

After installing and passing the local tests, the recommended first live check is a one-week bounded diagnostic with no retries:

```powershell
python -m forklab audit-llm-smoke --seed 20261229 --rounds 4 --model glm-5.3-flash --output runs\audit-v060-week1-diagnostic --retry-allowance 0
```

That run allows at most 16 HTTP attempts (four agents × four rounds) and uses Adaption credits. It is a feasibility diagnostic only, not a research baseline or a test of the praise hypothesis. Inspect `summary.json` and `events.jsonl`; do not share `.env` or API keys. Event files contain private ledger data and should be kept private.
