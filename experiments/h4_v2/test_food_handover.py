"""H3 + H4 local integration. Real routers and RPCs, synthetic sensor and users."""
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from backend.api.h4_rpc import create_router
from backend.api.live import create_live_routers
from backend.api.webapp import SESSION_COOKIE, verify_session
from .pg_fixture import contend
from .test_postgrest import (ROOT, WEB_SECRET, admin as base, api, cluster, connect, cookie,
                             lift, rest, switch, write)
from .test_scales import ORIGIN, WEB, WORKER, command, owner

FOOD = "/app/api/food/records"


@pytest.fixture(scope="module")
def admin(base):
    # Match the synthetic Supabase role in backend/api/tests/test_food_api.py, private cluster only.
    base.execute("ALTER ROLE service_role BYPASSRLS")
    for name in ("20261216_h4_food_binding_read", "20261216_food_catalog",
                 "20261217_food_records", "20261217_food_rpc", "20261218_food_tagging"):
        base.execute((ROOT / "database/migrations" / (name + ".sql")).read_text())
    base.execute("INSERT INTO devices(device_name,device_type) VALUES ('food_scale_01','food_scale')")
    return base


@pytest.fixture(autouse=True)
def clean_food(admin):
    admin.execute("DELETE FROM food_records")


@pytest.fixture
def client(rest):
    from backend.api.food import create_food_router, DEFAULTS
    port, token = rest
    with httpx.Client(base_url=f"http://127.0.0.1:{port}/", trust_env=False,
                      headers={"Authorization": "Bearer " + token}) as local:
        def db(method, path, params=None, payload=None):
            return local.request(method, path, params=params, json=payload).raise_for_status().json()

        def user(request):
            session = verify_session(request.cookies.get(SESSION_COOKIE), WEB_SECRET)
            if not session:
                raise HTTPException(401)
            return session

        def sensor(x_smartintake_sensor_key: str = Header("")):
            if x_smartintake_sensor_key != WORKER["X-SmartIntake-Sensor-Key"]:
                raise HTTPException(403)

        app = FastAPI()
        app.include_router(create_router(db, session_secret=WEB_SECRET, receiver_key="receiver-key",
                                         sensor_key="worker-key", webapp_origin=ORIGIN))
        live, _ = create_live_routers(verify_sensor_key=sensor, current_user=user, db_request=db)
        app.include_router(live)
        app.include_router(create_food_router(db_request=db, current_user=user, latest_reading=live.latest,
                                              webapp_origin=ORIGIN, tz=ZoneInfo("Asia/Taipei"), params=DEFAULTS))
        with TestClient(app) as c:
            yield c


def change(c, n, version):
    result = c.post(WEB+"switch", headers=cookie(n), json=command(version)).raise_for_status().json()
    assert result["owner"] == owner(n)
    for device in ("water_scale_01", "food_scale_01"):
        snap = c.get(f"/internal/sensor/devices/{device}/binding", headers=WORKER).json()
        assert snap == dict(state="active", session_version=version+1, session_id=result["session_id"])
    return result["session_id"]


def read(c, version, grams, stable=True):
    c.post("/internal/scales/live", headers=WORKER, json=dict(device_id="food_scale_01",
           kind="food", weight_g=grams, stable=stable, binding_version=version)).raise_for_status()


def capture(c, n, record=None, key=None):
    return c.post(FOOD + (f"/{record}/after" if record else ""), headers=cookie(n),
                  json={"request_id": key or str(uuid4())})


@pytest.mark.parametrize("a,b,c", [(1, 2, 3), (2, 3, 1), (3, 1, 2)])
def test_food_rotation(client, admin, a, b, c):
    first = change(client, a, 0)
    read(client, 1, 612)
    key = str(uuid4())
    before = capture(client, a, key=key)
    assert before.status_code == 201, before.text
    rid = before.json()["id"]
    change(client, b, 1)
    assert capture(client, a, key=key).json()["id"] == rid
    assert capture(client, b, key=key).json()["detail"] == "REQUEST_CONFLICT"
    assert capture(client, b).json()["detail"] == "NOT_STABLE"
    read(client, 2, 350)
    other = capture(client, b, rid)
    assert (other.status_code, other.json()["detail"]) == (404, "NOT_FOUND")
    assert capture(client, a, rid).json()["detail"] == "NOT_SCALE_OWNER"
    change(client, c, 2)
    read(client, 3, 500)
    returned = change(client, a, 3)
    assert capture(client, a, rid).json()["detail"] == "NOT_STABLE"
    read(client, 4, 212)
    retry = str(uuid4())
    after = capture(client, a, rid, retry).raise_for_status().json()
    assert after["eaten_g"] == 400 and after["status"] == "complete"
    assert capture(client, a, rid, retry).json() == after
    assert admin.execute("""SELECT user_id::text,session_id::text,session_version,
        after_session_id::text,after_session_version FROM food_records""").fetchall() == [
        (owner(a)["id"], first, 1, returned, 4)]


@pytest.mark.parametrize("version,stable", [(None, True), (0, True), (1, False)])
def test_invalid_sample(client, admin, version, stable):
    change(client, 1, 0)
    read(client, version, 500, stable)
    res = capture(client, 1)
    assert (res.status_code, res.json()["detail"]) == (409, "NOT_STABLE")
    assert admin.execute("SELECT count(*) FROM food_records").fetchone() == (0,)


def test_food_while_water_suspended(client, api, admin):
    event = lift(api)
    change(client, 2, 1)
    assert admin.execute("SELECT state FROM h4.water_events").fetchone() == ("suspended",)
    read(client, 2, 510)
    rid = capture(client, 2).raise_for_status().json()["id"]
    change(client, 1, 2)
    resumed = write(api, "baseline", request_id=str(uuid4()), expected_version=3, weight_g=300)["resumed"]
    assert (resumed["event_id"], resumed["amount_ml"]) == (event, 150)
    assert admin.execute("SELECT user_id::text FROM water_records WHERE source='sensor'").fetchall() == [(owner(1)["id"],)]
    assert admin.execute("SELECT id::text,user_id::text,status FROM food_records").fetchall() == [
        (rid, owner(2)["id"], "open")]


@pytest.mark.parametrize("switch_first", [True, False])
@pytest.mark.parametrize("after", [True, False])
def test_binding_lock_during_capture(api, admin, cluster, switch_first, after):
    switch(api, 1, 0)
    uid = owner(1)["id"]

    def before(db):
        return db.execute("SELECT food_before(%s,%s,1,612)", (uid, uuid4())).fetchone()[0]

    def handover(db):
        return switch(db, 2, 1)

    if after:
        rid = before(api)["record"]["id"]

        def save(db):
            return db.execute("SELECT food_after(%s,%s,%s,1,212)", (uid, rid, uuid4())).fetchone()[0]
    else:
        save = before
    with connect(cluster) as second:
        ops = (handover, save) if switch_first else (save, handover)
        one, two = contend((api, second, admin), *ops)
    changed, saved = (one, two) if switch_first else (two, one)
    assert changed["owner"] == owner(2)
    if switch_first:
        assert saved == {"error": "NOT_SCALE_OWNER"}
    else:
        assert saved["record"]["user_id"] == uid
    rows = admin.execute("SELECT user_id::text,status FROM food_records").fetchall()
    expected = [] if switch_first and not after else [(uid, "complete" if after and not switch_first else "open")]
    assert rows == expected
