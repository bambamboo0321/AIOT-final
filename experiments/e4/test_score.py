import csv
from uuid import uuid4
from collections import Counter
import pytest
from .score import FIELDS, load, report, schedule, template


def save(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_plan(tmp_path):
    path = tmp_path/"blank.csv"
    template(path)
    assert load(path) == [] and "N/A" in report([])
    with pytest.raises(FileExistsError):
        template(path)
    rows = list(schedule())
    assert len(rows) == 24
    assert set(Counter((r["person"], r["task"], r["method"]) for r in rows).values()) == {1}
    assert set(Counter((r["person"], r["task"][0], r["method"]) for r in rows
                       if int(r["order"]) <= 4).values()) == {1}


def test_scoring(tmp_path):
    path = tmp_path/"synthetic.csv"
    rows = list(schedule())
    for r in rows:
        r.update(status="done", seconds=30 if r["method"] == "manual" else 20,
                 steps=4, corrections=1, truth=100, saved=105, owner_ok=1, item_ok=1,
                 evidence="local", sensor_event_id=str(uuid4()) if r["method"] == "smart"
                 and r["task"].startswith("W") else "")
    save(path, rows)
    data = load(path)
    assert all(r["accurate"] for r in data)
    assert report(data).count("+10.00 秒") == 2
    rows[0].update(status="missing", saved="", item_ok="", owner_ok="")
    rows[1].update(status="timeout", seconds=180, saved="", item_ok="", owner_ok="")
    rows[2].update(saved=106)
    rows[3].update(item_ok=0)
    save(path, rows)
    data = load(path)
    assert not data[2]["accurate"] and not data[3]["accurate"]
    assert "1/6 (16.7%)" in report(data) and report(data).count("配對節省 | 5/6") == 2


@pytest.mark.parametrize("bad", [dict(seconds="nan"), dict(owner_ok=0), dict(method="other"),
                                 dict(corrections=5), dict(evidence="")])
def test_invalid(tmp_path, bad):
    rows = list(schedule())
    rows[0].update(status="done", seconds=30, steps=4, corrections=1, truth=100,
                   saved=100, owner_ok=1, item_ok=1, evidence="local")
    rows[0].update(bad)
    path = tmp_path/"invalid.csv"
    save(path, rows)
    with pytest.raises(ValueError):
        load(path)


def test_exclude_sensor_events(tmp_path):
    path = tmp_path/"excluded.csv"
    rows = list(schedule())
    water = [r for r in rows if r["task"][0] == "W" and r["method"] == "smart"]
    for r in water[:2]:
        r.update(status="done", seconds=12, steps=3, corrections=0, truth=100,
                 saved=100, owner_ok=1, item_ok=1, evidence="local",
                 sensor_event_id="88cc2df0-fc43-49ce-b271-646613bbe0c8")
    save(path, rows)
    with pytest.raises(ValueError, match="重複或排除"):
        load(path)
    for r in water[:2]:
        r["sensor_event_id"] = "00000000-0000-4000-8000-000000000001"
    save(path, rows)
    with pytest.raises(ValueError, match="重複或排除"):
        load(path)
