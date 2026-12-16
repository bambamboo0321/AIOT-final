"""PR #17: readings taken before a user switch must not be captured for the new owner.

Local only, no production secrets. A private PostgreSQL gets the real H4
migrations (including PR #19's read-only food_scale_01 binding); a local
uvicorn server mounts the real routes: pi-57's /internal/sensor binding
(backend/api/h4_http.py) and pi's /internal/scales/live (backend/api/live.py).
The food worker (hardware/smartintake_hw/live.py) runs against it over real
HTTP with a simulated scale holding 612 g.

The record API that does the capture is not written yet, so ``capture()``
below follows contracts/food.md section 3 step by step. It reads the same
values live.py stores (a middleware copies each accepted body with its
received time).

    .venv/bin/python -m pytest -sv experiments/h3_food_live
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "api"))
sys.path.insert(0, str(ROOT / "hardware"))

from h4_http import sensor_routes  # noqa: E402
from live import create_live_routers  # noqa: E402
from smartintake_hw.calibration import Calibration  # noqa: E402
from smartintake_hw.live import BindingPoller, LiveMonitor, LivePublisher  # noqa: E402
from smartintake_hw.scale import Scale, StabilityConfig  # noqa: E402
from smartintake_hw.simulated import SimulatedHX711  # noqa: E402

from experiments.h4_v2.local_pg import private_cluster  # noqa: E402

KEY = "local-test-sensor-key"
U1 = ("00000000-0000-4000-8000-000000000001", "100000000000000001")
U2 = ("00000000-0000-4000-8000-000000000002", "100000000000000002")
FOOD_READING_MAX_AGE_S = 2.0   # contracts/food.md section 9 (illustrative)
FOOD_EMPTY_G = 5.0


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def db():
    with private_cluster() as sock, psycopg.connect(
        host=sock, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute((ROOT / "experiments/h4_v2/legacy_fixture.sql").read_text())
        for name in ("20261216_h4_sessions.sql", "20261216_h4_food_binding_read.sql"):
            conn.execute((ROOT / "database/migrations" / name).read_text())
        for uid, _ in (U1, U2):
            conn.execute("INSERT INTO h4.members(user_id) VALUES(%s)", (uid,))
        yield conn


def switch(db, did: str, expected_version: int) -> dict:
    out = db.execute("SELECT public.h4_switch(NULL, %s, %s, %s)", (did, uuid4(), expected_version)).fetchone()[0]
    assert out["outcome"] == "changed", out
    return out


def test_readings_from_before_a_switch_are_not_captured(db):
    lock = threading.Lock()  # one psycopg connection, used from the server and the test

    def execute(op, payload):
        fn = "h4_sensor_read" if op in ("binding", "event") else "h4_sensor_write"
        with lock:
            return db.execute(f"SELECT public.{fn}(%s, %s)", (op, Jsonb(payload))).fetchone()[0]

    def verify(x_smartintake_sensor_key: str = Header(default="")):
        if x_smartintake_sensor_key != KEY:
            raise HTTPException(403, "Forbidden")

    def no_user(request: Request):
        raise HTTPException(401)

    store = {}  # what live.py keeps: last accepted body per device + received time
    app = FastAPI()

    @app.middleware("http")
    async def copy_live(request: Request, call_next):
        body = await request.body() if request.url.path == "/internal/scales/live" else None
        received = datetime.now(timezone.utc)
        response = await call_next(request)
        if body is not None and response.status_code == 200:
            import json
            data = json.loads(body)
            store[data["device_id"]] = {**data, "received_at": received}
        return response

    app.include_router(sensor_routes(execute, key=KEY))
    internal, _ = create_live_routers(verify_sensor_key=verify, current_user=no_user,
                                      db_request=lambda *a, **k: [])
    app.include_router(internal)

    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    api = f"http://127.0.0.1:{port}"

    def capture(user_id: str):
        """contracts/food.md section 3, in order."""
        with lock:
            owner, version, started_at = db.execute(
                "SELECT owner_id::text, version, started_at FROM h4.binding").fetchone()
        if owner != user_id:
            return "NOT_SCALE_OWNER", None
        r = store.get("food_scale_01")
        now = datetime.now(timezone.utc)
        if r is None or (now - r["received_at"]).total_seconds() > FOOD_READING_MAX_AGE_S:
            return "SCALE_OFFLINE", r
        if not r["stable"] or r["weight_g"] is None:
            return "NOT_STABLE", r
        if r["binding_version"] != version or r["received_at"] <= started_at:
            return "NOT_STABLE", r
        if r["weight_g"] < FOOD_EMPTY_G:
            return "SCALE_EMPTY", r
        return "OK", r

    # Worker: simulated scale, 612 g, real binding poll every 5 s, real HTTP.
    sim = SimulatedHX711(seed=1)
    sim.set_load_g(612.0)
    cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
    monitor = LiveMonitor(Scale(sim, cal, StabilityConfig()))
    poller = BindingPoller(api, KEY, "food_scale_01")
    publisher = LivePublisher(api, KEY, "food_scale_01")
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            publisher.publish(monitor.step(), poller.current())

    switch(db, U1[1], 0)                       # U1 owns the scales (version 1)
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    log = []
    try:
        deadline = time.monotonic() + 10
        while capture(U1[0])[0] != "OK":
            assert time.monotonic() < deadline, capture(U1[0])
            time.sleep(0.1)
        code, r = capture(U1[0])
        log.append(f"U1 換成我後擷取：{code}，{r['weight_g']} g，binding_version={r['binding_version']}")
        assert r["binding_version"] == 1

        time.sleep(1.0)                        # move away from the poll instant
        switched = switch(db, U2[1], 1)        # U2 takes over (version 2)
        t_switch = time.monotonic()
        log.append(f"換成 U2（version {switched['version']}）")

        code, r = capture(U1[0])
        log.append(f"換人後 U1 擷取：{code}")
        assert code == "NOT_SCALE_OWNER"
        code, r = capture(U2[0])
        log.append(f"換人後 U2 立即擷取：{code}（最新讀值 binding_version={r['binding_version']}）")
        assert code == "NOT_STABLE" and r["binding_version"] == 1

        blocked = 0
        while True:
            code, r = capture(U2[0])
            if code == "OK":
                break
            assert code == "NOT_STABLE" and r["binding_version"] == 1, (code, r)
            blocked += 1
            assert time.monotonic() - t_switch < 7, "worker did not pick up the new binding"
            time.sleep(0.1)
        waited = time.monotonic() - t_switch
        log.append(f"換人後 {waited:.1f} 秒，Worker 查到新版本，U2 擷取：OK，{r['weight_g']} g，"
                   f"binding_version={r['binding_version']}（期間擋下 {blocked} 次）")
        assert r["binding_version"] == 2 and waited <= 5.0 + 1.5
    finally:
        stop.set()
        t.join(5)
        server.should_exit = True
    log.append(f"Worker：sent={publisher.sent} dropped={publisher.dropped}")
    print("\n" + "\n".join(log))
    assert publisher.dropped == 0
