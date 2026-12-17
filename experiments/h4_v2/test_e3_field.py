"""Synthetic checks only. No field measurements."""
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from .e3_field import FIELDS, analyze, export, init, load, report, plan


@pytest.fixture
def sample(tmp_path):
    folder = tmp_path/"practice"
    folder.mkdir()
    (folder/"mode.txt").write_text("practice")
    save(folder, plan())
    data = load(folder)
    for i, row in enumerate(data["switches"], 1):
        start = datetime(2026, 12, 20, 8, tzinfo=timezone(timedelta(hours=8))) + timedelta(minutes=i)
        row.update(request_id=f"rq{i}", requested_at=start.isoformat(), previous_version=str(i),
                   water_at=start.isoformat(), food_at=(start+timedelta(milliseconds=i*100)).isoformat(),
                   water_owner=row["to_user"], food_owner=row["to_user"], notice_at=start.isoformat(),
                   water_version=str(i+1), food_version=str(i+1), water_session=f"s{i}", food_session=f"s{i}")
    for t in data["trials"]:
        t.update(checked="1", source_id="source-"+t["trial"])
        if t["expected_records"] == "1":
            data["records"].append(dict(trial=t["trial"], record_id="r-"+t["trial"], source_id=t["source_id"],
                                        actual_owner=t["expected_owner"], visible_to=t["expected_owner"],
                                        status="complete" if t["device"] == "food" else "pending"))
    return folder, data


def save(folder, data):
    for name, rows in data.items():
        if name not in FIELDS:
            continue
        export(folder/(name+".csv"), FIELDS[name].split(), rows)


def test_plan_and_empty_report(sample):
    folder, data = sample
    result = report(folder)
    assert [m["untested"] for m in result["metrics"]] == [30, 18]
    assert [m["unchecked"] for m in result["metrics"]] == [60, 18]
    assert all(g["wrong_pct"] is None for g in result["ownership"])
    assert "N/A" in (folder/"report.html").read_text()
    directions = Counter((r["from_user"], r["to_user"]) for r in data["switches"][:30])
    assert len(directions) == 6 and set(directions.values()) == {5}
    with pytest.raises(FileExistsError):
        init(folder, "field")


def test_complete_practice(sample):
    folder, data = sample
    save(folder, data)
    result = report(folder)
    main, extra = result["metrics"]
    assert main["success"] == 30 and extra["success"] == 18
    assert main["median_ms"] == 1550 and main["p95_ms"] == 2900
    assert [g["records"] for g in result["ownership"]] == [60, 30, 30, 20, 20, 20, 12, 3, 9, 4, 4, 4]
    assert not result["issues"] and result["mode"] == "practice"
    assert "演練資料" in (folder/"report.html").read_text()
    assert all((folder/name).stat().st_size for name in ("summary.json", "ownership.csv", "metrics.csv"))


def test_faults_and_state_replay(sample):
    _, data = sample
    rows = data["records"]
    rows[0]["actual_owner"] = "U3"
    rows.append(dict(rows[0], status="confirmed", visible_to="U2|U3"))
    rows.append(dict(rows[1], record_id="duplicate"))
    rows[2]["source_id"] = "other"
    rows[3]["status"] = "open"
    rows.pop(4)
    extra = next(t for t in data["trials"] if t["expected_records"] == "0")
    rows.append(dict(rows[1], trial=extra["trial"], source_id=extra["source_id"], record_id="unexpected"))
    rows.append(dict(rows[1], trial="unknown", record_id="orphan"))
    result = analyze(data)
    main, resume = result["metrics"]
    assert result["orphan_records"] == resume["unexpected"] == 1
    assert main["leak"] == main["duplicate"] == main["unmatched"] == main["missing"] == main["food_unfinished"] == 1
    assert result["ownership"][0] == dict(phase="main", group="all", records=59, wrong=1, wrong_pct=1.695)


def test_deadline_and_snapshot(sample):
    _, data = sample
    rows = data["switches"]
    for row, ms in zip(rows, [10000, 10001]):
        row["food_at"] = (datetime.fromisoformat(row["requested_at"])+timedelta(milliseconds=ms)).isoformat()
    rows[2]["water_version"] = rows[2]["previous_version"]
    rows[3]["food_session"] = "stale"
    rows[4]["water_at"] = ""
    rows[5]["water_owner"] = "U3"
    rows[6]["food_version"] = ""
    m = analyze(data)["metrics"][0]
    assert (m["success"], m["timeout"], m["mismatch"], m["incomplete"]) == (24, 2, 3, 1)
    assert m["success_pct"] == 80


@pytest.mark.parametrize("fault", ["duplicate_step", "owner", "timestamp", "request", "conflicting_record"])
def test_reject_invalid_input(sample, fault):
    folder, data = sample
    a, b = data["switches"][:2]
    if fault == "duplicate_step":
        b["step"] = a["step"]
    elif fault == "owner":
        data["trials"][0]["expected_owner"] = "U1"
    elif fault == "timestamp":
        a["water_at"] = "2026-12-20T08:00:00"
    elif fault == "request":
        b["request_id"] = a["request_id"]
    else:
        data["records"].append(dict(data["records"][0], actual_owner="U3"))
    save(folder, data)
    with pytest.raises(ValueError):
        report(folder)


def test_two_sheets_simulation_and_svg(tmp_path):
    from xml.etree import ElementTree
    init(tmp_path/"run", "practice", simulate=True)
    folder = tmp_path/"run"
    assert {p.name for p in folder.iterdir()} == {"events.csv", "switches.csv"}
    result = report(folder)
    main, extra = result["metrics"]
    assert (main["success"], main["median_ms"], main["p95_ms"]) == (30, 1550, 2900)
    assert (extra["success"], extra["median_ms"], extra["p95_ms"]) == (18, 3950, 4800)
    assert [g["records"] for g in result["ownership"] if g["group"] == "all"] == [60, 12]
    assert not result["issues"]
    svg = (folder/"overview.svg").read_text()
    assert "演練資料" in svg and "2900 ms" in svg and svg in (folder/"report.html").read_text()
    ElementTree.fromstring(svg)


def test_field_empty_and_unchecked(tmp_path):
    from .e3_field import EVENT, read_sheet
    folder = tmp_path/"field"
    init(folder, "field")
    result = report(folder)
    assert [m["untested"] for m in result["metrics"]] == [30, 18]
    rows = list(read_sheet(folder/"events.csv", EVENT))
    rows[0].update(record_id="id", event_id="src", source_event_id="src", actual_owner="U2", visible_to="U2")
    export(folder/"events.csv", EVENT, rows)
    result = report(folder)
    assert result["metrics"][0]["unverified_records"] == 1
    assert result["ownership"][0]["wrong_pct"] is None


def test_two_sheet_faults_and_retry(tmp_path):
    from .e3_field import EVENT, SWITCH, read_sheet
    folder = tmp_path/"faults"
    init(folder, "practice", simulate=True)
    rows = list(read_sheet(folder/"switches.csv", SWITCH))
    rows.append(dict(rows[0], request_id="retry", retry_of=rows[0]["request_id"]))
    rows[0].update(result="timeout", food_seen_at="")
    rows[1].update(food_seen_at="")
    rows[3].update(water_session="s4", food_session="s4")
    export(folder/"switches.csv", SWITCH, rows)
    events = list(read_sheet(folder/"events.csv", EVENT))
    events[0].update(actual_owner="U3")
    events.append(dict(events[0], visible_to="U2 | U3", status="confirmed"))
    events.append(dict(events[1], record_id="another"))
    events[2].update(record_id="", source_event_id="", actual_owner="", status="", visible_to="")
    export(folder/"events.csv", EVENT, events)
    result = report(folder)
    m = result["metrics"][0]
    assert (m["success"], m["timeout"], m["incomplete"], m["mismatch"], m["retries"]) == (27, 1, 1, 1, 1)
    assert m["missing"] == m["duplicate"] == m["leak"] == 1
    assert result["ownership"][0] == dict(phase="main", group="all", records=60, wrong=1, wrong_pct=1.667)


@pytest.mark.parametrize("field,value", [("actual_owner", "T1"), ("mode", "practice"), ("run_id", "other"),
                                          ("event_id", "88cc2df0-fc43-49ce-b271-646613bbe0c8"),
                                          ("expected_owner", "U3"), ("device_id", "wrong")])
def test_isolate_runs(tmp_path, field, value):
    from .e3_field import EVENT, read_sheet
    folder = tmp_path/"field"
    init(folder, "field")
    events = list(read_sheet(folder/"events.csv", EVENT))
    events[0][field] = value
    export(folder/"events.csv", EVENT, events)
    with pytest.raises(ValueError):
        report(folder)


def test_original_two_headers_no_invented_results(tmp_path):
    from .e3_field import EVENT, SWITCH, sheets
    switches, events = sheets("practice", "original")
    for fields, name, rows in ((SWITCH[:20], "switches", switches), (EVENT[:23], "events", events)):
        export(tmp_path/(name+".csv"), fields, [{k: r.get(k, "") for k in fields} for r in rows if not (name == "events" and r["step_id"].startswith("R") and r["device_id"] == "food_scale_01")])
    result = report(tmp_path)
    assert result["metrics"][1]["unchecked"] == 18
    assert "舊雙表" in result["issues"][0]
