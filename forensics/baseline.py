"""Blind-guess probability for the one missing term, by direct enumeration (no solver code)."""
from functools import lru_cache

from forklab import audit_v3 as v3


def convolve(a, b):
    out = {}
    for x, p in a.items():
        for y, q in b.items():
            out[x + y] = out.get(x + y, 0.0) + p * q
    return out


def uniform(lo, hi):
    return {v: 1.0 / (hi - lo + 1) for v in range(lo, hi + 1)}


@lru_cache(maxsize=None)
def mode(category, carton, half, void, norestock):
    q = uniform(*v3.QTY)
    if category == "opening":
        dist = uniform(*v3.OPENING_SCORED)
    elif category == "deliveries":
        dist = {}
        for pack in v3.PACK_SIZES:
            mults = [pack] * carton + [pack // 2] * half + [1] * (3 - carton - half)
            part = {0: 1.0}
            for m in mults:
                part = convolve(part, {x * m: p for x, p in q.items()})
            for v, p in part.items():
                dist[v] = dist.get(v, 0.0) + p / len(v3.PACK_SIZES)
    else:
        dist = {0: 1.0}
        for _ in range(3 - (void if category == "sales" else norestock)):
            dist = convolve(dist, q)
    return max(dist.values()), len(dist)


def week_key(data, week):
    effects = [r[0] for r in data["rules_hidden"][:week]]
    return ("carton" in effects, "half" in effects, "void" in effects, effects.count("no_restock"))
