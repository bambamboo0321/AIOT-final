"""Migration and PostgREST integration. Never connects to an existing database."""
import base64
import hashlib
import hmac
import http.client
import importlib
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from backend.api.webapp import SESSION_COOKIE, sign_session
from .pg_fixture import cluster
from .test_scales import BOT, DEVICE, EVENTS, ORIGIN, RECEIVER, WEB, WORKER, command, did, owner

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "database/migrations/20261216_h4_sessions.sql"


WEB_SECRET = "local-only-test-session-secret-32-chars"


def cookie(n):
    token = sign_session(dict(uid=owner(n)["id"], exp=int(time.time())+600), WEB_SECRET)
    return {"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={token}"}


def connect(cluster, role="service_role"):
    db = psycopg.connect(host=cluster, hostaddr="", port=5432, user="h4" if role is None
                         else "authenticator", dbname="postgres", autocommit=True)
    if role:
        db.execute(psycopg.sql.SQL("SET ROLE {}").format(psycopg.sql.Identifier(role)))
    return db


@pytest.fixture(scope="module")
def admin(cluster):
    with connect(cluster, None) as db:
        db.execute(Path(__file__).with_name("legacy_fixture.sql").read_text())
        db.execute(MIGRATION.read_text())
        db.execute(MIGRATION.with_name("20261216_h4_food_binding_read.sql").read_text())
        db.execute(MIGRATION.with_name("20261218_h4_binding_owner_day.sql").read_text())
        assert db.execute("SELECT count(*) FROM h4.members").fetchone() == (0,)
        db.execute("INSERT INTO h4.members SELECT id FROM app_users ORDER BY id LIMIT 3")
        yield db


@pytest.fixture
def api(admin, cluster):
    admin.execute("""
        DELETE FROM water_records WHERE source_event_id IS NOT NULL;
        DELETE FROM h4.outbox; DELETE FROM h4.receipts; DELETE FROM h4.water_events;
        UPDATE h4.binding SET owner_id=NULL, session_id=NULL, version=0, started_at=NULL, baseline_g=NULL
    """)
    with connect(cluster) as db:
        yield db


def switch(db, n, version, key=None):
    return db.execute("SELECT h4_switch(%s,NULL,%s,%s)", (owner(n)["id"], key or uuid4(), version)).fetchone()[0]


def now():
    return datetime.now(timezone.utc).isoformat()


def write(db, op, **fields):
    payload = dict(device_id="water_scale_01", observed_at=now(), **fields)
    return db.execute("SELECT h4_sensor_write(%s,%s)", (op, Jsonb(payload))).fetchone()[0]


def lift(db, before=450):
    s = switch(db, 1, 0)
    assert write(db, "baseline", request_id=str(uuid4()), expected_version=1, weight_g=before) == {"resumed": None}
    eid = str(uuid4())
    assert write(db, "start", event_id=eid, expected_session_id=s["session_id"], expected_version=1,
                 event_type="drink_candidate", weight_before_g=before)["state"] == "collecting"
    return eid


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_no_public_rpc(admin, cluster, role):
    with connect(cluster, role) as db:
        assert db.execute("""SELECT count(*) FROM pg_proc WHERE pronamespace='public'::regnamespace
            AND proname LIKE 'h4_%' AND has_function_privilege(oid,'execute')""").fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT h4_tick()")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM h4.members")


def test_minimum_grants_and_legacy_row(api, admin):
    assert admin.execute("SELECT source,status,amount_ml,source_event_id FROM water_records").fetchone() == (
        "manual", "confirmed", 100, None)
    for sql in ("DELETE FROM water_records", "TRUNCATE water_records", "UPDATE h4.members SET user_id=NULL",
                "UPDATE h4.water_events SET owner_id=NULL", "UPDATE h4.receipts SET response=NULL",
                "UPDATE devices SET current_user_id=NULL", "UPDATE water_records SET user_id=NULL"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            api.execute(sql)
    assert switch(api, 4, 0) == {"error": "NOT_A_MEMBER"}


def test_concurrent_switch_and_read_only(api, admin, cluster):
    with connect(cluster) as other, ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(switch, db, n, 0) for n, db in enumerate((api, other), 1)]
        results = [job.result() for job in jobs]
        assert sum(r.get("outcome") == "changed" for r in results) == 1
        assert {"error": "VERSION_CONFLICT"} in results
    with admin.transaction(force_rollback=True), api.transaction():
        admin.execute("UPDATE h4.binding SET version=55")
        api.execute("SET TRANSACTION READ ONLY")
        api.execute("SET LOCAL lock_timeout='250ms'")
        s = api.execute("SELECT h4_status(NULL,%s,'food_scale_01')", (did(3),)).fetchone()[0]
        assert s["version"] == 1


@pytest.mark.parametrize("after,expected", [(300, 600), (890, 10), (890.001, "out_of_range"), (910, "refill")])
def test_threshold(api, admin, after, expected):
    eid = lift(api, 900)
    r = write(api, "complete", event_id=eid, weight_after_g=after)
    assert r.get("amount_ml", r.get("reason")) == expected
    assert admin.execute("SELECT count(*) FROM water_records WHERE source_event_id=%s", (eid,)).fetchone()[0] == int(isinstance(expected, int))


def test_rollback_and_retry(api, admin):
    eid = lift(api)
    admin.execute("ALTER TABLE water_records ADD CONSTRAINT inject_failure CHECK(source_event_id IS NULL)")
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            write(api, "complete", event_id=eid, weight_after_g=300)
        assert api.execute("SELECT state FROM h4.water_events").fetchone() == ("collecting",)
        assert api.execute("SELECT baseline_g FROM h4.binding").fetchone() == (None,)
        assert api.execute("SELECT count(*) FROM h4.receipts WHERE operation='complete'").fetchone() == (0,)
    finally:
        admin.execute("ALTER TABLE water_records DROP CONSTRAINT inject_failure")
    assert write(api, "complete", event_id=eid, weight_after_g=300)["amount_ml"] == 150


def test_tick_and_day_boundary(api, admin):
    lift(api)
    admin.execute("UPDATE h4.water_events SET observed_at=now()-interval '11 minutes'")
    api.execute("SELECT h4_tick()")
    api.execute("SELECT h4_tick()")
    count = "SELECT count(*) FROM h4.outbox WHERE kind='remind'"
    assert admin.execute(count).fetchone() == (1,)
    switch(api, 2, 1)
    admin.execute("DELETE FROM h4.outbox WHERE kind='remind'")
    api.execute("SELECT h4_tick()")
    assert admin.execute(count).fetchone() == (0,)
    admin.execute("UPDATE h4.water_events SET suspended_at=now()-interval '1 day'")
    api.execute("SELECT h4_tick()")
    assert api.execute("SELECT state FROM h4.water_events").fetchone() == ("incomplete",)


def jwt(secret):
    def encode(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=")
    data = encode(b'{"alg":"HS256","typ":"JWT"}') + b"." + encode(json.dumps(
        {"role": "service_role", "exp": int(time.time()) + 120}).encode())
    return (data + b"." + encode(hmac.digest(secret.encode(), data, hashlib.sha256))).decode()


@pytest.fixture
def rest(api, cluster):
    binary = os.getenv("POSTGREST_BIN")
    if not binary:
        pytest.skip("set POSTGREST_BIN to run the live local HTTP test")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    secret = secrets.token_hex(32)
    env = dict(PATH="/usr/bin:/bin", LC_ALL="C", PGRST_SERVER_HOST="127.0.0.1",
               PGRST_SERVER_PORT=str(port), PGRST_DB_SCHEMAS="public", PGRST_DB_ANON_ROLE="anon",
               PGRST_DB_URI="postgresql://authenticator@/postgres?host=" + quote(cluster, safe=""),
               PGRST_JWT_SECRET=secret, PGRST_DB_POOL="3", PGRST_DB_CHANNEL_ENABLED="false",
               DYLD_LIBRARY_PATH=os.getenv("DYLD_LIBRARY_PATH", ""))
    with subprocess.Popen([binary], env=env) as proc:
        try:
            for _ in range(100):
                assert proc.poll() is None
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                pytest.fail("local PostgREST failed to start")
            yield port, jwt(secret)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()


@pytest.fixture
def http_api(rest, monkeypatch, request):
    port, token = rest
    key = secrets.token_hex(24)

    class Gateway(BaseHTTPRequestHandler):
        # Only emulate Supabase's prefix and apikey-to-role translation.
        def do_POST(self):
            if self.headers.get("apikey") != key or not self.path.startswith("/rest/v1/rpc/h4_"):
                return self.send_error(403)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                conn.request("POST", self.path.removeprefix("/rest/v1"),
                             self.rfile.read(int(self.headers["Content-Length"])),
                             {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
                res = conn.getresponse()
                self.send_response(res.status)
                self.end_headers()
                self.wfile.write(res.read())
            finally:
                conn.close()

    monkeypatch.syspath_prepend(str(ROOT / "backend/api"))
    with ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as gateway:
        thread = threading.Thread(target=gateway.serve_forever, daemon=True)
        thread.start()
        try:
            env = dict(SUPABASE_URL="http://127.0.0.1:%d" % gateway.server_port,
                       SUPABASE_SECRET_KEY=key, SMARTINTAKE_API_KEY="receiver-key",
                       SMARTINTAKE_SENSOR_KEY="worker-key", WEBAPP_ORIGIN=ORIGIN,
                       WEBAPP_SESSION_SECRET=WEB_SECRET, WEBAPP_BASE_URL=ORIGIN,
                       DISCORD_CLIENT_ID="local-only", DISCORD_CLIENT_SECRET="local-only", NO_PROXY="127.0.0.1")
            if getattr(request, "param", None) == "notifications":
                env["H4_ENABLED"] = "true"
            with patch.dict(os.environ, env, clear=True):
                for name in ("app", "webapp", "h4_http", "h4_rpc", "h4_entry"):
                    monkeypatch.setitem(sys.modules, name, None)
                    del sys.modules[name]
                with TestClient(importlib.import_module("h4_entry").app) as client:
                    yield client
        finally:
            gateway.shutdown()
            thread.join()


def test_postgrest_http(http_api, rest, admin):
    c = http_api
    anon = http.client.HTTPConnection("127.0.0.1", rest[0], timeout=3)
    anon.request("POST", "/rpc/h4_tick", "{}", {"Content-Type": "application/json"})
    assert anon.getresponse().status in (401, 403)
    anon.close()
    assert c.get("/openapi.json").json()["info"]["title"] == "SmartIntake API"
    assert c.get(DEVICE+"binding").status_code == 403
    assert c.get(WEB+"status").status_code == 401
    assert c.get(WEB+"status", headers=cookie(4)).status_code == 403
    assert c.get(WEB+"status", headers=cookie(1)).json()["state"] == "unbound"
    first = command(0)
    assert c.post(WEB+"switch", headers={**cookie(1), "Origin": "null"}, json=first).status_code == 403
    s = c.post(WEB+"switch", headers=cookie(1), json=first).json()
    assert s["owner"] == owner(1)
    assert c.post(WEB+"switch", headers=cookie(1), json=first).json() == s
    assert c.post(WEB+"switch", headers=cookie(2), json=first).status_code == 409
    assert c.post(BOT+"status", headers=RECEIVER, json=dict(discord_user_id=did(1),
                  device_id="food_scale_01")).json()["is_mine"]
    assert c.get(DEVICE+"binding", headers=WORKER).json()["session_id"] == s["session_id"]

    def send(path, data, code=200):
        response = c.post(path, headers=WORKER, json=data)
        assert response.status_code == code, response.text
        assert c.post(path, headers=WORKER, json=data).json() == response.json()
        return response.json()

    assert send(DEVICE+"baseline", dict(**command(1), weight_g=450, observed_at=now())) == {"resumed": None}
    eid = str(uuid4())
    send(EVENTS+"start", dict(event_id=eid, expected_session_id=s["session_id"], expected_version=1,
         device_id="water_scale_01", event_type="drink_candidate", weight_before_g=450, observed_at=now()), 201)
    assert c.post(BOT+"switch", headers=RECEIVER, json=dict(discord_user_id=did(2),
                  **command(1))).json()["owner"] == owner(2)
    assert c.get(EVENTS+eid, headers=WORKER).json()["state"] == "suspended"
    assert send(EVENTS+eid+"/complete", dict(weight_after_g=100, observed_at=now()))["outcome"] == "suspended"
    assert c.post(WEB+"switch", headers=cookie(1), json=command(2)).json()["version"] == 3
    r = send(DEVICE+"baseline", dict(**command(3), weight_g=300, observed_at=now()))["resumed"]
    assert (r["amount_ml"], r["event_id"], r["recipient_discord_id"]) == (150, eid, did(1))
    assert admin.execute("""SELECT user_id::text,status,sensor_event_id::text,id::text FROM water_records
                          WHERE source_event_id=%s""", (eid,)).fetchall() == [(owner(1)["id"], "pending", eid, r["record_id"])]
    assert admin.execute("SELECT count(*) FROM h4.outbox WHERE kind='switch'").fetchone() == (2,)


@pytest.mark.parametrize("replacement", [
    "",
    "CREATE INDEX idx_water_sensor_event_id ON water_records(sensor_event_id)",
    "CREATE UNIQUE INDEX idx_water_sensor_event_id ON water_records(sensor_event_id, user_id)",
    "CREATE UNIQUE INDEX idx_water_sensor_event_id ON water_records(device_id)",
    "CREATE UNIQUE INDEX idx_water_sensor_event_id ON water_records(sensor_event_id) WHERE sensor_event_id IS NULL",
    """CREATE UNIQUE INDEX idx_water_sensor_event_id ON water_records(sensor_event_id)
       WHERE sensor_event_id IS NOT NULL AND status='pending'""",
], ids=["missing", "not-unique", "compound", "wrong-column", "only-null", "only-pending"])
def test_legacy_mismatch_rolls_back(replacement):
    from .local_pg import private_cluster
    with private_cluster() as path, connect(path, None) as db:
        db.execute(Path(__file__).with_name("legacy_fixture.sql").read_text())
        db.execute("DROP INDEX public.idx_water_sensor_event_id")
        if replacement:
            db.execute(replacement)
        with pytest.raises(psycopg.errors.RaiseException, match="sensor_event_id"):
            db.execute(MIGRATION.read_text())
        db.execute("ROLLBACK")
        assert db.execute("SELECT to_regnamespace('h4')").fetchone() == (None,)
        assert db.execute("SELECT amount_ml FROM water_records").fetchall() == [(100,)]


def test_stale_sample_and_no_record_on_resume(api, admin):
    eid = lift(api)
    switch(api, 2, 1)
    assert write(api, "baseline", request_id=str(uuid4()), expected_version=1,
                 weight_g=25) == {"error": "VERSION_CONFLICT"}
    switch(api, 1, 2)
    assert write(api, "baseline", request_id=str(uuid4()), expected_version=3, weight_g=500) == {"resumed": None}
    assert api.execute("SELECT baseline_g FROM h4.binding").fetchone() == (500,)
    assert admin.execute("SELECT count(*) FROM water_records WHERE source_event_id=%s", (eid,)).fetchone() == (0,)


def test_http_failure_is_sanitized():
    from fastapi import FastAPI, HTTPException
    from backend.api.h4_rpc import create_router

    def unavailable(*args, **kwargs):
        raise HTTPException(503, "internal details")

    app = FastAPI()
    app.include_router(create_router(unavailable, session_secret=WEB_SECRET, receiver_key="receiver-key",
                                     sensor_key="worker-key", webapp_origin=ORIGIN))
    with TestClient(app) as c:
        result = c.get(WEB+"status", headers=cookie(1))
        assert result.status_code == 503
        assert result.json() == {"detail": "TEMPORARILY_UNAVAILABLE"}


def test_full_unique_constraint_still_supported():
    from .local_pg import private_cluster
    with private_cluster() as path, connect(path, None) as db:
        db.execute(Path(__file__).with_name("legacy_fixture.sql").read_text())
        db.execute("DROP INDEX public.idx_water_sensor_event_id")
        db.execute("ALTER TABLE water_records ADD UNIQUE (sensor_event_id)")
        db.execute(MIGRATION.read_text())
        db.execute(MIGRATION.with_name("20261216_h4_food_binding_read.sql").read_text())
        db.execute(MIGRATION.with_name("20261218_h4_binding_owner_day.sql").read_text())
        assert db.execute("SELECT source_event_id FROM water_records").fetchall() == [(None,)]


def test_preserved_partial_index(api, admin):
    assert admin.execute("""SELECT pg_get_expr(indpred,indrelid) FROM pg_index
        WHERE indexrelid='public.idx_water_sensor_event_id'::regclass AND indisunique AND indisvalid
    """).fetchone() == ("(sensor_event_id IS NOT NULL)",)
    with admin.transaction(force_rollback=True):
        insert = "INSERT INTO water_records(user_id, amount_ml, sensor_event_id) VALUES (%s, 25, %s)"
        admin.execute(insert, (owner(1)["id"], None))
        eid = uuid4()
        admin.execute(insert, (owner(1)["id"], eid))
        with pytest.raises(psycopg.errors.UniqueViolation) as error:
            with admin.transaction():
                admin.execute(insert, (owner(2)["id"], eid))
        assert error.value.diag.constraint_name == "idx_water_sensor_event_id"


@pytest.mark.parametrize("resume", [False, True], ids=["complete", "resume"])
@pytest.mark.parametrize("before,after,stored", [
    ("400.000", "390.001", None),
    ("400.001", "390.001", ("400.00", "390.00", "10.00")),
    ("450.006", "300.004", ("450.01", "300.00", "150.00")),
    ("900.005", "300.000", ("900.01", "300.00", "600.01")),
], ids=["raw-9.999", "exact-10", "subtract-before-rounding", "round-half-up-over-500"])
def test_numeric_precision(api, admin, resume, before, after, stored):
    eid = lift(api, float(before))
    if resume:
        switch(api, 2, 1)
        switch(api, 1, 2)
        result = write(api, "baseline", request_id=str(uuid4()), expected_version=3,
                       weight_g=float(after))["resumed"]
    else:
        result = write(api, "complete", event_id=eid, weight_after_g=float(after))
    assert api.execute("SELECT before_g,after_g FROM h4.water_events WHERE id=%s", (eid,)).fetchone() == (
        Decimal(before), Decimal(after))
    assert api.execute("SELECT baseline_g FROM h4.binding").fetchone() == (Decimal(after),)
    rows = admin.execute("""SELECT weight_before_g::text,weight_after_g::text,amount_ml::text
        FROM water_records WHERE source_event_id=%s""", (eid,)).fetchall()
    if stored is None:
        assert not rows
        assert result == (None if resume else {"outcome": "no_record", "reason": "out_of_range"})
    else:
        assert rows == [stored]
        assert Decimal(str(result["amount_ml"])) == Decimal(stored[2])
