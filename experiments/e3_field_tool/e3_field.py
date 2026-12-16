"""12/20 Field E3 (3 users x 2 scales) CSV template generator and auto-analyzer.

Follows the exact protocol and schemas defined in experiments/E3-field.md.
Uses only Python stdlib. Does not touch Pi, Supabase, or live services.
"""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

SWITCH_HEADERS = [
    "run_id", "phase", "round", "step_id", "from_user", "to_user", "request_id",
    "requested_at", "water_seen_at", "food_seen_at", "water_owner", "food_owner",
    "water_version", "food_version", "notice_at", "notice_event_id",
    "result", "latency_ms", "retry_of", "notes",
]

EVENT_HEADERS = [
    "run_id", "step_id", "trial_id", "device_id", "expected_owner", "cup_or_item",
    "start_at", "session_id", "start_version", "event_id", "before_g", "return_g",
    "new_baseline_g", "expected_records", "record_id", "source_event_id",
    "actual_owner", "status", "visible_to", "duplicate", "missing", "wrong_owner", "evidence",
]

MAIN_RING = [("U1", "U2"), ("U2", "U3"), ("U3", "U1"), ("U1", "U3"), ("U3", "U2"), ("U2", "U1")]
RESUME_CASES = [
    ("450->300", 450, 300, 1),
    ("450->450", 450, 450, 0),
    ("450->500", 450, 500, 0),
]
NEXT_USER = {"U1": "U2", "U2": "U3", "U3": "U1"}


def init_templates(out_dir: Path, run_id: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    switches_path = out_dir / "switches.csv"
    events_path = out_dir / "events.csv"

    switch_rows: list[dict] = []
    event_rows: list[dict] = []

    # 5 rounds x 6 directed transitions = 30 main switches, 60 expected device events
    step_num = 0
    for rnd in range(1, 6):
        cup_state = "cup_on_scale" if rnd % 2 == 1 else "empty_scale"
        for from_u, to_u in MAIN_RING:
            step_num += 1
            step_id = f"M{step_num:02d}"
            switch_rows.append({
                "run_id": run_id,
                "phase": "main",
                "round": rnd,
                "step_id": step_id,
                "from_user": from_u,
                "to_user": to_u,
                "notes": cup_state,
            })
            event_rows.append({
                "run_id": run_id,
                "step_id": step_id,
                "trial_id": f"{step_id}-W",
                "device_id": "water_scale_01",
                "expected_owner": to_u,
                "cup_or_item": f"{to_u}-cup (~100g drink)",
                "expected_records": 1,
            })
            event_rows.append({
                "run_id": run_id,
                "step_id": step_id,
                "trial_id": f"{step_id}-F",
                "device_id": "food_scale_01",
                "expected_owner": to_u,
                "cup_or_item": f"{to_u}-food-item",
                "expected_records": 1,
            })

    # 9 suspend-resume cases (3 users x 3 weight pairs) -> 18 scenario switches (excluded from 30 main)
    case_num = 0
    for owner in ("U1", "U2", "U3"):
        interloper = NEXT_USER[owner]
        for label, before_g, return_g, exp_rec in RESUME_CASES:
            case_num += 1
            s_a = f"R{case_num:02d}A"
            s_b = f"R{case_num:02d}B"
            switch_rows.append({
                "run_id": run_id, "phase": "suspend_resume", "round": case_num,
                "step_id": s_a, "from_user": owner, "to_user": interloper,
                "notes": f"{label} step1: {interloper} cuts in while {owner} lifted",
            })
            switch_rows.append({
                "run_id": run_id, "phase": "suspend_resume", "round": case_num,
                "step_id": s_b, "from_user": interloper, "to_user": owner,
                "notes": f"{label} step2: {owner} resumes and returns cup",
            })
            event_rows.append({
                "run_id": run_id,
                "step_id": s_b,
                "trial_id": f"R{case_num:02d}-W",
                "device_id": "water_scale_01",
                "expected_owner": owner,
                "cup_or_item": f"{owner}-cup ({label}g)",
                "before_g": before_g,
                "return_g": return_g,
                "expected_records": exp_rec,
            })

    with switches_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SWITCH_HEADERS, extrasaction="ignore")
        w.writeheader()
        for r in switch_rows:
            w.writerow({k: r.get(k, "") for k in SWITCH_HEADERS})

    with events_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=EVENT_HEADERS, extrasaction="ignore")
        w.writeheader()
        for r in event_rows:
            w.writerow({k: r.get(k, "") for k in EVENT_HEADERS})

    return switches_path, events_path


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(0.95 * len(s)) - 1))
    return s[idx]


def _truthy(val: str) -> bool:
    return str(val or "").strip().lower() in ("1", "true", "yes", "y")


def _rate_str(num: int, den: int) -> str:
    if den == 0:
        return "N/A (0/0)"
    return f"{(num / den) * 100:.2f}% ({num}/{den})"


def analyze(switches_path: Path, events_path: Path) -> dict:
    with switches_path.open("r", newline="", encoding="utf-8") as f:
        switches = list(csv.DictReader(f))
    with events_path.open("r", newline="", encoding="utf-8") as f:
        events = list(csv.DictReader(f))

    main_sw = [r for r in switches if (r.get("phase") or "main").strip() == "main"]
    sr_sw = [r for r in switches if (r.get("phase") or "").strip() == "suspend_resume"]

    def _switch_stats(rows: list[dict], planned_den: int) -> dict:
        executed = [r for r in rows if (r.get("result") or "").strip() != ""]
        untested = len(rows) - len(executed)
        timeouts = sum(1 for r in executed if r["result"].strip().lower() == "timeout")
        success_latencies: list[float] = []
        success = 0
        for r in executed:
            consistent = (
                r.get("result", "").strip().lower() == "ok"
                and r.get("water_owner", "").strip() == r.get("to_user", "").strip()
                and r.get("food_owner", "").strip() == r.get("to_user", "").strip()
                and r.get("water_version", "").strip() != ""
                and r.get("water_version", "").strip() == r.get("food_version", "").strip()
            )
            if consistent:
                success += 1
                lat_raw = (r.get("latency_ms") or "").strip()
                if lat_raw:
                    try:
                        success_latencies.append(float(lat_raw))
                    except ValueError:
                        pass
        return {
            "planned": planned_den,
            "executed": len(executed),
            "untested": untested,
            "success": success,
            "timeouts": timeouts,
            "success_rate": _rate_str(success, planned_den),
            "median_latency_ms": round(median(success_latencies), 2) if success_latencies else None,
            "p95_latency_ms": round(_p95(success_latencies), 2) if success_latencies else None,
        }

    # Event & misattribution audit (deduplicated by record_id per E3-field.md)
    seen_records: dict[str, dict] = {}
    duplicate_count = 0
    missing_count = 0
    unmatched_count = 0
    unauthorized_vis_count = 0

    for r in events:
        if _truthy(r.get("duplicate", "")):
            duplicate_count += 1
        if _truthy(r.get("missing", "")):
            missing_count += 1

        exp_owner = (r.get("expected_owner") or "").strip()
        vis_raw = (r.get("visible_to") or "").strip()
        if vis_raw and exp_owner:
            viewers = {v.strip() for v in vis_raw.replace(";", ",").split(",") if v.strip()}
            if any(v != exp_owner for v in viewers):
                unauthorized_vis_count += 1

        rec_id = (r.get("record_id") or "").strip()
        act_owner = (r.get("actual_owner") or "").strip()
        if not rec_id:
            if (r.get("expected_records") or "").strip() == "1" and (r.get("status") or "").strip() != "" and not _truthy(r.get("missing", "")):
                unmatched_count += 1
            continue
        if rec_id in seen_records:
            continue
        if not exp_owner or not act_owner:
            unmatched_count += 1
            continue
        seen_records[rec_id] = {
            "device_id": (r.get("device_id") or "").strip(),
            "expected_owner": exp_owner,
            "actual_owner": act_owner,
            "wrong": (act_owner != exp_owner) or _truthy(r.get("wrong_owner", "")),
        }

    def _misattrib(subset: list[dict]) -> dict:
        wrong = sum(1 for x in subset if x["wrong"])
        total = len(subset)
        return {"wrong": wrong, "total": total, "rate": _rate_str(wrong, total)}

    all_recs = list(seen_records.values())
    by_device = {
        dev: _misattrib([x for x in all_recs if x["device_id"] == dev])
        for dev in ("water_scale_01", "food_scale_01")
    }
    by_user = {
        u: _misattrib([x for x in all_recs if x["expected_owner"] == u])
        for u in ("U1", "U2", "U3")
    }

    return {
        "main_switches": _switch_stats(main_sw, 30),
        "suspend_resume_switches": _switch_stats(sr_sw, len(sr_sw) or 18),
        "misattribution": {
            "total": _misattrib(all_recs),
            "by_device": by_device,
            "by_user": by_user,
        },
        "integrity_issues": {
            "missing": missing_count,
            "duplicate": duplicate_count,
            "unmatched": unmatched_count,
            "unauthorized_visibility": unauthorized_vis_count,
        },
    }


def render_markdown(summary: dict) -> str:
    ms = summary["main_switches"]
    sr = summary["suspend_resume_switches"]
    ma = summary["misattribution"]
    ig = summary["integrity_issues"]
    lines = [
        "# E3 三人雙秤實機驗收自動統計報告",
        "",
        "## 1. 切換成功率與延遲",
        "",
        "| 項目 | 計畫數 | 已執行 | 未測 | 成功 | 逾時 | 成功率 | 中位延遲 (ms) | P95 延遲 (ms) |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|",
        f"| 主測換人 | {ms['planned']} | {ms['executed']} | {ms['untested']} | {ms['success']} | {ms['timeouts']} | {ms['success_rate']} | {ms['median_latency_ms'] if ms['median_latency_ms'] is not None else 'N/A'} | {ms['p95_latency_ms'] if ms['p95_latency_ms'] is not None else 'N/A'} |",
        f"| 暫停恢復情境 | {sr['planned']} | {sr['executed']} | {sr['untested']} | {sr['success']} | {sr['timeouts']} | {sr['success_rate']} | {sr['median_latency_ms'] if sr['median_latency_ms'] is not None else 'N/A'} | {sr['p95_latency_ms'] if sr['p95_latency_ms'] is not None else 'N/A'} |",
        "",
        "## 2. 錯誤歸屬率（依 `record_id` 去重）",
        "",
        "| 維度 | 錯誤歸屬率 |",
        "|---|---|",
        f"| 總計 | {ma['total']['rate']} |",
        f"| 水秤 (`water_scale_01`) | {ma['by_device']['water_scale_01']['rate']} |",
        f"| 食物秤 (`food_scale_01`) | {ma['by_device']['food_scale_01']['rate']} |",
        f"| U1 | {ma['by_user']['U1']['rate']} |",
        f"| U2 | {ma['by_user']['U2']['rate']} |",
        f"| U3 | {ma['by_user']['U3']['rate']} |",
        "",
        "## 3. 完整性與資料隔離異常（獨立列數，不以缺失冒充正確）",
        "",
        f"- 缺失紀錄（missing）：**{ig['missing']}**",
        f"- 重複紀錄（duplicate）：**{ig['duplicate']}**",
        f"- 無法對照（unmatched）：**{ig['unmatched']}**",
        f"- 越權可見（unauthorized_visibility）：**{ig['unauthorized_visibility']}**",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="E3 field test template generator & analyzer.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Generate blank switches.csv and events.csv for 12/20 field E3.")
    p_init.add_argument("--out-dir", type=Path, required=True)
    p_init.add_argument("--run-id", default="E3-20261220-01")

    p_ana = sub.add_parser("analyze", help="Analyze filled switches.csv and events.csv.")
    p_ana.add_argument("--switches", type=Path, required=True)
    p_ana.add_argument("--events", type=Path, required=True)
    p_ana.add_argument("--out-md", type=Path, default=None)
    p_ana.add_argument("--out-json", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.cmd == "init":
        sw, ev = init_templates(args.out_dir, args.run_id)
        print(f"Created {sw} and {ev}")
        return 0

    summary = analyze(args.switches, args.events)
    md = render_markdown(summary)
    if args.out_md:
        args.out_md.write_text(md, encoding="utf-8")
    if args.out_json:
        args.out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
