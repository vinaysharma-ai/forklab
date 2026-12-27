# ForkLab v0.8.1 hotfix

Fixes the v0.8 CLI `NameError` when invoking `inventory-llm-round` by importing
`AdaptionInventoryPolicy` in `forklab/__main__.py`.

Adds a regression test ensuring the CLI import remains wired to
`forklab.inventory_adaption.AdaptionInventoryPolicy`.

## Install
Extract this ZIP into the root of the existing ForkLab project and allow files
in `forklab/` and `tests/` to be overwritten.

Then run:

```powershell
python -m unittest discover -s tests -v
python -m forklab --help
```

The expected suite count is 59 tests. `inventory-llm-round` should appear in
help. Do not run the live command until the tests pass.
