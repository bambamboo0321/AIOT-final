#!/usr/bin/env python3
"""E2 drink-event detection: Precision / Recall / F1 against a hand-labelled sheet.

Inputs (CSV, UTF-8, see the templates next to this file and experiments/E2.md):

  labels.csv   one row per operation the tester did (the ground truth)
               op_id,time,action,should_record,actual_g,user,note
  records.csv  one row per record the system produced, for each method
               method,record_id,time,amount_g,status,prompted

Matching, per method: a record and an operation are a pair when their times are at most
--tolerance-s apart; pairs are taken one-to-one, closest first.

  matched, should_record=1   -> TP
  matched, should_record=0   -> FP (attributed to that operation's action)
  record without operation   -> FP (action "unlabelled")
  should_record=1, unmatched -> FN

Records with status rejected/cancelled do not count (the user removed them). Pending records
count as recorded unless --pending-negative. Records whose record_id is listed in
--exclude (experiments/excluded_sensor_events.txt) are dropped first.

Python 3.9+, standard library only.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime

ACTIONS = ("drink", "pour", "spill", "swap", "touch")
REMOVED = {"rejected", "cancelled"}


class InputError(ValueError):
    pass


def parse_time(text, where):
    raw = (text or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        t = datetime.fromisoformat(raw)
    except ValueError:
        raise InputError(f"{where}: bad time {text!r}") from None
    if t.tzinfo is None:
        raise InputError(f"{where}: time needs a UTC offset, e.g. 2026-12-18T10:00:00+08:00")
    return t


def _float(text, where, required=False):
    raw = (text or "").strip()
    if not raw:
        if required:
            raise InputError(f"{where}: value required")
        return None
    try:
        return float(raw)
    except ValueError:
        raise InputError(f"{where}: not a number {text!r}") from None


def read_labels(rows):
    ops, seen = [], set()
    for i, r in enumerate(rows, start=2):
        where = f"labels line {i}"
        op_id = (r.get("op_id") or "").strip()
        if not op_id or op_id in seen:
            raise InputError(f"{where}: op_id missing or repeated")
        seen.add(op_id)
        action = (r.get("action") or "").strip()
        if action not in ACTIONS:
            raise InputError(f"{where}: action must be one of {', '.join(ACTIONS)}")
        flag = (r.get("should_record") or "").strip()
        if flag not in ("0", "1"):
            raise InputError(f"{where}: should_record must be 0 or 1")
        ops.append({"op_id": op_id, "time": parse_time(r.get("time"), where), "action": action,
                    "should_record": flag == "1", "actual_g": _float(r.get("actual_g"), where)})
    return ops


def read_records(rows, exclude=frozenset(), pending_negative=False):
    """-> ({method: [record]}, Counter of dropped). Removed records stay in the list with
    counted=False: they cannot match, but a confirmation they asked for is still user effort."""
    recs, dropped = defaultdict(list), Counter()
    for i, r in enumerate(rows, start=2):
        where = f"records line {i}"
        method = (r.get("method") or "").strip()
        rid = (r.get("record_id") or "").strip()
        if not method or not rid:
            raise InputError(f"{where}: method and record_id required")
        if rid in exclude:
            dropped["excluded"] += 1
            continue
        status = (r.get("status") or "").strip().lower()
        counted = not (status in REMOVED or (pending_negative and status == "pending"))
        if not counted:
            dropped[status] += 1
        recs[method].append({"record_id": rid, "time": parse_time(r.get("time"), where),
                             "amount_g": _float(r.get("amount_g"), where), "status": status,
                             "prompted": _bool(r.get("prompted")), "counted": counted})
    return recs, dropped


def _bool(text):
    return (text or "").strip().lower() in ("1", "true", "yes", "y")


def match(ops, recs, tolerance_s):
    pairs = sorted(
        (abs((r["time"] - o["time"]).total_seconds()), oi, ri)
        for oi, o in enumerate(ops) for ri, r in enumerate(recs)
        if abs((r["time"] - o["time"]).total_seconds()) <= tolerance_s)
    used_o, used_r, out = set(), set(), []
    for _, oi, ri in pairs:
        if oi in used_o or ri in used_r:
            continue
        used_o.add(oi)
        used_r.add(ri)
        out.append((oi, ri))
    return out


def _ratio(a, b):
    return None if b == 0 else round(a / b, 4)


def score(ops, all_recs, tolerance_s):
    recs = [r for r in all_recs if r["counted"]]
    pairs = match(ops, recs, tolerance_s)
    matched_o = {oi: ri for oi, ri in pairs}
    matched_r = {ri for _, ri in pairs}
    tp = sum(1 for oi in matched_o if ops[oi]["should_record"])
    fp_labelled = Counter(ops[oi]["action"] for oi in matched_o if not ops[oi]["should_record"])
    fp_unlabelled = len(recs) - len(matched_r)
    fp = sum(fp_labelled.values()) + fp_unlabelled
    fn = sum(1 for oi, o in enumerate(ops) if o["should_record"] and oi not in matched_o)
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = None if not precision or not recall else round(2 * precision * recall / (precision + recall), 4)

    by_action = {}
    for a in ACTIONS:
        idx = [i for i, o in enumerate(ops) if o["action"] == a]
        if idx:
            by_action[a] = {"operations": len(idx), "recorded": sum(1 for i in idx if i in matched_o)}
    if fp_unlabelled:
        by_action["unlabelled"] = {"operations": 0, "recorded": fp_unlabelled}

    errors = [abs(recs[matched_o[oi]]["amount_g"] - ops[oi]["actual_g"]) for oi in matched_o
              if ops[oi]["should_record"] and ops[oi]["actual_g"] is not None
              and recs[matched_o[oi]]["amount_g"] is not None]
    prompted = sum(1 for r in all_recs if r["prompted"])
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "by_action": by_action,
        "amount_mae_g": round(sum(errors) / len(errors), 2) if errors else None,
        "amount_n": len(errors),
        "prompts": prompted,
        "prompts_per_operation": _ratio(prompted, len(ops)),
    }


def evaluate(labels_rows, records_rows, tolerance_s=30.0, exclude=frozenset(), pending_negative=False):
    if tolerance_s <= 0:
        raise InputError("tolerance must be > 0")
    ops = read_labels(labels_rows)
    if not ops:
        raise InputError("labels: no operations")
    recs, dropped = read_records(records_rows, exclude, pending_negative)
    methods = sorted(recs)
    if not methods:
        raise InputError("records: no methods")
    return {
        "operations": len(ops),
        "should_record": sum(o["should_record"] for o in ops),
        "tolerance_s": tolerance_s,
        "dropped_records": dict(dropped),
        "methods": {m: score(ops, recs[m], tolerance_s) for m in methods},
    }


def _fmt(v):
    return "n/a" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)


def report(result):
    lines = [f"operations {result['operations']} (should record {result['should_record']}), "
             f"tolerance {result['tolerance_s']} s, dropped {result['dropped_records'] or 0}", ""]
    lines.append("method  TP  FP  FN  precision  recall  F1     amount MAE g (n)  prompts/op")
    for m, s in result["methods"].items():
        lines.append(f"{m:<6} {s['tp']:>3} {s['fp']:>3} {s['fn']:>3}  {_fmt(s['precision']):>9}  "
                     f"{_fmt(s['recall']):>6}  {_fmt(s['f1']):>5}  "
                     f"{_fmt(s['amount_mae_g']):>8} ({s['amount_n']})      {_fmt(s['prompts_per_operation'])}")
    lines.append("")
    lines.append("recorded / operations, by action")
    for m, s in result["methods"].items():
        parts = [f"{a} {v['recorded']}/{v['operations']}" for a, v in s["by_action"].items()]
        lines.append(f"{m:<6} " + ", ".join(parts))
    return "\n".join(lines)


def _read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _read_exclude(path):
    if not path:
        return frozenset()
    with open(path, encoding="utf-8") as f:
        return frozenset(line.split("#", 1)[0].strip() for line in f
                         if line.split("#", 1)[0].strip())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labels", required=True)
    ap.add_argument("--records", required=True)
    ap.add_argument("--tolerance-s", type=float, default=30.0,
                    help="max seconds between an operation and its record (default 30, not calibrated)")
    ap.add_argument("--exclude", help="file of record ids to drop, e.g. experiments/excluded_sensor_events.txt")
    ap.add_argument("--pending-negative", action="store_true",
                    help="count pending (unconfirmed) records as not recorded")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = ap.parse_args(argv)
    try:
        result = evaluate(_read_csv(args.labels), _read_csv(args.records), args.tolerance_s,
                          _read_exclude(args.exclude), args.pending_negative)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
