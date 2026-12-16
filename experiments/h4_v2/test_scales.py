from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Barrier
from time import time
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.api.webapp import SESSION_COOKIE, sign_session
from .api import create_app
from .pg_fixture import cluster, connections

ORIGIN = "https://smartintake.example.test"
WEB = "/app/api/scales/"
BOT = "/internal/discord/h4/scales/"
DEVICE = "/internal/sensor/devices/water_scale_01/"
EVENTS = "/internal/sensor/events/"
WORKER = {"X-SmartIntake-Sensor-Key": "worker-key"}
RECEIVER = {"X-SmartIntake-Internal-Key": "receiver-key"}
NOW = "2026-12-16T10:00:00+08:00"


def did(n):
    return f"10000000000000000{n}"


def owner(n):
    return {"id": f"00000000-0000-4000-8000-{n:012d}", "name": f"測試使用者 {n}"}


def cookie(n, seconds=600):
    uid = f"00000000-0000-4000-8000-{n:012d}"
    token = sign_session({"uid": uid, "did": did(n), "exp": int(time()) + seconds}, "web-key")
    return {"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={token}"}


def command(version):
    return {"request_id": str(uuid4()), "expected_version": version}


@pytest.fixture
def db(connections):
    conn = connections[0]
    conn.execute("""
        UPDATE h4_lab.app_users SET display_name='測試使用者 '||right(discord_user_id,1);
        TRUNCATE h4_lab.water_event, h4_lab.record, h4_lab.outbox,
                 h4_lab.receipt, h4_lab.worker_receipt, h4_lab.station;
        INSERT INTO h4_lab.station(singleton) VALUES(true)
    """)
    return conn


@pytest.fixture
def client(cluster, db):
    connect = partial(psycopg.connect, host=cluster, hostaddr="", port=5432,
                      user="h4", dbname="postgres", connect_timeout=3)
    app = create_app(connect, {}, "worker-key", session_secret="web-key",
                     receiver_key="receiver-key", webapp_origin=ORIGIN)
    with TestClient(app) as c:
        yield c


def web(c, n, body=None):
    if body is None:
        return c.get(WEB+"status", headers=cookie(n))
    return c.post(WEB+"switch", headers=cookie(n), json=body)


def bot(c, n, body=None):
    return c.post(BOT+("status" if body is None else "switch"), headers=RECEIVER,
                  json={"discord_user_id": did(n), **(body or {})})


def baseline(c, version, grams):
    data = dict(**command(version), weight_g=grams, observed_at=NOW)
    return c.post(DEVICE+"baseline", headers=WORKER, json=data).raise_for_status().json()


def lift(c, snapshot):
    event = str(uuid4())
    data = dict(event_id=event, device_id="water_scale_01", event_type="drink_candidate",
                expected_session_id=snapshot["session_id"], expected_version=snapshot["version"],
                weight_before_g=450, observed_at=NOW)
    assert c.post(EVENTS+"start", headers=WORKER, json=data).status_code == 201
    return event


def test_round_trip(client, db):
    c = client
    initial = web(c, 1)
    assert "no-store" in initial.headers["cache-control"]
    assert initial.json() == bot(c, 1).json() == dict(
        state="unbound", owner=None, version=0, session_id=None, ready=False, is_mine=False,
        outcome="status", water_state="idle", my_water_state="idle")
    first = web(c, 1, command(0)).json()
    assert first["owner"] == owner(1) and first["is_mine"] and not first["ready"]
    baseline(c, 1, 450)
    assert bot(c, 1).json()["ready"]
    event = lift(c, first)
    assert bot(c, 2).json()["water_state"] == "lifted"
    assert web(c, 1).json()["my_water_state"] == "lifted"
    second = bot(c, 2, command(1)).json()
    assert second["owner"] == owner(2) and second["water_state"] == "idle"
    assert not second["ready"] and second["my_water_state"] == "idle"
    old = web(c, 1).json()
    assert old["my_water_state"] == "suspended" and not old["is_mine"]
    assert old == bot(c, 1).json()
    assert web(c, 3).json()["my_water_state"] == "idle"
    assert set(old) == set(initial.json())
    baseline(c, 2, 620)
    back = web(c, 1, command(2)).json()
    assert back["water_state"] == "suspended" and not back["ready"]
    resumed = baseline(c, 3, 300)["resumed"]
    assert resumed["event_id"] == event and resumed["amount_ml"] == 150
    assert resumed["recipient_discord_id"] == did(1)
    final = bot(c, 1).json()
    assert final["ready"] and final["water_state"] == final["my_water_state"] == "idle"
    assert db.execute("SELECT count(*) FROM h4_lab.outbox").fetchone() == (2,)


def test_repeat_and_conflict(client, db):
    request = command(0)
    first = bot(client, 1, request).json()
    baseline(client, 1, 450)
    same = web(client, 1, command(1)).json()
    assert same["outcome"] == "unchanged" and same["ready"] and same["version"] == 1
    assert same["session_id"] == first["session_id"]
    assert bot(client, 2, command(1)).json()["version"] == 2
    assert web(client, 1, request).json() == first
    for response in (bot(client, 2, request), web(client, 1, dict(request, expected_version=2))):
        assert response.status_code == 409 and response.json()["detail"] == "IDEMPOTENCY_CONFLICT"
    stale = web(client, 1, command(1))
    assert stale.status_code == 409 and stale.json()["detail"] == "VERSION_CONFLICT"
    assert bot(client, 1).json()["owner"] == owner(2)
    assert db.execute("SELECT count(*) FROM h4_lab.outbox").fetchone() == (1,)


def test_both_channels_race(client, db):
    web(client, 1, command(0))
    barrier = Barrier(2)

    def switch(channel, n):
        barrier.wait(timeout=4)
        return channel(client, n, command(1))

    with ThreadPoolExecutor(2) as pool:
        requests = [pool.submit(switch, web, 2), pool.submit(switch, bot, 3)]
        results = [r.result(timeout=6) for r in requests]
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(r.json() for r in results if r.status_code == 200)
    assert winner["version"] == 2 and winner["owner"] in (owner(2), owner(3))
    assert web(client, 1).json() == bot(client, 1).json()
    expected = "T2" if winner["owner"] == owner(2) else "T3"
    assert db.execute("SELECT new_owner FROM h4_lab.outbox").fetchall() == [(expected,)]


def test_credentials(client):
    for headers in ({}, WORKER, RECEIVER, cookie(1, -60), {"Cookie": "si_session=invalid"}):
        assert client.get(WEB+"status", headers=headers).status_code == 401
    for headers in ({}, WORKER, cookie(1), {"X-SmartIntake-Internal-Key": "worker-key"}):
        assert client.post(BOT+"status", headers=headers, json={"discord_user_id": did(1)}).status_code == 401
    for channel in (web, bot):
        assert channel(client, 9, command(0)).status_code == 403
        assert channel(client, 9).status_code == 403
    headers = {**cookie(1), "Origin": "https://other.invalid"}
    assert client.post(WEB+"switch", headers=headers, json=command(0)).status_code == 403
    assert web(client, 1).json()["version"] == 0


@pytest.mark.parametrize("extra", [
    {"owner": "T2"}, {"actor": "T2"}, {"target_user_id": "T2"},
    {"expected_version": -1}, {"expected_version": True}, {"expected_version": "0"},
    {"request_id": "bad"},
])
def test_invalid_input(client, extra):
    for channel in (web, bot):
        assert channel(client, 1, {**command(0), **extra}).status_code == 422
    assert web(client, 1, dict(command(0), discord_user_id=did(2))).status_code == 422
    assert web(client, 1).json()["owner"] is None


def test_lock_timeout_retry(client, db):
    request = command(0)
    with db.transaction():
        db.execute("SELECT * FROM h4_lab.station FOR UPDATE")
        response = bot(client, 1, request)
        assert response.status_code == 503
    assert web(client, 1, request).json()["outcome"] == "changed"


def test_failed_request_cannot_become_valid_later(client):
    request = command(1)
    assert bot(client, 1, request).status_code == 409
    assert web(client, 2, command(0)).json()["version"] == 1
    assert web(client, 1, request).status_code == 409
    assert web(client, 2).json()["owner"] == owner(2)


def test_multiple_paused_owners(client):
    for n in (1, 2):
        current = web(client, n, command(n-1)).json()
        baseline(client, n, 450)
        lift(client, current)
    assert bot(client, 3, command(2)).json()["my_water_state"] == "idle"
    for n in (1, 2):
        snap = web(client, n).json()
        assert snap["my_water_state"] == "suspended" and snap["water_state"] == "idle"
    assert bot(client, 2, command(3)).json()["water_state"] == "suspended"
    assert baseline(client, 4, 350)["resumed"]["recipient_discord_id"] == did(2)
    assert bot(client, 1).json()["my_water_state"] == "suspended"
    assert web(client, 2).json()["my_water_state"] == "idle"


def test_session_uid_is_authoritative(client):
    def switch(**claims):
        token = sign_session(dict(exp=int(time()) + 600, **claims), "web-key")
        return client.post(WEB+"switch", headers={"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={token}"},
                           json=command(0))

    assert switch(did=did(1)).status_code == 401
    assert switch(uid="invalid", did=did(1)).status_code == 401
    assert switch(uid=str(uuid4()), did=did(1)).status_code == 403
    result = switch(uid="00000000-0000-4000-8000-000000000002", did=did(1))
    assert result.json()["owner"] == owner(2)
    assert bot(client, 2).json()["is_mine"]


def test_https_origin_behind_http_proxy(client):
    headers = {**cookie(1), "Host": "api:8000", "X-Forwarded-Proto": "http"}
    response = client.post(WEB+"switch", headers=headers, json=command(0))
    assert response.status_code == 200 and response.json()["is_mine"]


@pytest.mark.parametrize("origins", [
    [], ["null"], ["http://testserver"], [ORIGIN + ".invalid"], [ORIGIN, ORIGIN],
])
def test_origin_rejected_before_switch(client, origins):
    headers = [("Cookie", cookie(1)["Cookie"]), ("X-Forwarded-Host", "smartintake.example.test")]
    headers.extend(("Origin", value) for value in origins)
    response = client.post(WEB+"switch", headers=headers, json=command(0))
    assert response.status_code == 403 and response.json()["detail"] == "INVALID_ORIGIN"
    assert client.get(WEB+"status", headers={"Cookie": cookie(1)["Cookie"]}).json()["version"] == 0


def test_origin_from_environment(monkeypatch):
    monkeypatch.delenv("WEBAPP_ORIGIN", raising=False)
    for config in (None, "*", "https://example.test/app", "https://example.test:bad"):
        with pytest.raises(ValueError):
            create_app(None, {}, "worker", session_secret="web", receiver_key="bot",
                       webapp_origin=config)
    monkeypatch.setenv("WEBAPP_ORIGIN", ORIGIN)
    create_app(None, {}, "worker", session_secret="web", receiver_key="bot")


def by_device(client, name):
    app = client.get(WEB+"status", params={"device_id": name}, headers=cookie(1))
    discord = client.post(BOT+"status", headers=RECEIVER,
                          json={"device_id": name, "discord_user_id": did(1)})
    return app, discord


@pytest.mark.parametrize("name", ["water_scale_01", "food_scale_01"])
def test_status_reads_committed_snapshot_during_switch(client, db, name):
    assert web(client, 1, command(0)).json()["state"] == "active"
    committed = web(client, 1).json()
    with db.transaction(force_rollback=True):
        db.execute("UPDATE h4_lab.station SET owner='T2', version=version+1")
        for response in by_device(client, name):
            assert response.status_code == 200
            assert response.json() == committed
    assert db.execute("SELECT count(*) FROM h4_lab.receipt").fetchone() == (1,)


def test_status_never_takes_station_row_lock(client, db):
    web(client, 1, command(0))
    with db.transaction():
        db.execute("SELECT * FROM h4_lab.station FOR UPDATE")
        assert bot(client, 1).raise_for_status().json() == web(client, 1).raise_for_status().json()


@pytest.mark.parametrize("name", ["unknown", ""])
def test_status_rejects_unknown_device(client, name):
    for response in by_device(client, name):
        assert response.status_code == 422


def test_read_does_not_process_midnight_or_change_event(client, db):
    bound = web(client, 1, command(0)).json()
    baseline(client, 1, 450)
    lift(client, bound)
    bot(client, 2, command(1))
    db.execute("UPDATE h4_lab.water_event SET suspended_at=now()-interval '1 day'")
    for result in by_device(client, "food_scale_01"):
        assert result.json()["my_water_state"] == "idle"
    assert db.execute("SELECT state FROM h4_lab.water_event").fetchall() == [("suspended",)]
    assert db.execute("SELECT count(*) FROM h4_lab.outbox").fetchone() == (1,)


def test_owner_from_account_and_replay_keeps_original_snapshot(client, db):
    request = command(0)
    first = web(client, 1, request).json()
    assert first["owner"] == owner(1)
    db.execute("UPDATE h4_lab.app_users SET display_name='同名' WHERE id=%s", (owner(1)["id"],))
    assert bot(client, 1, request).json() == first
    live = bot(client, 1).json()
    assert live["owner"] == {"id": owner(1)["id"], "name": "同名"}
    assert live["is_mine"]


def test_equal_names_are_distinct_and_no_discord_id_leaks(client, db):
    db.execute("UPDATE h4_lab.app_users SET display_name='同名'")
    first = bot(client, 1, command(0)).json()
    second = web(client, 2, command(1)).json()
    assert first["owner"]["name"] == second["owner"]["name"] == "同名"
    assert first["owner"]["id"] != second["owner"]["id"]
    for device in ("water_scale_01", "food_scale_01"):
        for response in by_device(client, device):
            assert response.json()["owner"] == {"id": owner(2)["id"], "name": "同名"}
            assert not response.json()["is_mine"]
            assert did(2) not in response.text and "T2" not in response.text
    assert bot(client, 2).json()["is_mine"]


def test_registered_nonmember_cannot_query_owner(client, db):
    web(client, 1, command(0))
    assert db.execute("SELECT id FROM h4_lab.app_users WHERE discord_user_id=%s", (did(9),)).fetchone()
    for channel in (web, bot):
        assert channel(client, 9).json() == {"detail": "NOT_A_MEMBER"}
        assert channel(client, 9, command(1)).status_code == 403
    assert web(client, 1).json()["owner"] == owner(1)
