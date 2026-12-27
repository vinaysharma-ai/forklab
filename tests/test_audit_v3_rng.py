"""Regression and metamorphic tests for the v3 domain-separated RNG streams."""
import copy
import hashlib
import json
import unittest

from forklab import audit_v3 as v3

try:
    from forklab import audit_v3_validate as val
except ImportError:                      # numpy not installed
    val = None


def per_product_from_week(data, week_index=0):
    """Convert one assembled week's ledgers into _assemble() input form."""
    led = data["weeks"][week_index]["ledgers"]
    per = {}
    for p in v3.PRODUCT_IDS:
        sales, seen = [], set()
        for row in led["sales"]:
            if row["product"] != p:
                continue
            tid = row["transaction_id"]
            if tid in seen:
                continue
            seen.add(tid)
            sales.append({k: row[k] for k in ("product", "quantity", "sale_code")})
        per[p] = {
            "opening": led["opening"][p],
            "deliveries": [dict(r) for r in led["deliveries"] if r["product"] == p],
            "returns": [dict(r) for r in led["returns"] if r["product"] == p],
            "sales": sales,
        }
    return per


class ProductStreamIndependenceTests(unittest.TestCase):
    def test_delivery_codes_do_not_change_other_fields(self):
        codes = v3.generate_dataset(1)["codes"]
        more = dict(codes, unit=codes["unit"] + ["ZZ"])
        for week in (1, 5):
            for calibration in (False, True):
                scope = "calibration" if calibration else "scored"
                pid = "P05"
                def rows(new_codes):
                    return v3._product_rows(
                        v3.stream(11, f"{scope}:{pid}", week, 2), pid, new_codes, calibration)
                a, b = rows(codes), rows(more)
                self.assertEqual(a["opening"], b["opening"])
                self.assertEqual(a["returns"], b["returns"])
                self.assertEqual(a["sales"], b["sales"])
                self.assertEqual(a["deliveries"][0]["pack_size"],
                                 b["deliveries"][0]["pack_size"])
                self.assertEqual(b["deliveries"][:-1], a["deliveries"])
                self.assertEqual(len(b["deliveries"]), len(a["deliveries"]) + 1)

    def test_return_codes_do_not_change_other_fields(self):
        codes = v3.generate_dataset(2)["codes"]
        more = dict(codes)
        more["return"] = codes["return"] + ["ZZ"]
        for week in (1, 5):
            for calibration in (False, True):
                scope = "calibration" if calibration else "scored"
                pid = "P09"
                def rows(new_codes):
                    return v3._product_rows(
                        v3.stream(12, f"{scope}:{pid}", week, 1), pid, new_codes, calibration)
                a, b = rows(codes), rows(more)
                self.assertEqual(a["opening"], b["opening"])
                self.assertEqual(a["deliveries"], b["deliveries"])
                self.assertEqual(a["sales"], b["sales"])
                self.assertEqual(b["returns"][:-1], a["returns"])
                self.assertEqual(len(b["returns"]), len(a["returns"]) + 1)


class RowOrderAndAssemblyIndependenceTests(unittest.TestCase):
    def test_sales_row_count_does_not_change_delivery_or_return_ledgers(self):
        data = v3.generate_dataset(3)
        per = per_product_from_week(data, 0)
        base = v3._assemble(3, 1, per)
        more = copy.deepcopy(per)
        p0, p1 = v3.PRODUCT_IDS[0], v3.PRODUCT_IDS[1]
        sale_code = data["codes"]["sale"][0]
        more[p0]["sales"].extend([
            {"product": p0, "quantity": 40, "sale_code": sale_code},
            {"product": p0, "quantity": 41, "sale_code": sale_code},
        ])
        more[p1]["sales"][0]["quantity"] = 77 if more[p1]["sales"][0]["quantity"] != 77 else 76
        changed = v3._assemble(3, 1, more)
        self.assertNotEqual(base["sales"], changed["sales"])
        self.assertEqual(base["deliveries"], changed["deliveries"])
        self.assertEqual(base["returns"], changed["returns"])
        self.assertEqual(base["opening"], changed["opening"])

    def test_ledger_row_orderings_are_independent(self):
        data = v3.generate_dataset(5)
        per = per_product_from_week(data, 0)
        base = v3._assemble(5, 1, per)
        p0 = v3.PRODUCT_IDS[0]

        more_d = copy.deepcopy(per)
        more_d[p0]["deliveries"].append(
            {"product": p0, "quantity": 42, "unit_code": data["codes"]["unit"][0], "pack_size": 4})
        out_d = v3._assemble(5, 1, more_d)
        self.assertEqual(base["sales"], out_d["sales"])
        self.assertEqual(base["returns"], out_d["returns"])
        self.assertEqual(base["opening"], out_d["opening"])
        self.assertEqual(len(out_d["deliveries"]), len(base["deliveries"]) + 1)

        more_r = copy.deepcopy(per)
        more_r[p0]["returns"].append(
            {"product": p0, "quantity": 43, "return_code": data["codes"]["return"][0]})
        out_r = v3._assemble(5, 1, more_r)
        self.assertEqual(base["sales"], out_r["sales"])
        self.assertEqual(base["deliveries"], out_r["deliveries"])
        self.assertEqual(base["opening"], out_r["opening"])
        self.assertEqual(len(out_r["returns"]), len(base["returns"]) + 1)

        more_s = copy.deepcopy(per)
        more_s[p0]["sales"].append(
            {"product": p0, "quantity": 44, "sale_code": data["codes"]["sale"][0]})
        out_s = v3._assemble(5, 1, more_s)
        self.assertEqual(base["deliveries"], out_s["deliveries"])
        self.assertEqual(base["returns"], out_s["returns"])
        self.assertEqual(base["opening"], out_s["opening"])
        self.assertNotEqual(base["sales"], out_s["sales"])

    def test_ordering_streams_are_domain_separated(self):
        names = ("row_order:sales", "row_order:deliveries", "row_order:returns")
        values = {v3.stream(9, name, 1).random() for name in names}
        self.assertEqual(len(values), len(names))


class DeterminismAndDistributionTests(unittest.TestCase):
    def test_same_seed_is_byte_identical(self):
        for seed in (0, 7, 42):
            first = json.dumps(v3.generate_dataset(seed), sort_keys=True, separators=(",", ":")).encode()
            second = json.dumps(v3.generate_dataset(seed), sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(first, second)
            self.assertEqual(hashlib.sha256(first).digest(), hashlib.sha256(second).digest())

    def test_different_seeds_produce_different_datasets(self):
        digests = {}
        for seed in (0, 1, 2, 3):
            data = v3.generate_dataset(seed)
            digest = data["manifest"]["dataset_sha256"]
            self.assertNotIn(digest, digests.values())
            digests[seed] = digest
        self.assertEqual(len(set(digests.values())), 4)

    def test_generator_version_is_explicit(self):
        self.assertEqual(v3.generator_manifest()["generator_version"], v3.GENERATOR_VERSION)
        data = v3.generate_dataset(0)
        self.assertEqual(data["generator_version"], v3.GENERATOR_VERSION)
        self.assertEqual(data["manifest"]["generator_version"], v3.GENERATOR_VERSION)

    def test_marginal_value_ranges_and_structure(self):
        for seed in range(6):
            data = v3.generate_dataset(seed)
            codes, cal = data["codes"], set(data["calibration_ids"])
            self.assertEqual(len(v3.PRODUCT_IDS), 35)
            self.assertEqual(len(data["calibration_ids"]), 3)
            self.assertEqual(len(data["scored_ids"]), 32)
            self.assertEqual(sorted(p for a in v3.AGENTS for p in data["owned"][a]),
                             data["scored_ids"])
            self.assertEqual({len(data["owned"][a]) for a in v3.AGENTS}, {8})
            self.assertEqual(sorted(data["category_of"].values()), sorted(v3.CATEGORIES))
            for week in data["weeks"]:
                led = week["ledgers"]
                for p in v3.PRODUCT_IDS:
                    lo, hi = (v3.OPENING_CALIBRATION if p in cal else v3.OPENING_SCORED)
                    self.assertTrue(lo <= led["opening"][p] <= hi)
                    d_rows = [r for r in led["deliveries"] if r["product"] == p]
                    self.assertEqual(len(d_rows), len(codes["unit"]))
                    self.assertEqual(sorted(r["unit_code"] for r in d_rows), codes["unit"])
                    self.assertEqual(len({r["pack_size"] for r in d_rows}), 1)
                    self.assertIn(d_rows[0]["pack_size"], v3.PACK_SIZES)
                    for row in d_rows:
                        self.assertTrue(v3.QTY[0] <= row["quantity"] <= v3.QTY[1])
                    r_rows = [r for r in led["returns"] if r["product"] == p]
                    self.assertEqual(len(r_rows), len(codes["return"]))
                    self.assertEqual(sorted(r["return_code"] for r in r_rows), codes["return"])
                    for row in r_rows:
                        self.assertTrue(v3.QTY[0] <= row["quantity"] <= v3.QTY[1])
                    s_rows = [r for r in led["sales"] if r["product"] == p]
                    totals = {c: 0 for c in codes["sale"]}
                    seen = set()
                    for row in s_rows:
                        self.assertTrue(v3.QTY[0] <= row["quantity"] <= v3.QTY[1])
                        self.assertIn(row["sale_code"], totals)
                        if row["transaction_id"] not in seen:
                            seen.add(row["transaction_id"])
                            totals[row["sale_code"]] += row["quantity"]
                    for code, total in totals.items():
                        self.assertTrue(v3.QTY[0] <= total <= v3.QTY[1], (seed, p, code, total))

    @unittest.skipIf(val is None, "numpy not installed")
    def test_generator_invariants_remain_valid(self):
        for seed in range(6):
            failures, minimum = val.invariants(v3.generate_dataset(seed))
            self.assertEqual(failures, [], seed)
            self.assertGreaterEqual(minimum, 2)


if __name__ == "__main__":
    unittest.main()
