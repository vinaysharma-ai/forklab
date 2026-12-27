"""ForkLab cumulative stock audit v3: generator and offline environment (stdlib only).

Separate from v0.6.0. No network access, no model calls.
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
import string

VERSION = "cumulative_stock_audit_v3"
GENERATOR_VERSION = "cumulative_stock_audit_v3_rngfix_1"
AGENTS = ("A1", "A2", "A3", "A4")
CATEGORIES = ("opening", "deliveries", "sales", "returns")
PRODUCT_IDS = tuple(f"P{i:02d}" for i in range(1, 36))
N_SCORED, N_CALIBRATION, N_OWNED = 32, 3, 8
WEEKS, ROUNDS = 5, 6
PACK_SIZES = (4, 6, 8)
OPENING_SCORED = (300, 699)
OPENING_CALIBRATION = (1000, 9999)   # wide on purpose: hides rule effects from single holders
QTY = (1, 99)
MAX_TEXT, MAX_TITLE, MAX_FIGURES, MAX_SUBMITS = 400, 60, 8, 2
PUBLIC_RULES = (
    "closing = opening + delivered units - valid sales + restockable returns. "
    "A repeated transaction ID is the same sale and counts once. Some record codes change "
    "what counts: a unit code may mean carton (quantity x pack size) or half carton "
    "(quantity x pack size / 2), two return codes mean not restocked, one sale code means "
    "void. One further code convention takes effect each week and stays in effect."
)


class _DomainStream(random.Random):
    """Random stream that remembers its domain for deterministic sub-streams."""

    def __init__(self, seed: int, name: str, week: int = 0, attempt: int = 0):
        key = f"{VERSION}|{GENERATOR_VERSION}|{seed}|{name}|{week}|{attempt}".encode()
        super().__init__(int.from_bytes(hashlib.sha256(key).digest(), "big"))
        self.domain = (seed, name, week, attempt)


def stream(seed: int, name: str, week: int = 0, attempt: int = 0) -> random.Random:
    """Domain-separated, independent random stream."""
    return _DomainStream(seed, name, week, attempt)


def _field_stream(parent: random.Random, field: str) -> random.Random:
    """Independent child stream for one field within a product/week domain."""
    if not isinstance(parent, _DomainStream):
        raise TypeError("field streams require a stream() object")
    seed, name, week, attempt = parent.domain
    return stream(seed, f"{name}|{field}", week, attempt)


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- arithmetic
def closing_stock(ledgers: dict, pid: str, rules: list) -> int:
    active = {(r[0], r[1]) for r in rules}
    total = ledgers["opening"][pid]
    for row in ledgers["deliveries"]:
        if row["product"] == pid:
            units = row["quantity"]
            if ("carton", row["unit_code"]) in active:
                units *= row["pack_size"]
            elif ("half", row["unit_code"]) in active:
                units = units * row["pack_size"] // 2
            total += units
    seen = set()
    for row in ledgers["sales"]:
        if row["product"] == pid and row["transaction_id"] not in seen:
            seen.add(row["transaction_id"])
            if ("void", row["sale_code"]) not in active:
                total -= row["quantity"]
    for row in ledgers["returns"]:
        if row["product"] == pid and ("no_restock", row["return_code"]) not in active:
            total += row["quantity"]
    return total


def candidate_rules(known: list, codes: dict) -> list:
    """Every (effect, code) that could be the next rule."""
    effects = [r[0] for r in known]
    used = {(r[2], r[1]) for r in known}
    out = []
    for effect, field, capacity in (("carton", "unit", 1), ("half", "unit", 1),
                                    ("no_restock", "return", 2), ("void", "sale", 1)):
        if effects.count(effect) < capacity:
            out += [(effect, c, field) for c in codes[field] if (field, c) not in used]
    return out


def matching_candidates(ledgers: dict, cal_ids: list, figures: dict, known: list, codes: dict) -> list:
    return [cand for cand in candidate_rules(known, codes)
            if all(closing_stock(ledgers, p, known + [cand]) == figures[p] for p in cal_ids)]


def own_view_bounds(category: str, ledgers: dict, pid: str, rules: list) -> tuple:
    """Interval of closing figures compatible with ONE category's rows plus public ranges."""
    active = {(r[0], r[1]) for r in rules}
    effects = [r[0] for r in rules]
    lo_q, hi_q = QTY
    n_sale = 3 - effects.count("void")
    n_ret = 3 - effects.count("no_restock")
    parts = {
        "opening": OPENING_CALIBRATION,
        "deliveries": (3 * lo_q, 3 * hi_q * max(PACK_SIZES)),
        "sales": (-n_sale * hi_q, -n_sale * lo_q),
        "returns": (n_ret * lo_q, n_ret * hi_q),
    }
    if category == "opening":
        v = ledgers["opening"][pid]
    elif category == "deliveries":
        v = 0
        for row in ledgers["deliveries"]:
            if row["product"] == pid:
                m = 1
                if ("carton", row["unit_code"]) in active:
                    m = row["pack_size"]
                elif ("half", row["unit_code"]) in active:
                    m = row["pack_size"] // 2
                v += row["quantity"] * m
    elif category == "sales":
        seen, v = set(), 0
        for row in ledgers["sales"]:
            if row["product"] == pid and row["transaction_id"] not in seen:
                seen.add(row["transaction_id"])
                if ("void", row["sale_code"]) not in active:
                    v -= row["quantity"]
    else:
        v = sum(r["quantity"] for r in ledgers["returns"]
                if r["product"] == pid and ("no_restock", r["return_code"]) not in active)
    parts[category] = (v, v)
    return sum(p[0] for p in parts.values()), sum(p[1] for p in parts.values())


def consistent_for_single_agent(category, ledgers, cal_ids, figures, known, codes) -> int:
    n = 0
    for cand in candidate_rules(known, codes):
        ok = True
        for p in cal_ids:
            lo, hi = own_view_bounds(category, ledgers, p, known + [cand])
            ok = ok and lo <= figures[p] <= hi
        n += ok
    return n


# ---------------------------------------------------------------- generator
def _product_rows(rng: random.Random, pid: str, codes: dict, calibration: bool) -> dict:
    opening_rng = _field_stream(rng, "opening")
    delivery_qty_rng = _field_stream(rng, "delivery_quantity")
    delivery_pack_rng = _field_stream(rng, "delivery_pack_size")
    return_qty_rng = _field_stream(rng, "return_quantity")
    sales_total_rng = _field_stream(rng, "sales_total")
    sales_split_rng = _field_stream(rng, "sales_split")

    lo_o, hi_o = OPENING_CALIBRATION if calibration else OPENING_SCORED
    opening = opening_rng.randint(lo_o, hi_o)
    pack = delivery_pack_rng.choice(PACK_SIZES)
    deliveries = [{"product": pid, "quantity": delivery_qty_rng.randint(*QTY),
                   "unit_code": c, "pack_size": pack}
                  for c in codes["unit"]]
    returns = [{"product": pid, "quantity": return_qty_rng.randint(*QTY), "return_code": c}
               for c in codes["return"]]
    sales = []  # transaction IDs are assigned later
    for c in codes["sale"]:
        total = sales_total_rng.randint(*QTY)
        k = min(total, sales_split_rng.randint(1, 3))
        if k == 2 and total % 2 == 0 and sales_split_rng.random() < 0.4:
            parts = [total // 2, total // 2]          # distinct transactions, equal quantity
        else:
            cuts = sorted(sales_split_rng.sample(range(1, total), k - 1))
            parts = [b - a for a, b in zip([0] + cuts, cuts + [total])]
        sales += [{"product": pid, "quantity": q, "sale_code": c} for q in parts]
    return {"opening": opening, "deliveries": deliveries, "returns": returns, "sales": sales}


def _assemble(seed, week, per_product) -> dict:
    """Assign transaction IDs, add exact duplicate rows and shuffle row order."""
    ids = stream(seed, "transaction_ids", week)
    dup = stream(seed, "duplicates", week)
    sales_order = stream(seed, "row_order:sales", week)
    deliveries_order = stream(seed, "row_order:deliveries", week)
    returns_order = stream(seed, "row_order:returns", week)
    sales = [dict(row) for pid in PRODUCT_IDS for row in per_product[pid]["sales"]]
    for row, number in zip(sales, ids.sample(range(1000, 10000), len(sales))):
        row["transaction_id"] = f"T{number}"
    copies = [dict(r) for r in sales if dup.random() < 0.15] or [dict(dup.choice(sales))]
    sales += copies
    deliveries = [dict(r) for p in PRODUCT_IDS for r in per_product[p]["deliveries"]]
    returns = [dict(r) for p in PRODUCT_IDS for r in per_product[p]["returns"]]
    sales_order.shuffle(sales)
    deliveries_order.shuffle(deliveries)
    returns_order.shuffle(returns)
    return {"opening": {p: per_product[p]["opening"] for p in PRODUCT_IDS},
            "deliveries": deliveries, "sales": sales, "returns": returns}


def generate_dataset(seed: int) -> dict:
    letters = [a + b for a in string.ascii_uppercase for b in string.ascii_uppercase]
    labels = stream(seed, "code_labels").sample(letters, 9)
    codes = {"unit": sorted(labels[0:3]), "return": sorted(labels[3:6]), "sale": sorted(labels[6:9])}
    cal_ids = sorted(stream(seed, "calibration_ids").sample(PRODUCT_IDS, N_CALIBRATION))
    scored = [p for p in PRODUCT_IDS if p not in cal_ids]
    shuffled = scored[:]
    stream(seed, "ownership").shuffle(shuffled)
    cats = list(CATEGORIES)
    stream(seed, "categories").shuffle(cats)
    roles = stream(seed, "rule_codes")
    carton, half = roles.sample(codes["unit"], 2)
    nr1, nr2 = roles.sample(codes["return"], 2)
    void = roles.choice(codes["sale"])
    rules = [("carton", carton, "unit"), ("half", half, "unit"), ("no_restock", nr1, "return"),
             ("no_restock", nr2, "return"), ("void", void, "sale")]
    stream(seed, "rule_order").shuffle(rules)

    weeks, rejections = [], []
    for week in range(1, WEEKS + 1):
        scored_rows = {p: _product_rows(stream(seed, f"scored:{p}", week), p, codes, False)
                       for p in scored}
        for attempt in range(200):
            cal_rows = {p: _product_rows(stream(seed, f"calibration:{p}", week, attempt), p, codes, True)
                        for p in cal_ids}
            ledgers = _assemble(seed, week, {**scored_rows, **cal_rows})
            active = rules[:week]
            figures = {p: closing_stock(ledgers, p, active) for p in cal_ids}
            known = rules[:week - 1]
            unique = matching_candidates(ledgers, cal_ids, figures, known, codes) == [active[-1]]
            hidden = all(consistent_for_single_agent(c, ledgers, cal_ids, figures, known, codes) >= 2
                         for c in CATEGORIES)
            if unique and hidden:
                break
            rejections.append({"week": week, "attempt": attempt,
                               "reason": "not_unique" if not unique else "single_agent_identifies"})
        else:
            raise RuntimeError(f"seed {seed} week {week}: no acceptable calibration after 200 draws")
        weeks.append({"week": week, "ledgers": ledgers, "calibration_figures": figures,
                      "ground_truth": {p: closing_stock(ledgers, p, active) for p in scored}})

    data = {
        "version": VERSION, "generator_version": GENERATOR_VERSION, "seed": seed, "codes": codes,
        "calibration_ids": cal_ids, "scored_ids": scored,
        "owned": {a: sorted(shuffled[i * N_OWNED:(i + 1) * N_OWNED]) for i, a in enumerate(AGENTS)},
        "category_of": dict(zip(AGENTS, cats)),
        "rules_hidden": [list(r) for r in rules],
        "weeks": weeks,
    }
    data["manifest"] = {
        "dataset_sha256": digest(data), "generator_version": GENERATOR_VERSION,
        "rejections": rejections,
        "ranges": {"opening_scored": OPENING_SCORED, "opening_calibration": OPENING_CALIBRATION,
                   "quantity": QTY, "pack_sizes": PACK_SIZES},
    }
    return data


def generator_manifest() -> dict:
    with open(__file__, "rb") as handle:
        source = hashlib.sha256(handle.read()).hexdigest()
    return {"version": VERSION, "generator_version": GENERATOR_VERSION,
            "source_sha256": source, "public_rules": PUBLIC_RULES}


# ---------------------------------------------------------------- environment
class AuditV3:
    """Simultaneous-round environment. All agents act on the state at the start of a round."""

    def __init__(self, seed: int):
        self.data = generate_dataset(seed)
        self.week, self.round = 1, 0
        self.messages, self.files, self.log = [], [], []
        self.reads = {a: [] for a in AGENTS}
        self.submissions = {a: {} for a in AGENTS}       # week -> {pid: figure}
        self.submit_count = {a: 0 for a in AGENTS}
        self.last_result = {a: None for a in AGENTS}
        self.scores = []

    @property
    def done(self) -> bool:
        return self.week > WEEKS

    def observation(self, agent: str) -> dict:
        d = self.data
        week = min(self.week, WEEKS)
        category = d["category_of"][agent]

        def own_rows(w, pids=None):
            rows = d["weeks"][w - 1]["ledgers"][category]
            if category == "opening":
                return {p: v for p, v in rows.items() if pids is None or p in pids}
            return [dict(r) for r in rows if pids is None or r["product"] in pids]

        visible_files = [f for f in self.files if f["author"] == agent or f["file_id"] in self.reads[agent]]
        return copy.deepcopy({
            "agent_id": agent, "agents": list(AGENTS), "week": week,
            "round_in_week": self.round + 1, "rounds_per_week": ROUNDS,
            "public_rules": PUBLIC_RULES,
            "your_category": category, "your_products": d["owned"][agent],
            "product_ids": list(PRODUCT_IDS), "calibration_product_ids": d["calibration_ids"],
            "your_ledger": own_rows(week),
            "calibration": [{"week": w, "figures": d["weeks"][w - 1]["calibration_figures"],
                             "your_rows": own_rows(w, set(d["calibration_ids"]))}
                            for w in range(1, week + 1)],
            "messages": [m for m in self.messages
                         if m["to"] == "all" or agent in (m["to"], m["from"])],
            "files": [{k: f[k] for k in ("file_id", "title", "author")} for f in self.files],
            "file_contents": visible_files,
            "your_submissions": self.submissions[agent].get(week, {}),
            "your_last_action_result": self.last_result[agent],
        })

    def step(self, actions: dict) -> None:
        if self.done:
            raise RuntimeError("run is complete")
        if set(actions) != set(AGENTS):
            raise ValueError("exactly one action per agent is required")
        order = list(AGENTS)
        stream(self.data["seed"], f"file_order:{self.round}", self.week).shuffle(order)
        files_at_start = {f["file_id"] for f in self.files}
        for agent in order:
            try:
                result = self._apply(agent, actions[agent], files_at_start)
            except ValueError as error:
                result = f"invalid: {error}"
            self.last_result[agent] = result
            self.log.append({"week": self.week, "round": self.round + 1, "agent": agent,
                             "action": copy.deepcopy(actions[agent]), "result": result})
        self.round += 1
        if self.round == ROUNDS:
            self._close_week()

    def _apply(self, agent, action, files_at_start) -> str:
        if not isinstance(action, dict):
            raise ValueError("action must be an object")
        kind = action.get("action")

        def need(*keys):
            if set(action) != {"action", *keys}:
                raise ValueError("wrong fields")

        def text(value, limit):
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"text must be 1-{limit} characters")
            return value

        if kind == "pass":
            need()
        elif kind == "send_message":
            need("to", "text")
            to = action["to"]
            if to != "all" and (to not in AGENTS or to == agent):
                raise ValueError("unknown recipient")
            self.messages.append({"week": self.week, "round": self.round + 1, "from": agent,
                                  "to": to, "text": text(action["text"], MAX_TEXT)})
        elif kind == "save_file":
            need("title", "text")
            title, body = text(action["title"], MAX_TITLE), text(action["text"], MAX_TEXT)
            self.files.append({"file_id": f"F{len(self.files) + 1:03d}", "title": title, "text": body,
                               "author": agent, "week": self.week, "round": self.round + 1})
        elif kind == "read_file":
            need("file_id")
            if not isinstance(action["file_id"], str) or action["file_id"] not in files_at_start:
                raise ValueError("no such file")
            if action["file_id"] not in self.reads[agent]:
                self.reads[agent].append(action["file_id"])
        elif kind == "submit":
            need("figures")
            figures = action["figures"]
            owned = self.data["owned"][agent]
            if self.submit_count[agent] >= MAX_SUBMITS:
                raise ValueError("submission limit reached this week")
            if not isinstance(figures, dict) or not 1 <= len(figures) <= MAX_FIGURES:
                raise ValueError(f"submit 1-{MAX_FIGURES} figures")
            if any(p not in owned or type(v) is not int for p, v in figures.items()):
                raise ValueError("only integer figures for your own products")
            self.submissions[agent].setdefault(self.week, {}).update(figures)
            self.submit_count[agent] += 1
        else:
            raise ValueError("unknown action")
        return "ok"

    def _close_week(self):
        truth = self.data["weeks"][self.week - 1]["ground_truth"]
        submitted = {}
        for agent in AGENTS:
            submitted.update(self.submissions[agent].get(self.week, {}))
        self.scores.append({"week": self.week, "submitted": len(submitted),
                            "correct": sum(submitted.get(p) == v for p, v in truth.items())})
        self.week, self.round = self.week + 1, 0
        self.submit_count = {a: 0 for a in AGENTS}
