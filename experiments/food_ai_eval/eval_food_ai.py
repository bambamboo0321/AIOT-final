"""How far are AI nutrient estimates from the TFDA catalog? (E5 extension)

Takes foods that ARE in the catalog, asks the estimator as if they were
missing, and compares per-100 g values with the catalog.

Catalog input, either:
  * TFDA open data (data.gov.tw dataset 8543), long format with columns
    食品分類, 整合編號, 樣品名稱, 分析項, 每100克含量   (CSV, UTF-8 or UTF-8-BOM)
  * a wide CSV: name, energy_kcal, protein_g, fat_g, carbohydrate_g

Examples
  python3 experiments/food_ai_eval/eval_food_ai.py --catalog tfda.csv --dry-run
  GROQ_API_KEY=... python3 experiments/food_ai_eval/eval_food_ai.py --catalog tfda.csv \
      --foods 30 --out results/food-ai-eval.jsonl

--dry-run replaces the model with catalog values plus noise (tests the pipeline,
spends nothing). Without it, each food is one Groq call; --max-calls caps them.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import re
import sys
import time
from collections import OrderedDict, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend", "api"))

from nutrition_estimate import (  # noqa: E402
    NUTRIENTS, EstimateRejected, estimate_per_100g,
)

# TFDA 分析項 names, first match wins.
TFDA_ITEMS = {
    "energy_kcal": ("修正熱量", "熱量"),
    "protein_g": ("粗蛋白",),
    "fat_g": ("粗脂肪",),
    "carbohydrate_g": ("總碳水化合物",),
}


def clean_name(name):
    """Drop catalog-only notes a user would never type: 平均值, (7月取樣), (2025年取樣)."""
    name = re.sub(r"[（(][^()（）]*取樣[)）]", "", name)
    name = re.sub(r"平均值$", "", name)
    return name.strip() or name


def _num(text):
    try:
        v = float(str(text).replace(",", "").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def load_catalog(path):
    """Return [{name, category, per_100g}] with all four nutrients present."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    cols = set(rows[0])

    if {"name", *NUTRIENTS} <= cols:
        foods = []
        for r in rows:
            per = {k: _num(r[k]) for k in NUTRIENTS}
            if r["name"].strip() and None not in per.values():
                foods.append({"name": r["name"].strip(), "category": r.get("category", ""), "per_100g": per})
        return foods

    need = {"整合編號", "樣品名稱", "分析項", "每100克含量"}
    if not need <= cols:
        raise SystemExit(f"Unrecognised catalog columns: {sorted(cols)[:12]}")
    items = defaultdict(dict)
    meta = OrderedDict()
    for r in rows:
        fid = r["整合編號"].strip()
        meta.setdefault(fid, (r["樣品名稱"].strip(), r.get("食品分類", "").strip()))
        items[fid][r["分析項"].strip()] = _num(r["每100克含量"])
    foods = []
    for fid, (name, cat) in meta.items():
        per = {}
        for key, candidates in TFDA_ITEMS.items():
            per[key] = next((items[fid][c] for c in candidates if items[fid].get(c) is not None), None)
        if name and None not in per.values():
            foods.append({"id": fid, "name": clean_name(name), "catalog_name": name,
                          "category": cat, "per_100g": per})
    return foods


def sample(foods, n, seed):
    """Round-robin over categories so the sample covers many food groups."""
    rng = random.Random(seed)
    by_cat = defaultdict(list)
    for f in foods:
        by_cat[f["category"]].append(f)
    for lst in by_cat.values():
        rng.shuffle(lst)
    cats = sorted(by_cat)
    rng.shuffle(cats)
    picked = []
    while len(picked) < n and any(by_cat.values()):
        for c in cats:
            if by_cat[c] and len(picked) < n:
                picked.append(by_cat[c].pop())
    return picked


def dry_run_transport(truth_by_name, seed):
    rng = random.Random(seed)

    def transport(payload, _key):
        name = json.loads(payload["messages"][1]["content"].split("：", 1)[1])
        t = truth_by_name[name]
        noisy = {k: min(100.0, max(0.0, round(v * rng.uniform(0.8, 1.2), 1))) for k, v in t.items()}
        p, f, c = noisy["protein_g"], noisy["fat_g"], noisy["carbohydrate_g"]
        noisy["energy_kcal"] = min(900.0, round(4 * p + 4 * c + 9 * f, 1))
        return json.dumps({"recognized": True, "per_100g": noisy, "confidence": "medium"})

    return transport


def summarise(results):
    ok = [r for r in results if "estimate" in r]
    out = {"foods": len(results), "estimated": len(ok),
           "rejected": len(results) - len(ok),
           "rejections": dict(sorted(
               ((reason, sum(1 for r in results if r.get("rejected") == reason))
                for reason in {r["rejected"] for r in results if "rejected" in r})))}
    for k in NUTRIENTS:
        errs = [abs(r["estimate"][k] - r["truth"][k]) for r in ok]
        rel = [abs(r["estimate"][k] - r["truth"][k]) / r["truth"][k] for r in ok if r["truth"][k] >= 1]
        within = [e <= max(0.2 * r["truth"][k], 1.0) for e, r in zip(errs, ok)]
        out[k] = {
            "mae": round(sum(errs) / len(errs), 2) if errs else None,
            "mape_pct": round(100 * sum(rel) / len(rel), 1) if rel else None,
            "within_20pct": f"{sum(within)}/{len(within)}" if within else None,
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--foods", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20261216)
    ap.add_argument("--max-calls", type=int, default=35)
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--out", default="-")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    foods = sample(load_catalog(args.catalog), args.foods, args.seed)
    if not foods:
        raise SystemExit("No usable foods in catalog")
    truth = {f["name"].lower(): f["per_100g"] for f in foods}
    if len(truth) < len(foods):
        print("WARN: duplicate names after cleaning; dry-run truth may mix them", file=sys.stderr)

    if args.dry_run:
        transport, key = dry_run_transport(truth, args.seed), None
    else:
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise SystemExit("Set GROQ_API_KEY (or use --dry-run)")
        transport = None

    out = sys.stdout if args.out == "-" else open(args.out, "w", encoding="utf-8")
    results, calls = [], 0
    for f in foods:
        if calls >= args.max_calls:
            print(f"STOP: --max-calls {args.max_calls} reached", file=sys.stderr)
            break
        rec = {"type": "food", "name": f["name"], "catalog_name": f.get("catalog_name", f["name"]),
               "category": f["category"], "truth": f["per_100g"]}
        calls += 1
        try:
            est = estimate_per_100g(f["name"], api_key=key, transport=transport)
            rec["estimate"] = est.per_100g
            rec["confidence"] = est.confidence
            rec["model"], rec["prompt_version"] = est.model, est.prompt_version
        except EstimateRejected as exc:
            rec["rejected"] = exc.reason
            if exc.reason.startswith(("UPSTREAM_HTTP_429", "UPSTREAM_HTTP_401", "UPSTREAM_HTTP_403")) \
                    or exc.reason == "NO_API_KEY":
                print(f"STOP: {exc.reason} (rate limit, bad key or blocked request)", file=sys.stderr)
                results.append(rec)
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                break
        results.append(rec)
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        print(f"  {f['name'][:20]:<20} {'OK' if 'estimate' in rec else rec['rejected']}", file=sys.stderr)
        if not args.dry_run:
            time.sleep(args.sleep)

    summary = {"type": "summary", "dry_run": args.dry_run, "calls": calls, **summarise(results)}
    out.write(json.dumps(summary, ensure_ascii=False) + "\n")
    if out is not sys.stdout:
        out.close()
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False), file=sys.stderr)


if __name__ == "__main__":
    main()
