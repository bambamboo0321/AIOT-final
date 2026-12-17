"""Isolated PostgreSQL tests for H4 outbox dispatch, reminder buttons, and h4_tick."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "discord" / "receiver"))

import h4_ui  # noqa: E402
from .local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
LEGACY = Path(__file__).with_name("legacy_fixture.sql")
U1_DID = "100000000000000001"
U2_DID = "100000000000000002"
OUTSIDER_DID = "999999999999999999"


@pytest.fixture()
def pg_db(request):
    with private_cluster() as socket_dir, psycopg.connect(
        host=socket_dir, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute(LEGACY.read_text())
        conn.execute((MIGRATIONS / "20261216_h4_sessions.sql").read_text())
        conn.execute((MIGRATIONS / "20261216_h4_notifications.sql").read_text())
        if getattr(request, "param", None) != "legacy":
            conn.execute((MIGRATIONS / "20261217_h4_notification_guards.sql").read_text())
        u1 = conn.execute(
            "SELECT id FROM public.app_users WHERE discord_user_id=%s", (U1_DID,)
        ).fetchone()[0]
        u2 = conn.execute(
            "SELECT id FROM public.app_users WHERE discord_user_id=%s", (U2_DID,)
        ).fetchone()[0]
        conn.execute("INSERT INTO h4.members(user_id) VALUES(%s), (%s)", (u1, u2))
        yield conn, u1, u2


def _setup_collecting_event(conn, u1_did=U1_DID, minutes_ago=12):
    now = datetime.now(timezone.utc)
    obs = now - timedelta(minutes=minutes_ago)
    sw = conn.execute(
        "SELECT public.h4_switch(NULL, %s, %s, 0)", (u1_did, uuid4())
    ).fetchone()[0]
    assert sw["outcome"] == "changed"
    # Backdate session started_at so observed_at is valid and >= 10 min ago
    conn.execute("UPDATE h4.binding SET started_at = %s WHERE singleton", (obs - timedelta(minutes=1),))
    base = conn.execute(
        "SELECT public.h4_sensor_write('baseline', %s)",
        (Jsonb({"request_id": str(uuid4()), "device_id": "water_scale_01",
                "expected_version": 1, "weight_g": 450, "observed_at": (obs - timedelta(seconds=10)).isoformat()}),),
    ).fetchone()[0]
    assert base["resumed"] is None
    eid = uuid4()
    st = conn.execute(
        "SELECT public.h4_sensor_write('start', %s)",
        (Jsonb({"event_id": str(eid), "device_id": "water_scale_01", "event_type": "drink_candidate",
                "expected_session_id": sw["session_id"], "expected_version": 1,
                "weight_before_g": 450, "observed_at": obs.isoformat()}),),
    ).fetchone()[0]
    assert st["state"] == "collecting"
    return eid


def test_tick_enqueues_10min_reminder_and_outbox_dispatch_retries(pg_db):
    conn, _u1, _u2 = pg_db
    eid = _setup_collecting_event(conn, minutes_ago=12)

    tick_res = conn.execute("SELECT public.h4_tick()").fetchone()[0]
    assert tick_res["outcome"] == "checked"

    pending = conn.execute("SELECT public.h4_outbox_pending(50)").fetchone()[0]
    assert len(pending) == 1
    assert pending[0]["notice_key"] == f"remind:{eid}"
    assert pending[0]["kind"] == "remind"
    assert pending[0]["recipient_discord_id"] == U1_DID

    # First dispatch fails -> must NOT ack; second dispatch succeeds and acks
    sent = []
    fail_once = {"flag": True}

    def send_dm(recipient, content, components):
        if fail_once["flag"]:
            fail_once["flag"] = False
            raise ConnectionError("Discord 503")
        sent.append((recipient, content, components))

    r1 = h4_ui.dispatch_outbox_once(
        lambda: conn.execute("SELECT public.h4_outbox_pending(50)").fetchone()[0],
        send_dm,
        lambda k: conn.execute("SELECT public.h4_outbox_ack(%s)", (k,)),
    )
    assert r1["delivered"] == []
    assert r1["failed"] == [f"remind:{eid}"]

    r2 = h4_ui.dispatch_outbox_once(
        lambda: conn.execute("SELECT public.h4_outbox_pending(50)").fetchone()[0],
        send_dm,
        lambda k: conn.execute("SELECT public.h4_outbox_ack(%s)", (k,)),
    )
    assert r2["delivered"] == [f"remind:{eid}"]
    assert len(sent) == 1
    assert sent[0][2][0]["components"][0]["custom_id"] == f"si:h4:continue:{eid}"
    assert sent[0][2][0]["components"][1]["custom_id"] == f"si:h4:cancel:{eid}"

    # After ack, pending list is empty
    assert conn.execute("SELECT public.h4_outbox_pending(50)").fetchone()[0] == []


def test_suspended_event_not_reminded_and_switch_notice_dispatched(pg_db):
    conn, _u1, _u2 = pg_db
    eid = _setup_collecting_event(conn, minutes_ago=12)

    # U2 switches before tick -> U1 event becomes suspended, switch notice enqueued
    sw2 = conn.execute("SELECT public.h4_switch(NULL, %s, %s, 1)", (U2_DID, uuid4())).fetchone()[0]
    assert sw2["outcome"] == "changed"
    conn.execute("SELECT public.h4_tick()")

    pending = conn.execute("SELECT public.h4_outbox_pending(50)").fetchone()[0]
    kinds = [n["kind"] for n in pending]
    assert "switch" in kinds
    assert "remind" not in kinds  # Suspended event must NOT trigger 10-min reminder


def test_reminder_buttons_continue_cancel_idempotency_and_authorization(pg_db):
    conn, _u1, _u2 = pg_db
    eid = _setup_collecting_event(conn, minutes_ago=12)

    conn.execute("SELECT h4_tick()")
    conn.execute("SELECT h4_outbox_ack(%s)", (f"remind:{eid}",))

    def call_action(did, rid, event_id, action):
        return conn.execute(
            "SELECT public.h4_event_action(%s, %s, %s, %s)",
            (did, rid, event_id, action),
        ).fetchone()[0]

    # Non-owner U2 blocked
    resp_forbidden = h4_ui.handle_h4_button(
        {"id": "1001", "user": {"id": U2_DID}, "data": {"custom_id": f"si:h4:cancel:{eid}"}},
        call_action,
    )
    assert resp_forbidden["type"] == 4
    assert "不是你的" in resp_forbidden["data"]["content"]

    # Owner U1 clicks "continue" twice with same interaction_id -> idempotent
    inter_cont = {"id": "1002", "user": {"id": U1_DID}, "data": {"custom_id": f"si:h4:continue:{eid}"}}
    r_c1 = h4_ui.handle_h4_button(inter_cont, call_action)
    r_c2 = h4_ui.handle_h4_button(inter_cont, call_action)
    assert r_c1["type"] == 7 and r_c2 == r_c1

    # Owner U1 clicks "cancel" -> event transitions to cancelled
    inter_cancel = {"id": "1003", "user": {"id": U1_DID}, "data": {"custom_id": f"si:h4:cancel:{eid}"}}
    r_x1 = h4_ui.handle_h4_button(inter_cancel, call_action)
    assert r_x1["type"] == 7
    assert "已取消" in r_x1["data"]["content"]
    state = conn.execute("SELECT state FROM h4.water_events WHERE id=%s", (eid,)).fetchone()[0]
    assert state == "cancelled"

    # Clicking again with a NEW interaction_id after cancellation -> EXPIRED
    r_exp = h4_ui.handle_h4_button(
        {"id": "1004", "user": {"id": U1_DID}, "data": {"custom_id": f"si:h4:continue:{eid}"}},
        call_action,
    )
    assert r_exp["type"] == 7
    assert "已失效" in r_exp["data"]["content"]


def test_http_notify_routes_auth_tick_outbox_and_button_actions(pg_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    sys.path.insert(0, str(ROOT / "backend" / "api"))
    from h4_notify import notify_routes

    conn, _u1, _u2 = pg_db
    eid = _setup_collecting_event(conn, minutes_ago=12)
    secret = "test-internal-receiver-key"

    def call_rpc(fn_name: str, payload: dict):
        if fn_name == "h4_tick":
            return conn.execute("SELECT public.h4_tick()").fetchone()[0]
        if fn_name == "h4_outbox_pending":
            return conn.execute("SELECT public.h4_outbox_pending(%s)", (payload["p_limit"],)).fetchone()[0]
        if fn_name == "h4_outbox_ack":
            return conn.execute("SELECT public.h4_outbox_ack(%s)", (payload["p_notice_key"],)).fetchone()[0]
        if fn_name == "h4_event_action":
            return conn.execute(
                "SELECT public.h4_event_action(%s, %s, %s, %s)",
                (payload["p_did"], UUID(payload["p_request_id"]), UUID(payload["p_event_id"]), payload["p_action"]),
            ).fetchone()[0]
        raise AssertionError(f"Unexpected RPC {fn_name}")

    app = FastAPI()
    app.include_router(notify_routes(call_rpc, receiver_key=secret))
    client = TestClient(app)
    hdrs = {"X-SmartIntake-Internal-Key": secret}

    # Missing / wrong key -> 401
    assert client.post("/internal/h4/tick").status_code == 401
    assert client.post("/internal/h4/tick", headers={"X-SmartIntake-Internal-Key": "wrong"}).status_code == 401

    # Tick -> enqueues remind
    r_tick = client.post("/internal/h4/tick", headers=hdrs)
    assert r_tick.status_code == 200 and r_tick.json()["outcome"] == "checked"

    # Outbox pending & ack
    r_pend = client.post("/internal/h4/outbox/pending", json={"limit": 10}, headers=hdrs)
    assert r_pend.status_code == 200
    items = r_pend.json()["items"]
    assert len(items) == 1 and items[0]["notice_key"] == f"remind:{eid}"

    r_ack = client.post("/internal/h4/outbox/ack", json={"notice_key": f"remind:{eid}"}, headers=hdrs)
    assert r_ack.status_code == 200 and r_ack.json()["outcome"] == "acked"
    assert client.post("/internal/h4/outbox/ack", json={"notice_key": "missing"}, headers=hdrs).status_code == 404

    # Non-owner forbidden -> 403
    r_forb = client.post(
        f"/internal/discord/h4/events/{eid}/cancel",
        json={"discord_user_id": U2_DID, "request_id": str(uuid4())},
        headers=hdrs,
    )
    assert r_forb.status_code == 403

    # Owner continue (idempotent) -> 200
    req_id = str(uuid4())
    r_cont1 = client.post(
        f"/internal/discord/h4/events/{eid}/continue",
        json={"discord_user_id": U1_DID, "request_id": req_id},
        headers=hdrs,
    )
    r_cont2 = client.post(
        f"/internal/discord/h4/events/{eid}/continue",
        json={"discord_user_id": U1_DID, "request_id": req_id},
        headers=hdrs,
    )
    assert r_cont1.status_code == 200 and r_cont2.status_code == 200
    assert r_cont1.json() == r_cont2.json() == {"outcome": "continued", "event_id": str(eid)}

    # Owner cancel -> 200, subsequent continue with new request_id -> 409 EXPIRED
    r_can = client.post(
        f"/internal/discord/h4/events/{eid}/cancel",
        json={"discord_user_id": U1_DID, "request_id": str(uuid4())},
        headers=hdrs,
    )
    assert r_can.status_code == 200 and r_can.json()["outcome"] == "cancelled"
    r_exp = client.post(
        f"/internal/discord/h4/events/{eid}/continue",
        json={"discord_user_id": U1_DID, "request_id": str(uuid4())},
        headers=hdrs,
    )
    assert r_exp.status_code == 409 and r_exp.json()["detail"] == "EXPIRED"


def test_h4_dispatch_runner_end_to_end(pg_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    sys.path.insert(0, str(ROOT / "backend" / "api"))
    from h4_notify import notify_routes
    import h4_dispatch

    conn, _u1, _u2 = pg_db
    eid = _setup_collecting_event(conn, minutes_ago=12)
    secret = "test-dispatch-key"

    def call_rpc(fn_name: str, payload: dict):
        if fn_name == "h4_tick":
            return conn.execute("SELECT public.h4_tick()").fetchone()[0]
        if fn_name == "h4_outbox_pending":
            return conn.execute("SELECT public.h4_outbox_pending(%s)", (payload["p_limit"],)).fetchone()[0]
        if fn_name == "h4_outbox_ack":
            return conn.execute("SELECT public.h4_outbox_ack(%s)", (payload["p_notice_key"],)).fetchone()[0]
        raise AssertionError(f"Unexpected RPC {fn_name}")

    app = FastAPI()
    app.include_router(notify_routes(call_rpc, receiver_key=secret))
    client = TestClient(app)

    def http_post(url: str, headers: dict, payload: dict):
        path = url.replace("http://local", "")
        resp = client.post(path, json=payload, headers=headers)
        assert resp.status_code == 200
        return resp.json()

    delivered_dms = []
    res = h4_dispatch.run_once(
        "http://local",
        secret,
        lambda uid, text, comps: delivered_dms.append((uid, text, comps)),
        http_post=http_post,
    )
    assert res["tick"]["outcome"] == "checked"
    assert res["delivered"] == [f"remind:{eid}"]
    assert res["failed"] == []
    assert len(delivered_dms) == 1
    assert delivered_dms[0][0] == U1_DID

    # Second run is a clean no-op (already acked)
    res2 = h4_dispatch.run_once(
        "http://local",
        secret,
        lambda uid, text, comps: delivered_dms.append((uid, text, comps)),
        http_post=http_post,
    )
    assert res2["delivered"] == []
    assert len(delivered_dms) == 1


def test_receiver_app_routes_h4_reminder_buttons_with_ed25519(monkeypatch):
    import importlib.util
    import json
    from fastapi.testclient import TestClient
    from nacl.signing import SigningKey
    import h4_switch_ui

    sk = SigningKey.generate()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", sk.verify_key.encode().hex())
    spec = importlib.util.spec_from_file_location(
        "receiver_app_under_test", ROOT / "integrations" / "discord" / "receiver" / "app.py"
    )
    receiver_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(receiver_app)

    eid = str(uuid4())
    called = []

    def fake_post(path, payload):
        called.append((path, payload))
        if path.endswith("/cancel"):
            return {"outcome": "cancelled", "event_id": eid}
        return {"outcome": "continued", "event_id": eid}

    monkeypatch.setattr(h4_switch_ui, "default_api_post", fake_post)
    client = TestClient(receiver_app.app)

    for action, expected_text in (("continue", "已確認你還在使用杯子"), ("cancel", "已取消這次飲水量測")):
        body = json.dumps({
            "id": f"btn-{action}",
            "type": 3,
            "user": {"id": U1_DID},
            "data": {"custom_id": f"si:h4:{action}:{eid}"},
        }).encode()
        ts = "1700000001"
        sig = sk.sign(ts.encode() + body).signature.hex()
        resp = client.post(
            "/discord/interactions",
            content=body,
            headers={"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts},
        )
        assert resp.status_code == 200
        assert resp.json()["type"] == 7
        assert expected_text in resp.json()["data"]["content"]

    assert [c[0] for c in called] == [
        f"/internal/discord/h4/events/{eid}/continue",
        f"/internal/discord/h4/events/{eid}/cancel",
    ]


def test_action_requires_delivery_and_scopes_replay(pg_db):
    db, _, _ = pg_db
    eid = _setup_collecting_event(db)
    rid = uuid4()
    db.execute("SET ROLE service_role")

    def act(user, event, action):
        return db.execute("SELECT h4_event_action(%s,%s,%s,%s)",
                          (user, rid, event, action)).fetchone()[0]

    db.execute("SELECT h4_tick()")
    assert act(U1_DID, eid, 'cancel') == {"error": "EXPIRED"}
    db.execute("SELECT h4_outbox_ack(%s)", (f"remind:{eid}",))
    first = act(U1_DID, eid, 'cancel')
    assert first["outcome"] == "cancelled" and act(U1_DID, eid, 'cancel') == first
    assert act(U2_DID, eid, 'cancel') == {"error": "FORBIDDEN"}
    assert act(U1_DID, uuid4(), 'cancel') == {"error": "IDEMPOTENCY_CONFLICT"}
    assert act(U1_DID, eid, 'continue') == {"error": "IDEMPOTENCY_CONFLICT"}
    from .test_postgrest import write
    assert write(db, "complete", event_id=str(eid), weight_after_g=300)["error"] == "EVENT_CONFLICT"
    session = db.execute("SELECT session_id FROM h4.binding").fetchone()[0]
    assert db.execute("SELECT baseline_g FROM h4.binding").fetchone() == (None,)
    assert write(db, "start", event_id=str(uuid4()), event_type="drink_candidate", expected_version=1,
                 expected_session_id=str(session), weight_before_g=300)["error"] == "NO_BASELINE"
    assert write(db, "baseline", request_id=str(uuid4()), expected_version=1, weight_g=300) == {"resumed": None}
    new = str(uuid4())
    assert write(db, "start", event_id=new, event_type="drink_candidate", expected_version=1,
                 expected_session_id=str(session), weight_before_g=300)["state"] == "collecting"
    assert write(db, "complete", event_id=new, weight_after_g=200)["amount_ml"] == 100
    db.execute("RESET ROLE")
    assert db.execute("SELECT source_event_id::text FROM water_records WHERE source='sensor'").fetchall() == [(new,)]


def test_switch_invalidates_sent_button(pg_db):
    db, _, _ = pg_db
    eid = _setup_collecting_event(db)
    db.execute("SELECT h4_tick()")
    db.execute("SELECT h4_outbox_ack(%s)", (f"remind:{eid}",))
    db.execute("SELECT h4_switch(NULL,%s,%s,1)", (U2_DID, uuid4()))
    assert db.execute("SELECT h4_event_action(%s,%s,%s,'cancel')",
                      (U1_DID, uuid4(), eid)).fetchone()[0] == {"error": "EXPIRED"}
    assert db.execute("SELECT state FROM h4.water_events").fetchone() == ("suspended",)


def test_discord_nonce_and_missing_ack(monkeypatch):
    import h4_dispatch
    payloads = []

    def fake(url, headers, body):
        if url.endswith("/messages"):
            payloads.append(body)
        return {"id": U1_DID}

    monkeypatch.setattr(h4_dispatch, "_http_json", fake)
    for key in ["remind:a", "remind:a", "switch:b"]:
        h4_dispatch.send_discord_dm("synthetic", U1_DID, "@everyone", None, key)
    a, b, c = payloads
    assert a == b and a["nonce"] != c["nonce"] and a["enforce_nonce"]
    assert a["allowed_mentions"] == {"parse": []}
    item = dict(kind="remind", notice_key="remind:a", event_id="a", recipient_discord_id=U1_DID)
    result = h4_ui.dispatch_outbox_once(lambda: [item], lambda *args: None,
                                       lambda key: (_ for _ in ()).throw(TimeoutError()))
    assert result == {"failed": ["remind:a"], "delivered": []}


@pytest.mark.parametrize("pg_db", ["legacy"], indirect=True)
def test_upgrade_preserves_existing_receipt_and_rechecks_actor(pg_db):
    db, _, _ = pg_db
    eid = _setup_collecting_event(db)
    rid = uuid4()
    db.execute("SELECT h4_tick()")
    db.execute("SELECT h4_outbox_ack(%s)", (f"remind:{eid}",))

    def cancel(did):
        return db.execute("SELECT h4_event_action(%s,%s,%s,'cancel')", (did, rid, eid)).fetchone()[0]

    original = cancel(U1_DID)
    assert original["outcome"] == "cancelled"
    db.execute((MIGRATIONS / "20261217_h4_notification_guards.sql").read_text())
    db.execute("SET ROLE service_role")
    assert cancel(U1_DID) == original
    assert cancel(U2_DID) == {"error": "FORBIDDEN"}
    assert db.execute("SELECT count(*) FROM h4.receipts WHERE request_id=%s", (rid,)).fetchone() == (1,)


def test_complete_before_cancel_keeps_pending(pg_db):
    from .test_postgrest import write
    db, _, _ = pg_db
    eid = _setup_collecting_event(db)
    db.execute("SELECT h4_tick()")
    db.execute("SELECT h4_outbox_ack(%s)", (f"remind:{eid}",))
    assert write(db, "complete", event_id=str(eid), weight_after_g=300)["outcome"] == "pending"
    assert db.execute("SELECT h4_event_action(%s,%s,%s,'cancel')",
                      (U1_DID, uuid4(), eid)).fetchone()[0] == {"error": "EXPIRED"}
    assert db.execute("SELECT status, amount_ml FROM water_records WHERE source_event_id=%s",
                      (eid,)).fetchall() == [("pending", 150)]
    assert db.execute("SELECT baseline_g FROM h4.binding").fetchone() == (300,)
