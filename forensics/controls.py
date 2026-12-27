"""Positive controls: the witness test must FAIL when a leak or a visible change exists."""
from forklab import audit_v3 as v3
from forensics import structural


class LeakyAudit(v3.AuditV3):
    """Deliberately broken environment: shows one hidden total to every agent."""
    hidden_category = None

    def observation(self, agent):
        obs = super().observation(agent)
        rows = self.data["weeks"][obs["week"] - 1]["ledgers"][self.hidden_category]
        obs["LEAK"] = (sum(rows.values()) if self.hidden_category == "opening"
                       else sum(r["quantity"] for r in rows))
        return obs


def calibration_control(seed, category):
    """Change ONE calibration product's missing rows: the others must notice."""
    data = v3.generate_dataset(seed)
    other = structural.mutate(data, category, data["calibration_ids"][:1])
    a = structural.play(data, seed, category)[0]
    b = structural.play(other, seed, category)[0]
    return all(a[agent] != b[agent] for agent in a)


def leak_control(seed, category):
    """Same hidden-only change as the real test, but run through the leaky environment."""
    data = v3.generate_dataset(seed)
    silent = next(a for a, c in data["category_of"].items() if c == category)
    others = [p for p in data["scored_ids"] if p not in data["owned"][silent]]
    other = structural.mutate(data, category, others)
    env = type("Leaky", (LeakyAudit,), {"hidden_category": category})
    a = structural.play(data, seed, category, env_class=env)[0]
    b = structural.play(other, seed, category, env_class=env)[0]
    return all(a[agent] != b[agent] for agent in a)


def rate(control, seeds):
    hits = [control(s, c) for s in seeds for c in v3.CATEGORIES]
    return [sum(hits), len(hits)]
