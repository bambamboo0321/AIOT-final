"""Isolated PostgreSQL + HTTP tests for B6: read-only food_scale_01 binding lookup."""
from datetime import datetime, timezone
from pathlib import Path
import sys
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import psycopg
from psycopg.types.json import Jsonb
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "api"))

from h4_http import sensor_routes  # noqa: E402
from .local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
LEGACY = Path(__file__).with_name("legacy_fixture.sql")
U1_DID = "100000000000000001"


@pytest.fixture()
def pg_db():
    with private_cluster() as socket_dir, psycopg.connect(
        host=socket_dir, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute(LEGACY.read_text())
        conn.execute((MIGRATIONS / "20261216_h4_sessions.sql").read_text())
        conn.execute((MIGRATIONS / "20261216_h4_food_binding_read.sql").read_text())
        conn.execute((MIGRATIONS / "20261218_h4_binding_owner_day.sql").read_text())
        u1 = conn.execute(
            "SELECT id FROM public.app_users WHERE discord_user_id=%s", (U1_DID,)
        ).fetchone()[0]
        conn.execute("INSERT INTO h4.members(user_id) VALUES(%s)", (u1,))
        yield conn


def test_food_scale_binding_read_matches_water_scale_and_writes_stay_denied(pg_db):
    # Unbound state: both scales see identical unbound binding
    w0 = pg_db.execute("SELECT public.h4_sensor_read('binding', %s)", (Jsonb({"device_id": "water_scale_01"}),)).fetchone()[0]
    f0 = pg_db.execute("SELECT public.h4_sensor_read('binding', %s)", (Jsonb({"device_id": "food_scale_01"}),)).fetchone()[0]
    assert w0 == f0 == {"state": "unbound", "owner_id": None, "session_id": None, "session_version": 0}

    # After switch: both scales see identical active binding
    sw = pg_db.execute("SELECT public.h4_switch(NULL, %s, %s, 0)", (U1_DID, uuid4())).fetchone()[0]
    assert sw["outcome"] == "changed"
    w1 = pg_db.execute("SELECT public.h4_sensor_read('binding', %s)", (Jsonb({"device_id": "water_scale_01"}),)).fetchone()[0]
    f1 = pg_db.execute("SELECT public.h4_sensor_read('binding', %s)", (Jsonb({"device_id": "food_scale_01"}),)).fetchone()[0]
    assert w1 == f1 == {"state": "active", "owner_id": sw["owner"]["id"], "session_id": sw["session_id"], "session_version": 1}

    # Unknown device rejected; food_scale_01 rejected for event read and all sensor writes
    assert pg_db.execute(
        "SELECT public.h4_sensor_read('binding', %s)", (Jsonb({"device_id": "unknown_scale"}),)
    ).fetchone()[0] == {"error": "DEVICE_DENIED"}
    assert pg_db.execute(
        "SELECT public.h4_sensor_read('event', %s)", (Jsonb({"device_id": "food_scale_01", "event_id": str(uuid4())}),)
    ).fetchone()[0] == {"error": "DEVICE_DENIED"}
    assert pg_db.execute(
        "SELECT public.h4_sensor_write('baseline', %s)",
        (Jsonb({"device_id": "food_scale_01", "request_id": str(uuid4()), "expected_version": 1,
                "weight_g": 200, "observed_at": datetime.now(timezone.utc).isoformat()}),),
    ).fetchone()[0] == {"error": "DEVICE_DENIED"}


def test_http_sensor_routes_allow_food_binding_and_block_food_writes(pg_db):
    secret = "test-sensor-key"

    def execute(op, payload):
        fn = "h4_sensor_read" if op in ("binding", "event") else "h4_sensor_write"
        return pg_db.execute(f"SELECT public.{fn}(%s, %s)", (op, Jsonb(payload))).fetchone()[0]

    app = FastAPI()
    app.include_router(sensor_routes(execute, key=secret))
    client = TestClient(app)
    hdrs = {"X-SmartIntake-Sensor-Key": secret}

    # Missing key -> 403
    assert client.get("/internal/sensor/devices/food_scale_01/binding").status_code == 403

    # Active switch
    pg_db.execute("SELECT public.h4_switch(NULL, %s, %s, 0)", (U1_DID, uuid4()))

    r_water = client.get("/internal/sensor/devices/water_scale_01/binding", headers=hdrs)
    r_food = client.get("/internal/sensor/devices/food_scale_01/binding", headers=hdrs)
    assert r_water.status_code == 200 and r_food.status_code == 200
    assert r_food.json() == r_water.json()
    assert r_food.json()["state"] == "active" and r_food.json()["session_version"] == 1

    # Unknown device binding -> 403
    assert client.get("/internal/sensor/devices/unknown_scale/binding", headers=hdrs).status_code == 403

    # Food scale writes still 403 DEVICE_DENIED
    now_iso = datetime.now(timezone.utc).isoformat()
    r_base = client.post(
        "/internal/sensor/devices/food_scale_01/baseline",
        json={"request_id": str(uuid4()), "expected_version": 1, "weight_g": 200.0, "observed_at": now_iso},
        headers=hdrs,
    )
    assert r_base.status_code == 403 and r_base.json()["detail"] == "DEVICE_DENIED"

    r_start = client.post(
        "/internal/sensor/events/start",
        json={"event_id": str(uuid4()), "device_id": "food_scale_01", "event_type": "drink_candidate",
              "expected_session_id": r_water.json()["session_id"], "expected_version": 1,
              "weight_before_g": 450.0, "observed_at": now_iso},
        headers=hdrs,
    )
    assert r_start.status_code == 403 and r_start.json()["detail"] == "DEVICE_DENIED"
