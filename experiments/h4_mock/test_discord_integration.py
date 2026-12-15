"""Discord-signed HTTP fixtures -> receiver -> internal HTTP adapter -> real temporary PG."""
import importlib
import io
import json
import sys
import time
import urllib.error
from itertools import count

import pytest
from fastapi.testclient import TestClient
from nacl.signing import SigningKey

from .test_postgres import ROOT, cluster, connections, station, psycopg
from backend.api.h4_discord import create_app

APP, GUILD, U1, U2, U3 = [str(100000000000000000+i) for i in range(5)]


IDS = count(200000000000000000)


@pytest.fixture(scope="module")
def db(connections):
    connections[0].execute((ROOT / "discord.sql").read_text())
    return connections[0]


@pytest.fixture
def discord(monkeypatch, cluster, station, db):
    signer = SigningKey.generate()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", signer.verify_key.encode().hex())
    monkeypatch.setenv("H4_APP_ID", APP)
    monkeypatch.setenv("H4_GUILD_ID", GUILD)
    monkeypatch.setenv("H4_INTERNAL_KEY", "synthetic-test-only")
    monkeypatch.syspath_prepend(str(ROOT.parents[1] / "integrations/discord/receiver"))
    for name in ("app", "h4_receiver", "water_ui"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    receiver = importlib.import_module("h4_receiver")
    s, a, b, c = station
    api = create_app(lambda: psycopg.connect(host=cluster, port=5432, user="h4", dbname="postgres"),
                     s, {U1: a, U2: b, U3: c}, "synthetic-test-only")

    with TestClient(api) as internal, TestClient(receiver.app) as client:
        def transport(req, timeout):
            assert req.full_url == "http://h4-api:8000/internal/discord/h4"
            response = internal.post("/internal/discord/h4", content=req.data, headers=dict(req.header_items()))
            if not response.is_success:
                raise urllib.error.HTTPError(req.full_url, response.status_code, "mock", {}, None)
            return io.BytesIO(response.content)

        monkeypatch.setattr("urllib.request.urlopen", transport)

        def send(actor, command, guild=GUILD, bad=False, age=0):
            button = command.startswith(("h4:", "si:"))
            msg = dict(application_id=APP, guild_id=guild, member={"user": {"id": actor}},
                       id=str(next(IDS)), type=3 if button else 2,
                       data=dict(custom_id=command, component_type=2) if button else dict(name=command))
            if command == "PING":
                msg = {"type": 1}
            raw = json.dumps(msg).encode()
            ts = str(int(time.time()) - age)
            sig = signer.sign(ts.encode()+raw).signature.hex()
            return client.post("/discord/interactions", content=raw + (b" " if bad else b""),
                               headers={"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts})
        yield send, internal


def buttons(response):
    data = response.json()["data"]
    assert data["flags"] == 64
    return [x["custom_id"] for x in data["components"][0]["components"]]


def test_switch_and_release(discord):
    send, _ = discord
    assert "U1" in send(U2, "scale-status").text
    assert "權限" in send(U2, "release-scale").text
    yes, no = buttons(send(U2, "switch-user"))
    assert "權限" in send(U3, yes).text
    assert "已取消" in send(U2, no).text
    assert "已取消" in send(U2, yes).text
    yes, _ = buttons(send(U2, "switch-user"))
    stale, _ = buttons(send(U3, "switch-user"))
    result = send(U2, yes).json()
    assert result["type"] == 7 and result["data"]["components"] == []
    assert "U2 · v2" in result["data"]["content"]
    assert "已變更" in send(U3, stale).text
    release, _ = buttons(send(U2, "release-scale"))
    assert "未綁定 · v3" in send(U2, release).text
    assert "未綁定 · v3" in send(U2, yes).text


def test_security_and_existing_routes(discord, monkeypatch):
    send, internal = discord
    assert send(U1, "PING").json() == {"type": 1}
    assert send(U1, "switch-user", bad=True).status_code == 401
    assert send(U1, "scale-status", age=80).status_code == 401
    assert "授權" in send(U1, "switch-user", guild="other").text
    assert "權限" in send("999999999999999999", "scale-status").text
    assert internal.post("/internal/discord/h4", json=dict(discord_user_id=U1,
                         interaction_id=APP, action="scale-status")).status_code == 403

    async def existing(msg, *args):
        return {"type": 4, "data": {"content": "existing water route"}}

    monkeypatch.setattr("water_ui.handle_water_command", existing)
    monkeypatch.setattr("water_ui.handle_water_button", existing)
    for command in ("water", "si:confirm:demo"):
        assert "existing water route" in send(U1, command).text


def test_expired_and_busy(discord, station, db):
    send, _ = discord
    s = station[0]
    yes, _ = buttons(send(U2, "switch-user"))
    db.execute("UPDATE h4_demo.discord_prompt SET expires_at=now() WHERE station_id=%s", (s,))
    assert "已過期" in send(U2, yes).text
    db.execute("INSERT INTO h4_demo.device VALUES (gen_random_uuid(),%s,'water')", (s,))
    db.execute("""INSERT INTO h4_demo.event(id,station_id,device_id,session_id,version,actor,expires_at)
        SELECT gen_random_uuid(),d.station_id,d.id,se.id,se.version,se.actor,now()+interval '1 minute'
        FROM h4_demo.device d JOIN h4_demo.session se USING(station_id) WHERE d.station_id=%s""", (s,))
    yes, _ = buttons(send(U2, "switch-user"))
    assert "量測中" in send(U2, yes).text
    assert "U1 · v1" in send(U2, "scale-status").text
