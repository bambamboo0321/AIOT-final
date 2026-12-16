"""Audit the saved run independently of the simulator and test the error counters."""
import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median

from .e3 import reconcile

ROOT = Path(__file__).parent/"e3_results"


def read(name):
    with (ROOT/name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_sequence_and_sessions():
    ops = read("operations.csv")
    summary, = read("summary.csv")
    assert len(ops) == int(summary["operations"]) == 1000
    assert Counter(int(o["trial"]) for o in ops) == {n: 50 for n in range(1, 21)}
    changes = 0
    for i, row in enumerate(ops):
        assert int(row["step"]) == i % 50 + 1
        if i % 50 == 0:
            user, version, session = None, 0, None
        assert row["previous_owner"] == (user or "")
        if row["action"] == "switch":
            assert row["actor"] != user and row["session_id"] != session
            changes += int(user is not None)
            user, version, session = row["actor"], version+1, row["session_id"]
        assert row["water_owner"] == row["food_owner"] == user
        assert row["session_id"] == session
        assert row["water_version"] == row["food_version"] == str(version)
        assert row["actual"] == row["expected"] and row["passed"] == "1"
    assert changes == int(summary["switches"])
    times = sorted(float(o["latency_ms"]) for o in ops)
    assert round(median(times),4) == float(summary["p50_ms"])
    assert times[949] == float(summary["p95_ms"])


def test_rebuild_ledger_from_inputs():
    ops = read("operations.csv")
    records = read("records.csv")
    summary, = read("summary.csv")
    water, expected, pauses = {}, {}, set()
    expired = still_open = 0
    for o in ops:
        eid, action = o["event_id"], o["action"]
        if action == "start":
            water[eid] = (o["actor"], Decimal(o["before_g"]))
        elif action == "switch" and o["suspended"] == "1":
            assert water[eid][0] == o["previous_owner"]
            pauses.add(eid)
        elif action == "midnight":
            expired += len(pauses)
            assert int(o["expired"]) == len(pauses)
            pauses.clear()
        elif action in ("resume","complete"):
            if action == "resume":
                pauses.remove(eid)
            user, grams = water.pop(eid)
            assert user == o["actor"]
            delta = grams-Decimal(o["after_g"])
            if delta >= 10:
                expected[eid] = ("water", user, "pending", delta)
        elif action == "food":
            if eid not in expected:
                expected[eid] = ("food", o["actor"], "before", Decimal(o["before_g"]))
            else:
                _, user, status, grams = expected[eid]
                assert user == o["actor"] and status == "before"
                expected[eid] = ("food", user, "after", grams-Decimal(o["after_g"]))
        if o["step"] == "50":
            still_open += len(pauses)
            pauses.clear()
    assert expired == int(summary["incomplete"]) and still_open == int(summary["open_end"])
    assert len(records) == len(expected) == len({r["record_id"] for r in records}) == int(summary["records"])
    for r in records:
        assert expected.pop(r["event_id"]) == (r["device"], r["actual_owner"], r["status"],
                                               Decimal(r["actual_quantity"]))
    assert not expected
    assert len(set((r["actual_owner"],r["device"]) for r in records)) == 6


def test_reconcile_detects_bad_data():
    truth = {"x": ("water","T1",2,15), "y": ("food","T2",3,100)}
    rows = reconcile(1, truth, [("x","water","T2",16,"pending","a"),
                                ("x","water","T1",15,"pending","b"),
                                ("z","food","T3",1,"before","c")])
    for key in ("duplicate","missing","wrong_owner","wrong_amount","unexpected"):
        assert sum(r[key] for r in rows) == 1
