"""Unit tests for the 12/20 field E3 CSV generator and auto-analyzer."""
import csv
from pathlib import Path

from . import e3_field


def test_init_generates_exact_e3_field_schedule(tmp_path: Path):
    sw_path, ev_path = e3_field.init_templates(tmp_path, "E3-TEST-01")
    with sw_path.open(encoding="utf-8") as f:
        sw = list(csv.DictReader(f))
    with ev_path.open(encoding="utf-8") as f:
        ev = list(csv.DictReader(f))

    main_sw = [r for r in sw if r["phase"] == "main"]
    sr_sw = [r for r in sw if r["phase"] == "suspend_resume"]
    assert len(main_sw) == 30
    assert len(sr_sw) == 18  # 9 cases x 2 switches
    assert len(ev) == 60 + 9  # 60 main device events + 9 suspend-resume water events

    # Each user takes over exactly 10 times in the 30 main switches
    for u in ("U1", "U2", "U3"):
        assert sum(1 for r in main_sw if r["to_user"] == u) == 10

    # Blank templates should report N/A for misattribution and 0 executed switches
    summary = e3_field.analyze(sw_path, ev_path)
    assert summary["main_switches"]["executed"] == 0
    assert summary["main_switches"]["untested"] == 30
    assert summary["misattribution"]["total"]["rate"] == "N/A (0/0)"


def test_analyze_detects_perfect_run_and_integrity_faults(tmp_path: Path):
    sw_path, ev_path = e3_field.init_templates(tmp_path, "E3-TEST-02")

    with sw_path.open(encoding="utf-8") as f:
        sw = list(csv.DictReader(f))
    for i, r in enumerate(sw, start=1):
        if r["phase"] == "main":
            r["water_owner"] = r["to_user"]
            r["food_owner"] = r["to_user"]
            r["water_version"] = str(i)
            r["food_version"] = str(i)
            r["result"] = "timeout" if i == 30 else "ok"
            r["latency_ms"] = "" if i == 30 else str(200 + i * 10)
    with sw_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=e3_field.SWITCH_HEADERS)
        w.writeheader()
        w.writerows(sw)

    with ev_path.open(encoding="utf-8") as f:
        ev = list(csv.DictReader(f))
    # Fill 4 records: 1 normal water, 1 misattributed food, 1 duplicate of normal water, 1 unauthorized visibility + missing
    ev[0]["record_id"] = "rec-1"
    ev[0]["actual_owner"] = ev[0]["expected_owner"]
    ev[0]["visible_to"] = ev[0]["expected_owner"]

    ev[1]["record_id"] = "rec-2"
    ev[1]["actual_owner"] = "U3"  # wrong owner (expected U2)
    ev[1]["visible_to"] = f"{ev[1]['expected_owner']},U3"

    ev[2]["record_id"] = "rec-1"  # duplicate record_id -> deduplicated from misattribution denominator
    ev[2]["actual_owner"] = ev[0]["expected_owner"]
    ev[2]["duplicate"] = "1"

    ev[3]["missing"] = "1"

    with ev_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=e3_field.EVENT_HEADERS)
        w.writeheader()
        w.writerows(ev)

    summary = e3_field.analyze(sw_path, ev_path)
    assert summary["main_switches"]["success"] == 29
    assert summary["main_switches"]["timeouts"] == 1
    assert summary["main_switches"]["median_latency_ms"] == 350.0
    assert summary["misattribution"]["total"]["wrong"] == 1
    assert summary["misattribution"]["total"]["total"] == 2
    assert summary["integrity_issues"]["duplicate"] == 1
    assert summary["integrity_issues"]["missing"] == 1
    assert summary["integrity_issues"]["unauthorized_visibility"] == 1

    md = e3_field.render_markdown(summary)
    assert "50.00% (1/2)" in md
    assert "29" in md
