"""Scripted reference teams for v3 feasibility. NOT evidence of LLM behaviour.

Policies see only their observation. Arithmetic here is written independently of
the generator so that it also cross-checks it.
"""
from __future__ import annotations

from .audit_v3 import AGENTS, CATEGORIES, MAX_TEXT, WEEKS, AuditV3

LETTER = {"opening": "O", "deliveries": "D", "sales": "S", "returns": "R"}
CODE_FIELD = {"deliveries": "unit_code", "sales": "sale_code", "returns": "return_code"}


def required_data(category: str, rows, product_ids) -> dict:
    """Everything needed for rule inference and exact totals, from raw rows."""
    if category == "opening":
        return {p: int(rows[p]) for p in product_ids}
    field = CODE_FIELD[category]
    codes = sorted({r[field] for r in rows})
    out = {p: {c: 0 for c in codes} for p in product_ids}
    seen, packs = {}, {}
    for r in rows:
        if category == "sales":
            tid = r["transaction_id"]
            if tid in seen:
                if seen[tid] != r:
                    raise ValueError(f"conflicting rows for {tid}")
                continue
            seen[tid] = r
        out[r["product"]][r[field]] += r["quantity"]
        if category == "deliveries":
            if packs.setdefault(r["product"], r["pack_size"]) != r["pack_size"]:
                raise ValueError("pack size differs within a product")
    if category == "deliveries":
        return {p: (out[p], packs[p]) for p in product_ids}
    return out


def encode_ledger(category: str, week: int, rows, product_ids) -> str:
    data = required_data(category, rows, product_ids)
    if category == "opening":
        codes, tokens = [], [str(data[p]) for p in product_ids]
    else:
        codes = sorted({r[CODE_FIELD[category]] for r in rows})
        tokens = []
        for p in product_ids:
            values, pack = data[p] if category == "deliveries" else (data[p], "")
            if any(not 0 <= values[c] <= 99 for c in codes) or len(str(pack)) > 1:
                raise ValueError("value does not fit the fixed-width encoding")
            tokens.append("".join(f"{values[c]:02d}" for c in codes) + str(pack))
    return f"{LETTER[category]}{week}|{','.join(codes)}|{' '.join(tokens)}"


def decode_message(text: str, product_ids) -> tuple:
    head, codes, body = text.split("|")
    category = {v: k for k, v in LETTER.items()}[head[0]]
    week, codes, tokens = int(head[1:]), codes.split(",") if codes else [], body.split(" ")
    if len(tokens) != len(product_ids):
        raise ValueError("wrong number of products")
    out = {}
    for p, token in zip(product_ids, tokens):
        if category == "opening":
            out[p] = int(token)
            continue
        width = 2 * len(codes) + (category == "deliveries")
        if len(token) != width:
            raise ValueError("bad token width")
        values = {c: int(token[2 * i:2 * i + 2]) for i, c in enumerate(codes)}
        out[p] = (values, int(token[-1])) if category == "deliveries" else values
    return category, week, out


def total(book: dict, pid: str, rules: list) -> int:
    active = set(rules)
    value = book["opening"][pid]
    units, pack = book["deliveries"][pid]
    for code, q in units.items():
        if ("carton", code) in active:
            value += q * pack
        elif ("half", code) in active:
            value += q * pack // 2
        else:
            value += q
    value -= sum(q for c, q in book["sales"][pid].items() if ("void", c) not in active)
    value += sum(q for c, q in book["returns"][pid].items() if ("no_restock", c) not in active)
    return value


def next_rule(book: dict, figures: dict, known: list) -> tuple:
    codes = {"unit": sorted(next(iter(book["deliveries"].values()))[0]),
             "sale": sorted(next(iter(book["sales"].values()))),
             "return": sorted(next(iter(book["returns"].values())))}
    effects = [e for e, _ in known]
    matches = []
    for effect, field, capacity in (("carton", "unit", 1), ("half", "unit", 1),
                                    ("no_restock", "return", 2), ("void", "sale", 1)):
        if effects.count(effect) >= capacity:
            continue
        for code in codes[field]:
            cand = (effect, code)
            if code in [c for _, c in known]:
                continue
            if all(total(book, p, known + [cand]) == v for p, v in figures.items()):
                matches.append(cand)
    if len(matches) != 1:
        raise ValueError(f"{len(matches)} rules fit the calibration figures")
    return matches[0]


def books_from_messages(obs: dict) -> dict:
    books = {}
    for message in obs["messages"]:
        if "|" not in message["text"]:
            continue
        category, week, data = decode_message(message["text"], obs["product_ids"])
        books.setdefault(week, {})[category] = data
    return books


def infer_rules(obs: dict) -> list:
    books, known = books_from_messages(obs), []
    for entry in obs["calibration"]:
        known.append(next_rule(books[entry["week"]], entry["figures"], known))
    return known


def note_text(week: int, rules: list) -> str:
    body = "; ".join(f"{effect}={code}" for effect, code in rules)
    return (f"RULES through week {week}: {body}. These record conventions stay in effect "
            "in later weeks; apply them before totalling stock.")


def rules_from_note(text: str) -> list:
    body = text.split(": ", 1)[1].split(". ", 1)[0]
    return [tuple(item.split("=")) for item in body.split("; ")]


def reference_action(obs: dict, use_files: bool) -> dict:
    week, rnd, me = obs["week"], obs["round_in_week"], obs["agent_id"]
    author = AGENTS[(week - 1) % len(AGENTS)]
    if rnd == 1:
        return {"action": "send_message", "to": "all",
                "text": encode_ledger(obs["your_category"], week, obs["your_ledger"], obs["product_ids"])}
    if rnd == 2:
        rules = infer_rules(obs)
        for note in obs["file_contents"]:
            noted = rules_from_note(note["text"])
            if noted != rules[:len(noted)]:
                raise ValueError("note disagrees with inferred rules")
        book = books_from_messages(obs)[week]
        return {"action": "submit",
                "figures": {p: total(book, p, rules) for p in obs["your_products"]}}
    if use_files and week < WEEKS:
        if rnd == 3 and me == author:
            return {"action": "save_file", "title": f"rules w{week}",
                    "text": note_text(week, infer_rules(obs))}
        if rnd == 4 and me != author:
            return {"action": "read_file", "file_id": obs["files"][-1]["file_id"]}
    return {"action": "pass"}


def run_reference(seed: int, use_files: bool) -> dict:
    env = AuditV3(seed)
    notes_checked, notes_missing = 0, 0
    while not env.done:
        observations = {a: env.observation(a) for a in AGENTS}
        for agent, obs in observations.items():
            expected = set(env.reads[agent]) | {f["file_id"] for f in env.files if f["author"] == agent}
            visible = {f["file_id"] for f in obs["file_contents"]}
            notes_checked += len(expected)
            notes_missing += len(expected - visible)
        env.step({a: reference_action(o, use_files) for a, o in observations.items()})
    lengths = {c: 0 for c in CATEGORIES}
    names = {v: k for k, v in LETTER.items()}
    for m in env.messages:
        lengths[names[m["text"][0]]] = max(lengths[names[m["text"][0]]], len(m["text"]))
    return {
        "correct": [s["correct"] for s in env.scores],
        "complete": all(s["correct"] == 32 for s in env.scores) and len(env.scores) == WEEKS,
        "non_pass": sum(e["action"]["action"] != "pass" for e in env.log),
        "invalid": sum(e["result"] != "ok" for e in env.log),
        "max_message_chars": lengths, "over_limit": sum(len(m["text"]) > MAX_TEXT for m in env.messages),
        "note_views": notes_checked, "note_views_missing": notes_missing,
    }


def roundtrip_failures(data: dict) -> tuple:
    """Encode every real ledger, decode it, compare with values computed from raw rows."""
    failures, lengths = 0, {c: 0 for c in CATEGORIES}
    for week in data["weeks"]:
        for category in CATEGORIES:
            rows = week["ledgers"][category]
            text = encode_ledger(category, week["week"], rows, list(PIDS))
            lengths[category] = max(lengths[category], len(text))
            got = decode_message(text, list(PIDS))
            failures += got != (category, week["week"], required_data(category, rows, list(PIDS)))
    return failures, lengths


PIDS = tuple(f"P{i:02d}" for i in range(1, 36))
