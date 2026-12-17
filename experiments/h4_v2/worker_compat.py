"""Run the same pinned WaterFSM scenarios with FakeServer and the H4 lab."""
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from .api import create_app
from .local_pg import private_cluster
from .sensor import WATER

REVISION = "8f6efaae6f05f8a4c29b324c863d98c864fd2290"
ROOT = Path(__file__).resolve().parent
SENSOR = "/internal/sensor"
DEVICE = f"{SENSOR}/devices/{WATER}"
USERS = {"U1": "T1", "U2": "T2", "U3": "T3"}
ALIASES = {member: alias for alias, member in USERS.items()}


class Bridge:
    """Expose the test rig's interface over HTTP, inspecting effects in the lab."""

    def __init__(self, db, client):
        self.db = db
        self.client = client
        self.ids = {}
        self.sessions = {}
        db.execute("""
            TRUNCATE h4_lab.water_event, h4_lab.outbox, h4_lab.record,
                     h4_lab.receipt, h4_lab.worker_receipt;
            UPDATE h4_lab.station SET owner=NULL, version=0, session_id=NULL, baseline=NULL;
        """)

    def switch_to(self, user):
        response = self.client.post(
            "/h4", headers={"Authorization": "Bearer " + user},
            json=dict(request_id=str(uuid4()), action="switch", version=self.binding() or 0),
        )
        assert response.raise_for_status().json()["owner"] == USERS[user]

    def binding(self):
        data = self.client.get(DEVICE + "/binding").raise_for_status().json()
        if data["state"] == "unbound":
            return None
        self.sessions[data["session_version"]] = data["session_id"]
        return data["session_version"]

    def post(self, path, **body):
        body["observed_at"] = datetime.now(timezone.utc).isoformat()
        return self.client.post(path, json=body)

    def baseline(self, version, weight_g):
        response = self.post(DEVICE + "/baseline", request_id=str(uuid4()),
                             expected_version=version, weight_g=weight_g)
        assert "resumed" in response.raise_for_status().json()

    def start(self, event_id, version, weight_g):
        key = self.ids.setdefault(event_id, str(uuid4()))
        response = self.post(
            SENSOR + "/events/start", event_id=key, device_id=WATER,
            event_type="drink_candidate", expected_version=version,
            expected_session_id=self.sessions[version], weight_before_g=weight_g,
        )
        if response.status_code == 409 and response.json()["detail"] == "NO_BASELINE":
            return False
        response.raise_for_status()
        assert response.status_code == 201 and response.json()["event_id"] == key
        return True

    def ret(self, event_id, version, weight_g):
        # Completion uses the original event ID, never the latest binding.
        response = self.post(f"{SENSOR}/events/{self.ids[event_id]}/complete",
                             weight_after_g=weight_g)
        assert response.raise_for_status().json()["outcome"] in {
            "pending", "no_record", "suspended"
        }

    @property
    def records(self):
        rows = self.db.execute("""
            SELECT e.owner, r.ml, r.status FROM h4_lab.record r
            JOIN h4_lab.water_event e ON r.source_event_id=e.id ORDER BY e.returned_at
        """)
        records = []
        for owner, ml, status in rows:
            assert status == "pending"
            records.append(SimpleNamespace(owner=ALIASES[owner], amount_ml=float(ml)))
        return records

    @property
    def notices(self):
        names = {key: name for name, key in self.ids.items()}
        rows = self.db.execute("""
            SELECT recipient, new_owner, event_id FROM h4_lab.outbox
            WHERE kind='switch' ORDER BY at_time
        """)
        result = []
        for old, new, event in rows:
            detail = f"suspended {names[str(event)]}" if event else "nothing suspended"
            result.append(f"{ALIASES[old]}: switched to {ALIASES[new]}, {detail}")
        return result

    @property
    def events(self):
        return {
            name: SimpleNamespace(**self.client.get(
                f"{SENSOR}/events/{key}").raise_for_status().json())
            for name, key in self.ids.items()
        }

    # Inject only the clock and fault conditions required by the upstream rig.
    def end_of_day(self):
        self.db.execute("""
            UPDATE h4_lab.water_event SET suspended_at=suspended_at-interval '1 day'
            WHERE state='suspended'
        """)
        self.binding()

    def unbind(self, value):
        assert value is None
        self.db.execute("UPDATE h4_lab.station SET owner=NULL, session_id=NULL, baseline=NULL")

    def lose_baseline(self, value):
        assert value is False
        self.db.execute("UPDATE h4_lab.station SET baseline=NULL")

    owner = property(fset=unbind)
    baseline_ready = property(fset=lose_baseline)


def load_worker(tmp):
    # Read only the pinned Python sources. Never check out or modify the Worker branch.
    for name in ("__init__.py", "fsm.py", "fake_server.py",
                 "client.py", "outbox.py", "runner.py", "discord_dm.py",
                 "tests/__init__.py", "tests/test_fsm.py", "tests/test_runtime.py",
                 "live.py", "pi_reader.py", "tests/test_live.py", "tests/test_pi_reader.py",
                 "tests/lab_check.py"):
        path = Path(tmp) / "water_worker" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(subprocess.check_output(
            ["git", "show", f"{REVISION}:hardware/water_worker/{name}"], cwd=ROOT
        ))
    sys.path.insert(0, tmp)
    try:
        from water_worker.tests import test_fsm
        return test_fsm
    finally:
        sys.path.pop(0)


def run(module, label):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    print(label, flush=True)
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
    return result.wasSuccessful() and result.testsRun == 16 and not result.skipped


def main():
    if not __debug__:
        raise SystemExit("Run without -O so HTTP assertions are enabled")
    print("Worker", REVISION)
    with TemporaryDirectory() as tmp:
        worker = load_worker(tmp)
        fake_ok = run(worker, "FakeServer")
        print("Pinned runtime + upstream lab integration", flush=True)
        tests = Path(tmp) / "water_worker/tests"
        subprocess.run([sys.executable, "-m", "pytest", "-v", "--tb=short", "--disable-warnings",
                        str(tests / "test_runtime.py"), str(tests / "test_live.py"),
                        str(tests / "test_pi_reader.py"), str(tests / "lab_check.py")],
                       cwd=ROOT.parents[1], check=True)
        with private_cluster() as socket:
            connect = partial(psycopg.connect, host=socket, hostaddr="", port=5432,
                              user="h4", dbname="postgres", autocommit=True)
            app = create_app(connect, USERS, "test-worker")
            with connect() as db, TestClient(app, headers={
                "X-SmartIntake-Sensor-Key": "test-worker"
            }) as client:
                db.execute((ROOT / "schema.sql").read_text())
                with patch.object(worker, "FakeServer", partial(Bridge, db, client)):
                    api_ok = run(worker, "FastAPI + PostgreSQL")
    return 0 if fake_ok and api_ok else 1


if __name__ == "__main__":
    sys.exit(main())
