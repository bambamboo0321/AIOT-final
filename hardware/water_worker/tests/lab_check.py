"""End-to-end: this Worker (client + outbox + FSM + DM) against pi-57's H4 lab API.

Runs the real FastAPI routes and SQL from `experiments/h4_v2` on a throw-away
PostgreSQL. Not collected by unittest discovery (needs psycopg, fastapi,
httpx and pgserver). From a checkout of the H4 API branch:

    PYTHONPATH=<this repo>/hardware python3 -m pytest -q <this repo>/hardware/water_worker/tests/lab_check.py

Covers: normal drink, switch while lifted -> suspend -> resume via baseline,
old cup ignored after a switch, API outage with in-order resend, a start made
stale by a switch while offline, 9.999 g, restart with a non-empty outbox,
and one DM per record.
"""

import tempfile
from functools import partial
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from experiments.h4_v2.api import create_app
from experiments.h4_v2.local_pg import private_cluster

from water_worker.client import H4Client, Unavailable
from water_worker.runner import Worker

KEY = "lab-worker"
T1_DISCORD = "100000000000000001"


class Rig:
    def __init__(self, client, data_dir):
        self.http = client
        self.down = False
        self.dms = []
        self.dm = type("DM", (), {"send": lambda _, item: self.dms.append(item) or "sent"})()
        self.data_dir = data_dir
        self.worker = self.new_worker()

    def transport(self, method, url, headers, body):
        if self.down:
            raise Unavailable("down")
        r = self.http.request(method, url.replace("http://lab", ""), headers=headers, json=body)
        return r.status_code, (r.json() if r.content else None)

    def new_worker(self):
        api = H4Client("http://lab", KEY, transport=self.transport)
        return Worker(api, self.data_dir, dm=self.dm, clock=lambda: 1_700_000_000.0)

    def switch(self, who):
        version = self.http.get("/internal/sensor/devices/water_scale_01/binding",
                                headers={"X-SmartIntake-Sensor-Key": KEY}).json().get("session_version") or 0
        r = self.http.post("/h4", headers={"Authorization": "Bearer " + who},
                           json=dict(request_id=str(uuid4()), action="switch", version=version))
        assert r.status_code == 200, r.text

    def poll(self):
        self.worker.poll_binding()

    def feed(self, *weights):
        for w in weights:
            self.worker.on_weight(w)

    def records(self, db):
        return db.execute("SELECT e.owner, r.ml, r.status FROM h4_lab.record r "
                          "JOIN h4_lab.water_event e ON r.source_event_id=e.id ORDER BY e.returned_at").fetchall()


CUP_ON = (450, 450, 450)
LIFT = (0, 0)


@pytest.fixture(scope="module")
def cluster():
    with private_cluster() as sock:
        yield sock


@pytest.fixture
def lab(cluster):
    connect = partial(psycopg.connect, host=cluster, hostaddr="", port=5432, user="h4",
                      dbname="postgres", autocommit=True)
    from pathlib import Path
    import experiments.h4_v2 as pkg
    with connect() as db:
        db.execute("DROP SCHEMA IF EXISTS h4_lab CASCADE")
        db.execute((Path(pkg.__file__).parent / "schema.sql").read_text())
        app = create_app(connect, {"a": "T1", "b": "T2"}, KEY)
        with TestClient(app) as http, tempfile.TemporaryDirectory() as tmp:
            yield Rig(http, tmp), db


def test_normal_drink_sends_one_dm(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON, *LIFT, 300, 300, 300)
    assert rig.records(db) == [("T1", 150, "pending")]
    assert [(d["amount_ml"], d["recipient_discord_id"]) for d in rig.dms] == [(150, T1_DISCORD)]
    assert len(rig.worker.api) == 0 and len(rig.worker.dms) == 0


def test_switch_while_lifted_suspends_then_resumes(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON, *LIFT)                      # T1 lifts at 450
    rig.switch("b"); rig.poll()                   # T2 takes over; T1 event suspended
    rig.feed(620, 620, 620)                       # T2's cup -> T2 baseline
    rig.switch("a"); rig.poll()                   # T1 back; T2's cup still on scale
    rig.feed(*LIFT)                               # remove T2's cup: not a drink
    rig.feed(300, 300, 300)                       # T1 puts back -> resume 450-300
    assert rig.records(db) == [("T1", 150, "pending")]
    assert [d["recipient_discord_id"] for d in rig.dms] == [T1_DISCORD]
    assert db.execute("SELECT baseline FROM h4_lab.station").fetchone()[0] == 300


def test_outage_resends_in_order(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON)
    rig.down = True
    rig.feed(*LIFT, 320, 320, 320)                # start + complete queued
    assert len(rig.worker.api) == 2 and rig.records(db) == []
    rig.down = False
    rig.worker.flush()
    assert rig.records(db) == [("T1", 130, "pending")]
    assert len(rig.worker.api) == 0 and len(rig.dms) == 1


def test_restart_with_queued_events(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON)
    rig.down = True
    rig.feed(*LIFT, 330, 330, 330)
    rig.worker = rig.new_worker()                 # process restarts, same data dir
    rig.down = False
    rig.worker.flush()
    assert rig.records(db) == [("T1", 120, "pending")]


def test_start_made_stale_while_offline_is_quarantined(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON)
    rig.down = True
    rig.feed(*LIFT)                               # start queued with T1's version
    rig.down = False
    rig.switch("b")                               # T2 switches before the start arrives
    rig.down = True
    rig.feed(300, 300, 300)                       # complete queued too
    rig.down = False
    rig.worker.flush()
    assert rig.records(db) == [] and rig.dms == []
    refused = [k for k, _ in rig.worker.events if k.endswith("_refused")]
    assert refused == ["start_refused", "return_refused"]
    assert len(rig.worker.api) == 0 and len(list(rig.worker.api.dead.glob("*.json"))) == 2


def test_raw_threshold(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(400, 400, 400, *LIFT, 390.001, 390.001, 390.001)
    assert rig.records(db) == [] and ("outcome", "no_record") in rig.worker.events
    rig.feed(*LIFT, 380.001, 380.001, 380.001)
    assert rig.records(db) == [("T1", 10, "pending")]


def test_no_owner_records_nothing(lab):
    rig, db = lab
    rig.poll()
    rig.feed(*CUP_ON, *LIFT, 300, 300, 300)
    assert rig.records(db) == [] and len(rig.worker.api) == 0


def cancel(rig, who, event_id):
    r = rig.http.post("/h4", headers={"Authorization": "Bearer " + who},
                      json=dict(request_id=str(uuid4()), action="cancel", event_id=event_id))
    assert r.status_code == 200, r.text


def test_cancelled_by_reminder_button_then_next_drink_records(lab):
    rig, db = lab
    rig.switch("a"); rig.poll()
    rig.feed(*CUP_ON, *LIFT)                       # T1 lifts at 450
    event_id = rig.worker.fsm.event_id
    cancel(rig, "a", event_id)                     # "取消這次" on the 10-minute reminder
    rig.feed(300, 300, 300)                        # cup back: complete is refused
    assert rig.records(db) == [] and rig.dms == []
    assert len(rig.worker.api) == 0                # outbox not stuck
    assert ("return_refused", "EVENT_CONFLICT") in rig.worker.events
    rig.feed(300, 300, 300)                        # worker re-establishes the baseline
    rig.feed(*LIFT, 200, 200, 200)                 # next drink is recorded normally
    assert rig.records(db) == [("T1", 100, "pending")]
