"""Replay upstream FSM tests unmodified against the disposable PostgREST stack."""
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from .test_postgrest import admin, api, cluster, http_api, rest
from .test_scales import BOT, RECEIVER, WORKER, command, did, owner
from .worker_compat import Bridge, REVISION, load_worker, run


class RpcBridge(Bridge):
    def __init__(self, db, client):
        self.db, self.client = db, client
        self.ids, self.sessions = {}, {}
        self.users = {owner(n)["id"]: f"U{n}" for n in range(1, 4)}
        db.execute("""
            DELETE FROM water_records WHERE source_event_id IS NOT NULL;
            DELETE FROM h4.outbox; DELETE FROM h4.receipts; DELETE FROM h4.water_events;
            UPDATE h4.binding SET owner_id=NULL, session_id=NULL, started_at=NULL,
                version=0, baseline_g=NULL
        """)

    def switch_to(self, user):
        n = int(user[1:])
        body = dict(discord_user_id=did(n), **command(self.binding() or 0))
        res = self.client.post(BOT+"switch", headers=RECEIVER, json=body)
        assert res.raise_for_status().json()["owner"] == owner(n)

    @property
    def records(self):
        rows = self.db.execute("""
            SELECT r.user_id::text,r.amount_ml,r.status,e.owner_id::text FROM water_records r
            JOIN h4.water_events e ON r.source_event_id=e.id ORDER BY e.returned_at
        """)
        result = []
        for uid, ml, status, event_owner in rows:
            assert uid == event_owner and status == "pending"
            result.append(SimpleNamespace(owner=self.users[uid], amount_ml=float(ml)))
        return result

    @property
    def notices(self):
        names = {key: name for name, key in self.ids.items()}
        result = []
        for old, new, event in self.db.execute("""
            SELECT recipient::text,new_owner::text,event_id::text FROM h4.outbox
            WHERE kind='switch' ORDER BY at_time
        """):
            detail = f"suspended {names[event]}" if event else "nothing suspended"
            result.append(f"{self.users[old]}: switched to {self.users[new]}, {detail}")
        return result

    def end_of_day(self):
        self.db.execute("""UPDATE h4.water_events SET suspended_at=suspended_at-interval '1 day'
                           WHERE state='suspended'""")

    @property
    def owner(self):
        raise AttributeError("fault injection only")

    @owner.setter
    def owner(self, value):
        assert value is None
        self.db.execute("UPDATE h4.binding SET owner_id=NULL,session_id=NULL,started_at=NULL,baseline_g=NULL")

    @property
    def baseline_ready(self):
        raise AttributeError("fault injection only")

    @baseline_ready.setter
    def baseline_ready(self, value):
        assert value is False
        self.db.execute("UPDATE h4.binding SET baseline_g=NULL")


def test_upstream_rpc(http_api, admin, tmp_path):
    http_api.headers.update(WORKER)
    worker = load_worker(str(tmp_path))
    with patch.object(worker, "FakeServer", partial(RpcBridge, admin, http_api)):
        assert run(worker, "PostgREST + PostgreSQL " + REVISION)


def test_runtime_resume_rpc(http_api, admin, tmp_path):
    """Run the real Worker and disk queues, replacing only HTTP and Discord delivery."""
    load_worker(str(tmp_path))
    from water_worker.client import H4Client, Unavailable
    from water_worker.runner import Worker

    offline = False
    messages = []

    def transport(method, url, headers, body):
        if offline:
            raise Unavailable("simulated disconnect")
        response = http_api.request(method, url.removeprefix("http://lab"), headers=headers, json=body)
        return response.status_code, response.json()

    client = H4Client("http://lab", WORKER["X-SmartIntake-Sensor-Key"], transport=transport)
    dm = SimpleNamespace(send=messages.append)
    worker = Worker(client, tmp_path / "queues", dm=dm)

    def switch(n, version):
        payload = dict(discord_user_id=did(n), **command(version))
        http_api.post(BOT+"switch", headers=RECEIVER, json=payload).raise_for_status()
        worker.poll_binding()

    def feed(*weights):
        for weight in weights:
            worker.on_weight(weight)

    switch(1, 0)
    feed(450, 450, 450, 0, 0)
    switch(2, 1)
    feed(620, 620, 620)
    switch(1, 2)
    offline = True
    feed(0, 0, 300, 300, 300)
    assert len(worker.api) == 1 and not messages
    offline = False
    restarted = Worker(client, tmp_path / "queues", dm=dm)
    restarted.flush()
    restarted.flush()
    records = admin.execute("""SELECT id::text,user_id::text,amount_ml,status FROM water_records
                                WHERE source_event_id IS NOT NULL""").fetchall()
    assert len(records) == 1 and records[0][1:] == (owner(1)["id"], 150, "pending")
    msg, = messages
    assert msg["kind"] == "dm" and msg["queued_at"] > 0
    assert (msg["record_id"], msg["amount_ml"], msg["recipient_discord_id"]) == (records[0][0], 150, did(1))
    assert len(restarted.api) == len(restarted.dms) == 0
