"""Real loopback PostgREST + disposable SQL, injected Discord delivery."""
import pytest
from uuid import uuid4

from .test_postgrest import admin as base_admin, api, cluster, rest, http_api, lift, did, RECEIVER, ROOT


@pytest.fixture(scope="module")
def admin(base_admin):
    base_admin.execute((ROOT/"database/migrations/20261216_h4_notifications.sql").read_text())
    base_admin.execute((ROOT/"database/migrations/20261217_h4_notification_guards.sql").read_text())
    return base_admin


@pytest.mark.parametrize("http_api", ["notifications"], indirect=True)
def test_runner_over_postgrest(http_api, admin, api, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"integrations/discord/receiver"))
    from h4_dispatch import run_once
    eid = lift(api)
    admin.execute("UPDATE h4.water_events SET observed_at=now()-interval '11 minutes'")
    messages = []

    def post(url, headers, body):
        return http_api.post(url.removeprefix("http://local"), headers=headers, json=body).raise_for_status().json()

    assert http_api.post("/internal/h4/tick").status_code == 401
    for _ in range(2):
        result = run_once("http://local", "receiver-key", lambda *args: messages.append(args),
                          http_post=post, keyed=True)
        assert not result["failed"]
    assert len(messages) == 1 and messages[0][0] == did(1)
    assert messages[0][3] == "remind:"+eid
    body = dict(discord_user_id=did(1), request_id=str(uuid4()))
    path = "/internal/discord/h4/events/"+eid+"/cancel"
    assert http_api.post(path, headers=RECEIVER, json=body).json()["outcome"] == "cancelled"
    assert http_api.post(path, headers=RECEIVER, json={**body, "discord_user_id": did(2)}).status_code == 403


@pytest.mark.parametrize("http_api", ["notifications"], indirect=True)
def test_cancel_then_worker_reestablishes_baseline(http_api, admin, api, tmp_path):
    from types import SimpleNamespace
    from .test_postgrest import switch
    from .test_scales import WORKER, owner
    from .worker_compat import load_worker

    load_worker(str(tmp_path))
    from water_worker.client import H4Client
    from water_worker.fsm import NEED_BASELINE
    from water_worker.runner import Worker

    messages, returns = [], []

    def transport(method, url, headers, body):
        path = url.removeprefix("http://lab")
        response = http_api.request(method, path, headers=headers, json=body)
        if path.endswith("/complete"):
            returns.append((path, body, response.status_code, response.json()))
        return response.status_code, response.json()

    client = H4Client("http://lab", WORKER["X-SmartIntake-Sensor-Key"], transport=transport)
    worker = Worker(client, tmp_path / "queues", dm=SimpleNamespace(send=messages.append))

    def feed(*weights):
        for weight in weights:
            worker.on_weight(weight)

    switch(api, 1, 0)
    worker.poll_binding()
    feed(450, 450, 450, 0, 0)
    eid = str(worker.fsm.event_id)
    admin.execute("UPDATE h4.water_events SET observed_at=now()-interval '11 minutes'")
    http_api.post("/internal/h4/tick", headers=RECEIVER).raise_for_status()
    http_api.post("/internal/h4/outbox/ack", headers=RECEIVER,
                  json={"notice_key": "remind:" + eid}).raise_for_status()
    action = dict(discord_user_id=did(1), request_id=str(uuid4()))
    result = http_api.post(f"/internal/discord/h4/events/{eid}/cancel", headers=RECEIVER, json=action)
    assert result.json() == {"outcome": "cancelled", "event_id": eid}
    feed(300, 300, 300)
    (path, body, status, detail), = returns
    assert (status, detail) == (409, {"detail": "EVENT_CONFLICT"})
    assert http_api.post(path, headers=WORKER, json=body).json() == detail
    changed = http_api.post(path, headers=WORKER, json={**body, "weight_after_g": 290})
    assert (changed.status_code, changed.json()) == (409, {"detail": "IDEMPOTENCY_CONFLICT"})
    assert worker.fsm.state == NEED_BASELINE and not messages and len(worker.api) == 0
    assert len(list(worker.api.dead.glob("*.json"))) == 1
    assert admin.execute("SELECT baseline_g FROM h4.binding").fetchone() == (None,)
    feed(300, 300, 300)
    assert admin.execute("SELECT baseline_g FROM h4.binding").fetchone() == (300,)
    feed(0, 0, 200, 200, 200)
    assert admin.execute("""SELECT user_id::text, amount_ml, status FROM water_records
                            WHERE source_event_id IS NOT NULL""").fetchall() == [(owner(1)["id"], 100, "pending")]
    msg, = messages
    assert (msg["recipient_discord_id"], msg["amount_ml"]) == (did(1), 100)
