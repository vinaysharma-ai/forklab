From the repository root (needs numpy):
  python -m unittest forensics.test_suppression_forensics   (2 expected failures = known flaws)
  python -m forensics.run START COUNT OUT.json              (refuses seeds 20000+)
decompose.py reads the archived per-seed run records, which are not included here (checksums are).
The *.json files hold the results of this investigation.
