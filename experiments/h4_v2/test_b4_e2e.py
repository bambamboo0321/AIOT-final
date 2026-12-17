"""B4 rehearsal: signed interactions, Receiver, H4 API, PostgREST, SQL and Worker.
No Discord network, persistent DB, hardware or production identities.
"""
from functools import partial
import importlib.util
import json
from time import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from nacl.signing import SigningKey
import pytest

from .test_notify_rpc import admin as notices_admin, base_admin
from .test_postgrest import ROOT, api, cluster, http_api, rest
from .test_scales import DEVICE, WORKER, RECEIVER, did, owner
from .worker_compat import load_worker

pytestmark = pytest.mark.parametrize("http_api", ["notifications"], indirect=True)
RECEIVER_DIR = ROOT / "integrations/discord/receiver"


@pytest.fixture(scope="module")
def admin(notices_admin):
    sql = ROOT / "database/migrations/20261216_h4_food_binding_read.sql"
    notices_admin.execute(sql.read_text())
    return notices_admin


@pytest.fixture
def lab(http_api, admin, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(RECEIVER_DIR))
    import h4_switch_ui as ui
    from h4_dispatch import run_once

    signing = SigningKey.generate()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", signing.verify_key.encode().hex())
    spec = importlib.util.spec_from_file_location("b4_receiver", RECEIVER_DIR / "app.py")
    receiver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(receiver)

    def api_post(path, payload):
        assert path.startswith("/internal/discord/h4/")
        res = http_api.post(path, json=payload, headers=RECEIVER)
        if res.is_error:
            raise ui.ApiError(res.status_code, res.json()["detail"])
        return res.json()

    # Slash handlers bind their transport at definition time. Buttons import it on demand.
    for name in ("handle_switch_user", "handle_scale_status"):
        monkeypatch.setattr(ui, name, partial(getattr(ui, name), api_post=api_post))
    monkeypatch.setattr(ui, "default_api_post", api_post)

    def interaction(user, name, *, token=None, invalid=False):
        button = name.startswith("si:h4:")
        body = {"id": token or str(uuid4().int)[:19], "type": 3 if button else 2,
                "data": {"custom_id" if button else "name": name}}
        actor = {"id": did(user)}
        body.update({"user": actor} if button else {"member": {"user": actor}})
        raw = json.dumps(body).encode()
        stamp = str(int(time()))
        sig = signing.sign(stamp.encode()+raw).signature.hex()
        res = discord.post("/discord/interactions", content=raw + (b" " if invalid else b""),
                           headers={"X-Signature-Timestamp": stamp, "X-Signature-Ed25519": sig})
        if invalid:
            assert res.status_code == 401
            return
        reply = res.raise_for_status().json()
        if reply["type"] == 4:
            assert reply["data"]["flags"] == 64
        else:
            assert button and reply["type"] == 7 and reply["data"]["components"] == []
        return reply["data"]["content"]

    def transport(method, url, headers, body):
        assert url.startswith("http://lab/internal/sensor/")
        res = http_api.request(method, url.removeprefix("http://lab"), json=body, headers=headers)
        return res.status_code, res.json()

    load_worker(str(tmp_path))
    from water_worker.client import H4Client
    from water_worker.runner import Worker
    messages, confirmations = [], []
    client = H4Client("http://lab", WORKER["X-SmartIntake-Sensor-Key"], transport=transport)
    worker = Worker(client, tmp_path/"queues", dm=SimpleNamespace(send=confirmations.append))

    def dispatch():
        def post(url, headers, body):
            assert url.startswith("http://lab/internal/h4/")
            return http_api.post(url.removeprefix("http://lab"), headers=headers, json=body).raise_for_status().json()

        result = run_once("http://lab", RECEIVER["X-SmartIntake-Internal-Key"],
                          lambda *args: messages.append(args), http_post=post, keyed=True)
        assert not result["failed"]

    def change(user, version):
        assert f"版本 v{version}）" in interaction(user, "switch-user")
        worker.poll_binding()
        water, food = [http_api.get(DEVICE.replace("water_scale", d+"_scale")+"binding",
                                    headers=WORKER).raise_for_status().json() for d in ("water", "food")]
        assert water == food == dict(state="active", session_version=version,
                                    session_id=worker.sessions[version])
        assert owner(user)["name"] in interaction(user, "scale-status")
        assert admin.execute("SELECT owner_id::text, version FROM h4.binding").fetchone() == (owner(user)["id"], version)

    def feed(*weights):
        for grams in weights:
            worker.on_weight(grams)
        assert len(worker.api) == len(worker.dms) == 0

    def lift():
        change(1, 1)
        feed(450, 450, 450, 0, 0)
        event = str(worker.fsm.event_id)
        assert admin.execute("SELECT state FROM h4.water_events WHERE id=%s", (event,)).fetchone() == ("collecting",)
        return event

    def remind(event):
        # Advance only the disposable fixture's event age, never the system clock.
        admin.execute("UPDATE h4.water_events SET observed_at=now()-interval '9 minutes' WHERE id=%s", (event,))
        dispatch()
        assert not messages
        admin.execute("UPDATE h4.water_events SET observed_at=now()-interval '10 minutes' WHERE id=%s", (event,))
        dispatch()
        dispatch()
        (uid, text, components, key), = messages
        assert uid == did(1) and key == "remind:"+event and "10 分鐘" in text
        buttons = [b["custom_id"] for b in components[0]["components"]]
        assert buttons == [f"si:h4:{action}:{event}" for action in ("continue", "cancel")]
        return buttons

    def records():
        return admin.execute("""SELECT user_id::text, source_event_id::text, amount_ml, status
                                FROM water_records WHERE source='sensor'""").fetchall()

    with TestClient(receiver.app) as discord:
        yield SimpleNamespace(change=change, send=interaction, feed=feed, lift=lift, remind=remind,
                              records=records, dispatch=dispatch, messages=messages, dms=confirmations)


def test_b4_01_three_users_two_bindings(lab):
    for version, user in enumerate((1, 2, 3, 1), 1):
        lab.change(user, version)
        assert "維持原基準" in lab.send(user, "switch-user")
        lab.dispatch()
    lab.dispatch()
    assert [m[0] for m in lab.messages] == [did(1), did(2), did(3)]
    for notice, new in zip(lab.messages, (2, 3, 1)):
        assert owner(new)["name"] in notice[1] and notice[2] is None
    assert not lab.records()


def test_b4_02_resume_original_owner(lab):
    event = lab.lift()
    lab.change(2, 2)
    lab.dispatch()
    notice, = lab.messages
    assert notice[0] == did(1) and event in notice[1] and "已暫停" in notice[1]
    assert "暫停中" in lab.send(1, "scale-status")
    lab.feed(620, 620, 620)
    lab.change(1, 3)
    lab.feed(0, 0)
    assert not lab.records() and not lab.dms
    lab.feed(300, 300, 300)
    assert lab.records() == [(owner(1)["id"], event, 150, "pending")]
    dm, = lab.dms
    assert (dm["recipient_discord_id"], dm["amount_ml"]) == (did(1), 150)


@pytest.mark.parametrize("cancel", [False, True], ids=["continue", "cancel"])
def test_b4_03_reminder(lab, cancel):
    event = lab.lift()
    button = lab.remind(event)[int(cancel)]
    reply = lab.send(1, button, token="123456789012345678")
    assert ("已取消" if cancel else "還在使用") in reply
    assert lab.send(1, button, token="123456789012345678") == reply
    lab.dispatch()
    assert len(lab.messages) == 1
    lab.feed(300, 300, 300)
    if cancel:
        assert not lab.records() and not lab.dms
        lab.feed(300, 300, 300, 0, 0, 200, 200, 200)
    (uid, source, amount, status), = lab.records()
    assert (uid, amount, status) == (owner(1)["id"], 100 if cancel else 150, "pending")
    assert (source != event) == cancel
    assert [dm["recipient_discord_id"] for dm in lab.dms] == [did(1)]


def test_b4_04_actor_isolation(lab, admin):
    event = lab.lift()
    _, cancel = lab.remind(event)
    lab.send(2, "switch-user", invalid=True)
    assert "尚未加入" in lab.send(4, "switch-user")  # registered, outside the three members
    for actor in (2, 3):
        assert "不是你的量測" in lab.send(actor, cancel)
    assert admin.execute("SELECT owner_id::text,version FROM h4.binding").fetchone() == (owner(1)["id"], 1)
    lab.change(2, 2)
    assert "已失效" in lab.send(1, cancel)
    assert "暫停中" in lab.send(1, "scale-status")
    for actor in (2, 3):
        text = lab.send(actor, "scale-status")
        assert "暫停中" not in text and event not in text and did(1) not in text
    assert admin.execute("SELECT state FROM h4.water_events WHERE id=%s", (event,)).fetchone() == ("suspended",)
    assert not lab.records() and not lab.dms
