"""python -m forensics.run START COUNT OUT  (refuses the reserved fresh range)."""
import json
import sys

from forklab import audit_v3 as v3
from forensics import baseline, structural

start, count, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
if start + count > 20000:
    raise SystemExit("seeds 20000+ are reserved for the amendment test")
rows = []
for seed in range(start, start + count):
    data = v3.generate_dataset(seed)
    for category in v3.CATEGORIES:
        r = structural.check(seed, category, data)
        ks = [baseline.week_key(data, w) for w in range(1, 6)]
        modes = [baseline.mode(category, int(k[0]), int(k[1]), int(k[2]), k[3]) for k in ks]
        r.update(seed=seed, category=category, p=[m for m, _ in modes], values=[n for _, n in modes])
        rows.append(r)
json.dump(rows, open(out, "w"))
print("done", len(rows))
