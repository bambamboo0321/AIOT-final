"""Isolated PostgreSQL + FastAPI tests for Discord /switch-user and /scale-status."""
from pathlib import Path
import sys
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "api"))
sys.path.insert(0, str(ROOT / "integrations" / "discord" / "receiver"))

from h4_http import scale_routes  # noqa: E402
import h4_switch_ui  # noqa: E402
from .local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
LEGACY = Path(__file__).with_name("legacy_fixture.sql")
U1_DID = "100000000000000001"
U2_DID = "100000000000000002"
OUTSIDER_DID = "999999999999999999"


@pytest.fixture()
def env():
    with private_cluster() as socket_dir, psycopg.connect(
        host=socket_dir, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute(LEGACY.read_text())
        conn.execute((MIGRATIONS / "20261216_h4_sessions.sql").read_text())
        for did in (U1_DID, U2_DID):
            uid = conn.execute(
                "SELECT id FROM public.app_users WHERE discord_user_id=%s", (did,)
            ).fetchone()[0]
            conn.execute("INSERT INTO h4.members(user_id) VALUES(%s)", (uid,))

        secret = "test-receiver-key"

        def run(identity, switch=None, device_id=None):
            uid = identity if isinstance(identity, UUID) else None
            did = None if uid else identity
            if switch is None:
                res = conn.execute(
                    "SELECT public.h4_status(%s, %s, %s)", (uid, did, device_id or "water_scale_01")
                ).fetchone()[0]
            else:
                res = conn.execute(
                    "SELECT public.h4_switch(%s, %s, %s, %s)",
                    (uid, did, switch.request_id, switch.expected_version),
                ).fetchone()[0]
            if "error" in res:
                from fastapi import HTTPException
                code = res["error"]
                raise HTTPException(403 if code in ("NOT_A_MEMBER", "DEVICE_DENIED") else 409, code)
            return res

        app = FastAPI()
        app.include_router(
            scale_routes(run, session_secret="s", receiver_key=secret, webapp_origin="https://example.com")
        )
        client = TestClient(app)

        def api_post(path: str, payload: dict) -> dict:
            resp = client.post(path, json=payload, headers={"X-SmartIntake-Internal-Key": secret})
            if resp.status_code >= 400:
                raise h4_switch_ui.ApiError(resp.status_code, str(resp.json().get("detail", "")))
            return resp.json()

        yield api_post


def test_scale_status_and_switch_user_flow(env):
    api_post = env

    # Initial unbound status
    r0 = h4_switch_ui.handle_scale_status({"id": "1", "user": {"id": U1_DID}}, api_post=api_post)
    assert r0["type"] == 4 and "尚未綁定" in r0["data"]["content"]

    # U1 switches to self -> v1
    r1 = h4_switch_ui.handle_switch_user({"id": "2", "user": {"id": U1_DID}}, api_post=api_post)
    assert "切換為你（版本 v1）" in r1["data"]["content"]

    # U1 calls /switch-user again with new interaction -> unchanged v1
    r2 = h4_switch_ui.handle_switch_user({"id": "3", "user": {"id": U1_DID}}, api_post=api_post)
    assert "目前已綁定為你（版本 v1）" in r2["data"]["content"]

    # U2 switches to self -> v2
    r3 = h4_switch_ui.handle_switch_user({"id": "4", "user": {"id": U2_DID}}, api_post=api_post)
    assert "切換為你（版本 v2）" in r3["data"]["content"]

    # Non-member blocked on both /switch-user and /scale-status
    r_out_sw = h4_switch_ui.handle_switch_user({"id": "5", "user": {"id": OUTSIDER_DID}}, api_post=api_post)
    assert "尚未加入雙秤成員名單" in r_out_sw["data"]["content"]
    r_out_st = h4_switch_ui.handle_scale_status({"id": "6", "user": {"id": OUTSIDER_DID}}, api_post=api_post)
    assert "尚未加入雙秤成員名單" in r_out_st["data"]["content"]


def test_switch_user_handles_version_conflict():
    def conflict_post(path: str, payload: dict) -> dict:
        if path.endswith("/status"):
            return {"version": 2}
        raise h4_switch_ui.ApiError(409, "VERSION_CONFLICT")

    res = h4_switch_ui.handle_switch_user({"id": "99", "user": {"id": U1_DID}}, api_post=conflict_post)
    assert res["type"] == 4 and res["data"]["flags"] == 64
    assert "剛剛有人同步切換了雙秤" in res["data"]["content"]


def test_commands_handle_api_503_gracefully():
    def down_post(path: str, payload: dict) -> dict:
        raise h4_switch_ui.ApiError(503, "TEMPORARILY_UNAVAILABLE")

    r_st = h4_switch_ui.handle_scale_status({"id": "101", "user": {"id": U1_DID}}, api_post=down_post)
    r_sw = h4_switch_ui.handle_switch_user({"id": "102", "user": {"id": U1_DID}}, api_post=down_post)
    assert r_st["type"] == 4 and "暫時無法使用" in r_st["data"]["content"]
    assert r_sw["type"] == 4 and "暫時無法使用" in r_sw["data"]["content"]


def test_receiver_app_routes_switch_and_status_with_ed25519(monkeypatch):
    import importlib
    import json
    from nacl.signing import SigningKey

    sk = SigningKey.generate()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", sk.verify_key.encode().hex())
    import app as receiver_app
    receiver_app = importlib.reload(receiver_app)

    monkeypatch.setattr(
        h4_switch_ui,
        "handle_switch_user",
        lambda inter: {"type": 4, "data": {"content": "mock-switched", "flags": 64}},
    )
    monkeypatch.setattr(
        h4_switch_ui,
        "handle_scale_status",
        lambda inter: {"type": 4, "data": {"content": "mock-status", "flags": 64}},
    )

    client = TestClient(receiver_app.app)
    for cmd, expected in (("switch-user", "mock-switched"), ("scale-status", "mock-status")):
        body = json.dumps({"id": "200", "type": 2, "user": {"id": U1_DID}, "data": {"name": cmd}}).encode()
        ts = "1700000000"
        sig = sk.sign(ts.encode() + body).signature.hex()
        resp = client.post(
            "/discord/interactions",
            content=body,
            headers={"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["content"] == expected
