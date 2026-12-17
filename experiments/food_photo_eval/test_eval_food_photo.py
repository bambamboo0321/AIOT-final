"""Offline tests: answer parsing, hit rule, catalog search, dry run.  python3 -m unittest -v"""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_food_photo import Rejected, catalog_search, is_hit, is_hit_with_state, parse_answer  # noqa: E402

CAT = [{"name_zh": "白飯", "common_names": ""}, {"name_zh": "甘藍平均值", "common_names": "高麗菜,包心菜"},
       {"name_zh": "芭樂平均值(白肉)", "common_names": "番石榴"}, {"name_zh": "雞排平均值", "common_names": ""}]


class TestParse(unittest.TestCase):
    def ok(self, cands, is_food=True):
        return json.dumps({"is_food": is_food, "candidates": cands}, ensure_ascii=False)

    def test_valid_and_fence(self):
        text = "```json\n" + self.ok([{"name": " 滷肉飯 ", "state": "熟", "confidence": "high"}]) + "\n```"
        self.assertEqual(parse_answer(text), (True, [{"name": "滷肉飯", "state": "熟", "confidence": "high"}]))

    def test_rejections(self):
        c = {"name": "飯", "state": "熟", "confidence": "high"}
        cases = [("x", "NOT_JSON"), (json.dumps({"candidates": []}), "WRONG_KEYS"),
                 (self.ok([c] * 4), "BAD_CANDIDATES"), (self.ok([]), "BAD_CANDIDATES"),
                 (self.ok([dict(c, extra=1)]), "WRONG_CANDIDATE_KEYS"), (self.ok([dict(c, state="冷凍")]), "BAD_STATE"),
                 (self.ok([dict(c, confidence="sure")]), "BAD_CONFIDENCE"), (self.ok([dict(c, name="")]), "BAD_NAME")]
        for text, reason in cases:
            with self.subTest(reason=reason), self.assertRaises(Rejected) as ctx:
                parse_answer(text)
            self.assertEqual(ctx.exception.reason, reason)
        self.assertEqual(parse_answer(self.ok([], is_food=False)), (False, []))


class TestMatch(unittest.TestCase):
    def test_hit_rule(self):
        lab = {"food": "雞排", "aliases": ["炸雞排"]}
        self.assertTrue(is_hit("台式炸雞排", lab))
        self.assertTrue(is_hit("雞排", lab))
        self.assertFalse(is_hit("炸雞", lab))
        self.assertFalse(is_hit("排", lab))

    def test_name_plus_state(self):
        lab = {"food": "乾香菇", "aliases": []}
        self.assertTrue(is_hit_with_state({"name": "香菇", "state": "乾燥"}, lab))
        self.assertFalse(is_hit_with_state({"name": "香菇", "state": "生"}, lab))

    def test_catalog_search_uses_common_names(self):
        self.assertEqual(catalog_search(CAT, "高麗菜"), ["甘藍平均值"])
        self.assertEqual(catalog_search(CAT, "白飯"), ["白飯"])
        self.assertEqual(catalog_search(CAT, "滷肉飯"), [])
        self.assertEqual(catalog_search(CAT, '"*'), [])


class TestDryRun(unittest.TestCase):
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "photos"))
            for i, food in enumerate(["白飯", "高麗菜"]):
                with open(os.path.join(d, "photos", f"{i}.jpg"), "wb") as fh:
                    fh.write(bytes([i]) * 10)
            with open(os.path.join(d, "labels.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["file", "food", "state", "expected_catalog", "aliases"])
                w.writerow(["0.jpg", "白飯", "熟", "白飯", ""])
                w.writerow(["1.jpg", "高麗菜", "生", "甘藍平均值", "甘藍"])
            with open(os.path.join(d, "cat.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["整合編號", "樣品名稱", "俗名"])
                for i, c in enumerate(CAT):
                    w.writerow([i, c["name_zh"], c["common_names"]])
            out = os.path.join(d, "r.jsonl")
            subprocess.run([sys.executable, "eval_food_photo.py", "--labels", os.path.join(d, "labels.csv"),
                            "--photos", os.path.join(d, "photos"), "--catalog", os.path.join(d, "cat.csv"),
                            "--dry-run", "--models", "m1", "--out", out],
                           check=True, capture_output=True, cwd=os.path.dirname(os.path.abspath(__file__)))
            summary = json.loads(open(out, encoding="utf-8").read().splitlines()[-1])["models"]["m1"]
            self.assertEqual((summary["top1_hit"], summary["candidates_in_catalog"],
                              summary["expected_row_found_from_top1"]), ("2/2", "2/2", "2/2"))


if __name__ == "__main__":
    unittest.main()
