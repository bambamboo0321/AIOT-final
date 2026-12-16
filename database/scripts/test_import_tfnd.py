"""Tests for import_tfnd.py. Run: python3 -m unittest discover -s database/scripts -p 'test_*.py'

The fixture rows are made up in the dataset's format; they are not real TFDA values.
"""

import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import import_tfnd as t

HEADER = ["食品分類", "資料類別", "整合編號", "樣品名稱", "俗名", "樣品英文名稱", "內容物描述", "廢棄率",
          "分析項分類", "分析項", "含量單位", "每100克含量", "樣本數", "標準差", "每單位含量", "每單位重", "每單位重含量"]


def food(code, name, values, category="穀物類", kind="樣品基本資料", unit="0.0克", refuse="", common=""):
    rows = []
    for item, unit_name, v in values:
        rows.append({"食品分類": category, "資料類別": kind, "整合編號": code, "樣品名稱": name, "俗名": common,
                     "樣品英文名稱": "", "內容物描述": "樣品狀態:熟", "廢棄率": refuse, "分析項分類": "一般成分",
                     "分析項": item, "含量單位": unit_name, "每100克含量": v, "樣本數": "", "標準差": "",
                     "每單位含量": "", "每單位重": unit, "每單位重含量": ""})
    return rows


GOOD = [("熱量", "kcal", "  180"), ("修正熱量", "kcal", "178"), ("粗蛋白", "g", "3.0"), ("粗脂肪", "g", "0.5"),
        ("總碳水化合物", "g", "40.0"), ("膳食纖維", "g", ""), ("鈉", "mg", "2"), ("水分", "g", "55.0"),
        ("蔗糖", "g", "0")]


class ParseTest(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(t.parse_num("   117"), 117.0)
        self.assertIsNone(t.parse_num(""))
        self.assertIsNone(t.parse_num(None))
        self.assertEqual(t.parse_num("1,234.5"), 1234.5)
        with self.assertRaises(ValueError):
            t.parse_num("abc")

    def test_grams(self):
        self.assertEqual(t.parse_grams("50.0克"), 50.0)
        self.assertIsNone(t.parse_grams("0.0克"))
        self.assertIsNone(t.parse_grams(""))


class BuildTest(unittest.TestCase):
    def build(self, rows):
        return t.build_catalog(rows, "test@2026-01-01")

    def test_pivot_and_nulls(self):
        [r] = self.build(food("A001", "白飯（假）", GOOD, unit="150.0克", refuse="0.0", common="米飯,飯"))
        self.assertEqual(r["source_code"], "A001")
        self.assertEqual(r["kcal_per_100g"], 180.0)
        self.assertEqual(r["kcal_adjusted_per_100g"], 178.0)
        self.assertEqual(r["carb_g_per_100g"], 40.0)
        self.assertIsNone(r["fiber_g_per_100g"])  # empty stays NULL, never 0
        self.assertEqual(r["reference_serving_g"], 150.0)
        self.assertEqual(r["common_names"], "米飯,飯")
        self.assertFalse(r["is_average"])
        self.assertEqual(r["quality_flags"], [])

    def test_average_and_order(self):
        rows = food("B2", "乙", GOOD) + food("B1", "甲平均值", GOOD, kind="樣品平均值")
        recs = self.build(rows)
        self.assertEqual([r["source_code"] for r in recs], ["B2", "B1"])
        self.assertTrue(recs[1]["is_average"])

    def test_flags(self):
        bad = [("熱量", "kcal", "500"), ("粗蛋白", "g", "60"), ("粗脂肪", "g", ""), ("總碳水化合物", "g", "30"),
               ("水分", "g", "20"), ("鈉", "mg", "-1")]
        [r] = self.build(food("C1", "怪", bad))
        self.assertIn("missing_fat_g_per_100g", r["quality_flags"])
        self.assertIn("negative_sodium_mg_per_100g", r["quality_flags"])
        self.assertIsNone(r["sodium_mg_per_100g"])
        # fat missing: the sum and energy checks are skipped, not guessed
        self.assertNotIn("macro_sum_over_102", r["quality_flags"])
        self.assertNotIn("kcal_atwater_mismatch", r["quality_flags"])

    def test_macro_sum(self):
        vals = [("熱量", "kcal", "400"), ("粗蛋白", "g", "40"), ("粗脂肪", "g", "10"),
                ("總碳水化合物", "g", "35"), ("水分", "g", "20")]
        [r] = self.build(food("C2", "超過", vals))
        self.assertIn("macro_sum_over_102", r["quality_flags"])

    def test_kcal_mismatch_and_over_100(self):
        vals = [("熱量", "kcal", "50"), ("粗蛋白", "g", "120"), ("粗脂肪", "g", "1"), ("總碳水化合物", "g", "1")]
        [r] = self.build(food("D1", "錯", vals))
        self.assertIn("kcal_atwater_mismatch", r["quality_flags"])
        self.assertIn("over_100g_protein_g_per_100g", r["quality_flags"])

    def test_conflicting_names(self):
        rows = food("E1", "鮪魚肚", GOOD[:1]) + food("E1", "旗魚肚", GOOD[1:])
        [r] = self.build(rows)
        self.assertIn("conflicting_names", r["quality_flags"])


class FileTest(unittest.TestCase):
    def write_csv(self, path, rows):
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, HEADER, quoting=csv.QUOTE_ALL)
            w.writeheader()
            w.writerows(rows)

    def test_zip_dry_run(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.write_csv(d / "20_2.csv", food("A001", "白飯（假）", GOOD) + food("A002", "粥（假）", GOOD))
            with zipfile.ZipFile(d / "20_2.csv.zip", "w") as zf:
                zf.write(d / "20_2.csv", "20_2.csv")
            self.assertEqual(t.main([str(d / "20_2.csv.zip"), "--out-dir", str(d / "out")]), 0)
            rep = json.loads((d / "out" / "import_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["foods"], 2)
            self.assertTrue(rep["source_version"].startswith("20_2.csv@"))
            with (d / "out" / "food_catalog.csv").open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["name_zh"] for r in rows], ["白飯（假）", "粥（假）"])

    def test_apply_without_credentials_fails(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.write_csv(d / "x.csv", food("A001", "白飯（假）", GOOD))
            env = d / "empty.env"
            env.write_text("# nothing\n", encoding="utf-8")
            import os
            saved = {k: os.environ.pop(k) for k in ["SUPABASE_URL", "SUPABASE_SECRET_KEY"] if k in os.environ}
            try:
                code = t.main([str(d / "x.csv"), "--out-dir", str(d), "--apply", "--env-file", str(env)])
            finally:
                os.environ.update(saved)
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
