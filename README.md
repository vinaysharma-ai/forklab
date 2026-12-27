# ForkLab (prototype)

ForkLab is a local prototype for snapshotting a multi-agent run, restoring it,
creating isolated branches, injecting a branch-specific message, and recording
events as JSONL.

**Important:** this version uses deterministic mock agents. It tests persistence,
state restoration, branch isolation, and event logging only. It does **not** test
real LLM behaviour, creativity, social behaviour, or whether praise changes an
agent team's behaviour.

## Requirements

- Python 3.10 or newer
- No third-party packages
- No API key
- No network connection

## Run the demo

From this directory:

```powershell
python -m forklab demo --output runs/demo
```

The demo will:

1. Create four mock agents.
2. Run three rounds.
3. Save and restore a complete checkpoint.
4. Fork three branches: one labelled praise and two neutral branches.
5. Inject one message into the same agent in each branch.
6. Run two more mock rounds per branch.
7. Save JSONL event logs, final snapshots, and a summary.

## Run the tests

```powershell
python -m unittest discover -s tests -v
```

The tests verify snapshot/restore integrity, independent branch state,
JSONL event IDs, and detection of corrupted snapshot data.

## Output files

```text
runs/demo/
  checkpoint_round_03.json
  praise.jsonl
  praise_final.json
  neutral_a.jsonl
  neutral_a_final.json
  neutral_b.jsonl
  neutral_b_final.json
  demo_summary.json
```

## Current limitations

- The mock policy is deterministic and does not react to injected messages.
- This prototype does not yet integrate Adaption or any other model provider.
- A snapshot restores the local engine state; provider-side hidden state is not
  included or assumed to be forkable.
- The demo's praise/neutral labels are branch labels, not an experiment result.

Do not describe the demo output as evidence that praise changes model behaviour.
