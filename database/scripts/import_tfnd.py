#!/usr/bin/env python3
"""Import the TFDA food nutrition dataset into food_catalog.

Source: 衛生福利部食品藥物管理署「食品營養成分資料集」
        https://data.gov.tw/dataset/8543 (政府資料開放授權條款第 1 版)
        download: https://data.fda.gov.tw/data/opendata/export/20/csv  (a ZIP with one CSV)

The CSV is long format: one row per (food, nutrient). This script pivots it to
one row per food, keeps empty values as NULL (never 0), and flags suspicious
rows in ``quality_flags`` instead of dropping or "fixing" them.

Default is a dry run: it writes food_catalog.csv and import_report.json to
--out-dir and touches no database. --apply upserts into Supabase through the
REST API, using SUPABASE_URL and SUPABASE_SECRET_KEY from the environment or
from --env-file (e.g. backend/api/.env). Nothing is ever deleted.

    python3 database/scripts/import_tfnd.py 20_2.csv.zip --out-dir /tmp/tfnd
    python3 database/scripts/import_tfnd.py 20_2.csv.zip --apply --env-file backend/api/.env
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile
from collections import Counter, OrderedDict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

SOURCE = "tfnd"

# (分析項, 含量單位) -> food_catalog column
NUTRIENTS = {
    ("熱量", "kcal"): "kcal_per_100g",
    ("修正熱量", "kcal"): "kcal_adjusted_per_100g",
    ("粗蛋白", "g"): "protein_g_per_100g",
    ("粗脂肪", "g"): "fat_g_per_100g",
    ("總碳水化合物", "g"): "carb_g_per_100g",
    ("膳食纖維", "g"): "fiber_g_per_100g",
    ("鈉", "mg"): "sodium_mg_per_100g",
}
WATER = ("水分", "g")
REQUIRED = ["kcal_per_100g", "protein_g_per_100g", "fat_g_per_100g", "carb_g_per_100g"]
GRAM_COLUMNS = ["protein_g_per_100g", "fat_g_per_100g", "carb_g_per_100g", "fiber_g_per_100g"]

# Sanity thresholds (Illustrative, not validated): protein + fat + carb + water per 100 g
# should not exceed 100 g plus some rounding; the rest (ash) can make the sum low, which is fine.
MACRO_SUM_MAX_G = 102.0
# Energy check against Atwater factors 4/9/4 kcal/g; only flags, never changes values.
KCAL_TOLERANCE_ABS = 15.0
KCAL_TOLERANCE_REL = 0.20

COLUMNS = [
    "source", "source_code", "source_version", "name_zh", "common_names", "name_en", "category",
    "is_average", "description", "kcal_per_100g", "kcal_adjusted_per_100g", "protein_g_per_100g",
    "fat_g_per_100g", "carb_g_per_100g", "fiber_g_per_100g", "sodium_mg_per_100g",
    "reference_serving_g", "reference_serving_label", "refuse_pct", "quality_flags",
]


def parse_num(text: Optional[str]) -> Optional[float]:
    """'  117' -> 117.0; '' / None -> None. Raises ValueError on garbage."""
    if text is None:
        return None
    s = text.strip().replace(",", "")
    if not s:
        return None
    return float(s)


def parse_grams(text: Optional[str]) -> Optional[float]:
    """每單位重 like '50.0克' -> 50.0; '0.0克' or empty -> None (no reference serving)."""
    if not text:
        return None
    value = parse_num(text.strip().rstrip("克g").strip())
    return value if value and value > 0 else None


def open_csv(path: Path) -> Tuple[io.TextIOBase, str]:
    """Open a CSV, or the single CSV inside a ZIP. Returns (text stream, member name)."""
    if zipfile.is_zipfile(path):
        zf = zipfile.ZipFile(path)
        members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"expected one CSV in {path.name}, found {members}")
        info = zf.getinfo(members[0])
        stamp = date(*info.date_time[:3]).isoformat()
        return io.TextIOWrapper(zf.open(members[0]), encoding="utf-8-sig", newline=""), f"{members[0]}@{stamp}"
    stamp = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
    return path.open(encoding="utf-8-sig", newline=""), f"{path.name}@{stamp}"


def group_rows(rows: Iterable[Dict[str, str]]) -> "OrderedDict[str, List[Dict[str, str]]]":
    groups: "OrderedDict[str, List[Dict[str, str]]]" = OrderedDict()
    for row in rows:
        code = (row.get("整合編號") or "").strip()
        if code:
            groups.setdefault(code, []).append(row)
    return groups


def build_record(code: str, rows: List[Dict[str, str]], source_version: str) -> Dict[str, object]:
    first = rows[0]
    flags: List[str] = []

    if len({r.get("樣品名稱", "").strip() for r in rows}) > 1:
        flags.append("conflicting_names")

    values: Dict[str, Optional[float]] = {}
    water: Optional[float] = None
    for r in rows:
        key = ((r.get("分析項") or "").strip(), (r.get("含量單位") or "").strip())
        if key not in NUTRIENTS and key != WATER:
            continue
        try:
            v = parse_num(r.get("每100克含量"))
        except ValueError:
            flags.append(f"unparsable_{key[0]}")
            continue
        if key == WATER:
            water = v
            continue
        col = NUTRIENTS[key]
        if col in values and values[col] != v:
            flags.append(f"conflicting_{col}")
        values[col] = v

    rec: Dict[str, object] = {
        "source": SOURCE,
        "source_code": code,
        "source_version": source_version,
        "name_zh": first.get("樣品名稱", "").strip(),
        "common_names": (first.get("俗名") or "").strip() or None,
        "name_en": (first.get("樣品英文名稱") or "").strip() or None,
        "category": (first.get("食品分類") or "").strip() or None,
        "is_average": (first.get("資料類別") or "").strip() == "樣品平均值",
        "description": (first.get("內容物描述") or "").strip() or None,
        "reference_serving_label": None,
    }
    for col in NUTRIENTS.values():
        rec[col] = values.get(col)
    try:
        rec["reference_serving_g"] = parse_grams(first.get("每單位重"))
    except ValueError:
        rec["reference_serving_g"] = None
        flags.append("unparsable_reference_serving")
    try:
        rec["refuse_pct"] = parse_num(first.get("廢棄率"))
    except ValueError:
        rec["refuse_pct"] = None
        flags.append("unparsable_refuse_pct")

    for col in REQUIRED:
        if rec[col] is None:
            flags.append(f"missing_{col}")
    for col in list(NUTRIENTS.values()):
        v = rec[col]
        if isinstance(v, float) and v < 0:
            flags.append(f"negative_{col}")
            rec[col] = None  # the table forbids negatives; keep the flag so it can be checked
    for col in GRAM_COLUMNS:
        v = rec[col]
        if isinstance(v, float) and v > 100:
            flags.append(f"over_100g_{col}")

    macros = [rec["protein_g_per_100g"], rec["fat_g_per_100g"], rec["carb_g_per_100g"], water]
    if all(isinstance(m, float) for m in macros) and sum(macros) > MACRO_SUM_MAX_G:  # type: ignore[arg-type]
        flags.append("macro_sum_over_102")

    p, f, c, kcal = rec["protein_g_per_100g"], rec["fat_g_per_100g"], rec["carb_g_per_100g"], rec["kcal_per_100g"]
    if all(isinstance(x, float) for x in (p, f, c, kcal)):
        expected = 4 * p + 9 * f + 4 * c  # type: ignore[operator]
        if abs(kcal - expected) > max(KCAL_TOLERANCE_ABS, KCAL_TOLERANCE_REL * expected):  # type: ignore[operator]
            flags.append("kcal_atwater_mismatch")

    rec["quality_flags"] = sorted(set(flags))
    return rec


def build_catalog(rows: Iterable[Dict[str, str]], source_version: str) -> List[Dict[str, object]]:
    return [build_record(code, group, source_version) for code, group in group_rows(rows).items()]


def report(records: List[Dict[str, object]], source_version: str) -> Dict[str, object]:
    flag_counts: Counter = Counter(f for r in records for f in r["quality_flags"])  # type: ignore[union-attr]
    return {
        "source": SOURCE,
        "source_version": source_version,
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "foods": len(records),
        "averages": sum(1 for r in records if r["is_average"]),
        "with_reference_serving": sum(1 for r in records if r["reference_serving_g"] is not None),
        "flagged_foods": sum(1 for r in records if r["quality_flags"]),
        "flag_counts": dict(flag_counts.most_common()),
        "categories": dict(Counter(r["category"] for r in records).most_common()),
        "thresholds": {"macro_sum_max_g": MACRO_SUM_MAX_G, "kcal_tolerance_abs": KCAL_TOLERANCE_ABS,
                       "kcal_tolerance_rel": KCAL_TOLERANCE_REL},
    }


def write_outputs(records: List[Dict[str, object]], rep: Dict[str, object], out_dir: Path) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path, rep_path = out_dir / "food_catalog.csv", out_dir / "import_report.json"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLUMNS)
        w.writeheader()
        for r in records:
            w.writerow(dict(r, quality_flags=";".join(r["quality_flags"])))  # type: ignore[arg-type]
    rep_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return [csv_path, rep_path]


def load_env_file(path: Path) -> Dict[str, str]:
    env: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def chunks(items: List[Dict[str, object]], size: int) -> Iterator[List[Dict[str, object]]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


def upsert(records: List[Dict[str, object]], url: str, key: str, batch: int = 500) -> int:
    """Upsert on (source, source_code). Never deletes. Errors print only the status code."""
    endpoint = f"{url.rstrip('/')}/rest/v1/food_catalog?on_conflict=source,source_code"
    now = datetime.now(timezone.utc).isoformat()
    sent = 0
    for part in chunks(records, batch):
        body = json.dumps([dict(r, imported_at=now) for r in part]).encode()
        req = urllib.request.Request(endpoint, data=body, method="POST", headers={
            "apikey": key, "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        })
        try:
            with urllib.request.urlopen(req, timeout=30):
                pass
        except urllib.error.HTTPError as e:
            raise SystemExit(f"Supabase 回應 HTTP {e.code}，已送出 {sent} 筆後停止。") from None
        sent += len(part)
        print(f"  已寫入 {sent}/{len(records)}")
    return sent


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", type=Path, help="20_2.csv.zip or the extracted CSV")
    p.add_argument("--out-dir", type=Path, required=True,
                   help="where to write food_catalog.csv and import_report.json (keep it outside the repo)")
    p.add_argument("--source-version", help="override the version label (default: file name@date)")
    p.add_argument("--apply", action="store_true", help="upsert into Supabase (default: dry run only)")
    p.add_argument("--env-file", type=Path, help="read SUPABASE_URL / SUPABASE_SECRET_KEY from this file")
    args = p.parse_args(argv)

    stream, version = open_csv(args.source)
    version = args.source_version or version
    with stream:
        records = build_catalog(csv.DictReader(stream), version)
    rep = report(records, version)
    for path in write_outputs(records, rep, args.out_dir):
        print(f"已輸出 {path}")
    print(f"食品 {rep['foods']} 筆（平均值 {rep['averages']}），有參考份量 {rep['with_reference_serving']}，"
          f"有疑點 {rep['flagged_foods']}：{rep['flag_counts']}")

    if not args.apply:
        print("Dry run：沒有寫入資料庫。確認輸出後，加 --apply 才會寫入。")
        return 0
    env = dict(os.environ)
    if args.env_file:
        env.update(load_env_file(args.env_file))
    url, key = env.get("SUPABASE_URL"), env.get("SUPABASE_SECRET_KEY")
    if not url or not key:
        print("缺少 SUPABASE_URL 或 SUPABASE_SECRET_KEY。", file=sys.stderr)
        return 1
    upsert(records, url, key)
    print("完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
