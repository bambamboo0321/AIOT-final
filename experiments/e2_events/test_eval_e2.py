"""E2 scoring on synthetic data (not experiment results). python3 -m unittest -v in this folder,
or pytest from the repo root."""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_e2 as e2  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def t(sec):
    return f"2026-12-18T10:{sec // 60:02d}:{sec % 60:02d}+08:00"


def label(op_id, sec, action, should, actual=""):
    return {"op_id": op_id, "time": t(sec), "action": action, "should_record": str(should),
            "actual_g": str(actual), "user": "pi-an", "note": ""}


def rec(method, rid, sec, amount="", status="pending", prompted="0"):
    return {"method": method, "record_id": rid, "time": t(sec), "amount_g": str(amount),
            "status": status, "prompted": prompted}


# 4 drinks, 1 pour, 1 spill, 1 touch
LABELS = [
    label("1", 0, "drink", 1, 120), label("2", 120, "drink", 1, 50), label("3", 240, "pour", 0),
    label("4", 360, "spill", 0), label("5", 480, "drink", 1, 200), label("6", 600, "touch", 0),
    label("7", 720, "drink", 1, 15),
]
RECORDS = [
    # B: catches every drink but also the spill, plus one record nobody did
    rec("B", "b1", 3, 118), rec("B", "b2", 125, 55), rec("B", "b4", 362, 80),
    rec("B", "b5", 481, 190), rec("B", "b7", 722, 14), rec("B", "bx", 900, 30),
    # C: same candidates, the user rejected the spill and the stray one; misses the small sip
    rec("C", "c1", 3, 118, "confirmed", "1"), rec("C", "c2", 125, 55, "confirmed", "1"),
    rec("C", "c4", 362, 80, "rejected", "1"), rec("C", "c5", 481, 190, "confirmed", "1"),
    rec("C", "cx", 900, 30, "rejected", "1"),
]


class Scoring(unittest.TestCase):
    def test_method_b_and_c(self):
        r = e2.evaluate(LABELS, RECORDS)
        self.assertEqual((r["operations"], r["should_record"]), (7, 4))
        b, c = r["methods"]["B"], r["methods"]["C"]
        self.assertEqual((b["tp"], b["fp"], b["fn"]), (4, 2, 0))
        self.assertEqual((b["precision"], b["recall"], b["f1"]), (0.6667, 1.0, 0.8))
        self.assertEqual(b["by_action"]["spill"], {"operations": 1, "recorded": 1})
        self.assertEqual(b["by_action"]["unlabelled"], {"operations": 0, "recorded": 1})
        self.assertEqual(b["by_action"]["pour"], {"operations": 1, "recorded": 0})
        # |118-120| + |55-50| + |190-200| + |14-15| = 18 over 4
        self.assertEqual((b["amount_mae_g"], b["amount_n"]), (4.5, 4))
        self.assertEqual(b["prompts"], 0)

        self.assertEqual((c["tp"], c["fp"], c["fn"]), (3, 0, 1))
        self.assertEqual((c["precision"], c["recall"]), (1.0, 0.75))
        self.assertAlmostEqual(c["f1"], 0.8571, places=4)
        # rejected records still asked the user: 5 prompts over 7 operations
        self.assertEqual((c["prompts"], c["prompts_per_operation"]), (5, 0.7143))
        self.assertEqual(r["dropped_records"], {"rejected": 2})

    def test_one_to_one_closest_first(self):
        labels = [label("a", 0, "drink", 1), label("b", 20, "drink", 1)]
        # r1 is 5 s from b and 15 s from a; r2 is 2 s from a
        recs = [rec("B", "r1", 15), rec("B", "r2", 2)]
        s = e2.evaluate(labels, recs)["methods"]["B"]
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (2, 0, 0))
        # a single record cannot count for two operations
        s = e2.evaluate(labels, [rec("B", "r1", 10)])["methods"]["B"]
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (1, 0, 1))

    def test_tolerance(self):
        labels = [label("a", 0, "drink", 1)]
        late = [rec("B", "r", 31)]
        self.assertEqual(e2.evaluate(labels, late)["methods"]["B"]["fn"], 1)
        self.assertEqual(e2.evaluate(labels, late, tolerance_s=31)["methods"]["B"]["tp"], 1)
        with self.assertRaises(e2.InputError):
            e2.evaluate(labels, late, tolerance_s=0)

    def test_pending_and_exclude(self):
        labels = [label("a", 0, "drink", 1), label("b", 100, "drink", 1)]
        recs = [rec("C", "p", 1, status="pending"), rec("C", "sim", 101, status="confirmed")]
        s = e2.evaluate(labels, recs)["methods"]["C"]
        self.assertEqual((s["tp"], s["fn"]), (2, 0))
        r = e2.evaluate(labels, recs, exclude={"sim"}, pending_negative=True)
        self.assertEqual((r["methods"]["C"]["tp"], r["methods"]["C"]["fn"]), (0, 2))
        self.assertEqual(r["dropped_records"], {"excluded": 1, "pending": 1})

    def test_no_positives_gives_na_not_zero_division(self):
        s = e2.evaluate([label("a", 0, "touch", 0)], [rec("A", "r", 100)])["methods"]["A"]
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (0, 1, 0))
        self.assertEqual((s["precision"], s["recall"], s["f1"]), (0.0, None, None))

    def test_bad_input(self):
        good = label("a", 0, "drink", 1)
        for bad in ({**good, "action": "sip"}, {**good, "should_record": "yes"},
                    {**good, "time": "2026-12-18T10:00:00"}, {**good, "time": "noon"},
                    {**good, "op_id": ""}, {**good, "actual_g": "a lot"}):
            with self.assertRaises(e2.InputError, msg=bad):
                e2.evaluate([bad], [rec("B", "r", 0)])
        with self.assertRaises(e2.InputError):
            e2.evaluate([good, good], [rec("B", "r", 0)])                 # repeated op_id
        with self.assertRaises(e2.InputError):
            e2.evaluate([good], [{**rec("B", "r", 0), "method": ""}])
        with self.assertRaises(e2.InputError):
            e2.evaluate([good], [])
        with self.assertRaises(e2.InputError):
            e2.evaluate([], [rec("B", "r", 0)])
        # Z is accepted as UTC
        s = e2.evaluate([{**good, "time": "2026-12-18T02:00:00Z"}], [rec("B", "r", 0)])
        self.assertEqual(s["methods"]["B"]["tp"], 1)


class Cli(unittest.TestCase):
    def write(self, folder, name, rows):
        path = os.path.join(folder, name)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        return path

    def test_table_json_and_errors(self):
        with tempfile.TemporaryDirectory() as d:
            lp, rp = self.write(d, "l.csv", LABELS), self.write(d, "r.csv", RECORDS)
            ex = os.path.join(d, "ex.txt")
            with open(ex, "w") as f:
                f.write("# simulated\nbx  # stray\n")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(e2.main(["--labels", lp, "--records", rp]), 0)
            self.assertIn("precision", out.getvalue())
            self.assertIn("spill 1/1", out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(e2.main(["--labels", lp, "--records", rp, "--exclude", ex, "--json"]), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["methods"]["B"]["fp"], 1)
            self.assertEqual(data["dropped_records"], {"excluded": 1, "rejected": 2})
            bad = self.write(d, "bad.csv", [{**LABELS[0], "action": "sip"}])
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(e2.main(["--labels", bad, "--records", rp]), 2)
            self.assertIn("action must be one of", err.getvalue())

    def test_templates_have_the_columns_the_script_reads(self):
        with open(os.path.join(HERE, "labels_template.csv"), encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.reader(f)),
                             ["op_id", "time", "action", "should_record", "actual_g", "user", "note"])
        with open(os.path.join(HERE, "records_template.csv"), encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.reader(f)),
                             ["method", "record_id", "time", "amount_g", "status", "prompted"])


if __name__ == "__main__":
    unittest.main()
