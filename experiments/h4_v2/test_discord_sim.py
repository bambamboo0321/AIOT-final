from datetime import timedelta
from uuid import uuid4

import pytest

from .discord_sim import Inbox, click, dispatch
from .pg_fixture import cluster, connections
from .test_scales import did
from .test_water import T, db, lifted, rpc

NOW = T + timedelta(minutes=10)


@pytest.fixture
def inbox():
    return Inbox()


def test_switch_and_resume(db, lifted, inbox):
    rid = uuid4()
    for _ in range(2):
        rpc(db, "switch", "T2", 1, seconds=180, rid=rid)
    dispatch(db, inbox, NOW)
    msg = inbox.sent[f"switch:{rid}"]
    assert msg.recipient == did(1) and msg.event == lifted and not msg.buttons
    assert "14:05" in msg.text and "測試使用者 2" in msg.text and str(lifted) in msg.text
    rpc(db, "baseline", v=2, grams=600, stable=True, seconds=600)
    rpc(db, "switch", "T1", 2, seconds=4080)
    rpc(db, "return", v=3, eid=lifted, grams=300, stable=True, seconds=4081)
    for _ in range(2):
        dispatch(db, inbox, T+timedelta(seconds=4082))
    assert len(inbox.sent) == 3
    _, second, pending = inbox.sent.values()
    assert second.recipient == did(2) and second.event is None
    assert pending.recipient == did(1) and "150 mL" in pending.text
    assert pending.buttons == ("confirm", "reject")


@pytest.mark.parametrize("fault", ["offline", "lost_ack"])
def test_retry(db, lifted, inbox, fault):
    key = f"remind:{lifted}"
    rpc(db, "tick", seconds=600)
    inbox.fail_once[key] = fault
    assert dispatch(db, inbox, NOW) == [key]
    assert db.execute("SELECT delivered_at FROM h4_lab.outbox").fetchone() == (None,)
    assert len(inbox.sent) == int(fault == "lost_ack")
    for _ in range(2):
        assert not dispatch(db, inbox, NOW)
    assert list(inbox.sent) == [key]
    assert db.execute("SELECT delivered_at FROM h4_lab.outbox").fetchone() == (NOW,)


def test_reminder_buttons(db, lifted, inbox):
    rpc(db, "tick", seconds=599)
    dispatch(db, inbox, NOW)
    assert not inbox.sent
    rpc(db, "tick", seconds=600)
    dispatch(db, inbox, NOW)
    key = f"remind:{lifted}"
    assert inbox.sent[key].buttons == ("continue", "cancel")
    assert click(db, inbox, NOW, did(2), key, "cancel", 1) == "FORBIDDEN"
    assert click(db, inbox, NOW, did(1), key, "confirm", 2) == "FORBIDDEN"
    assert click(db, inbox, NOW, did(1), key, "continue", 3) == "collecting"
    for _ in range(2):
        assert click(db, inbox, NOW, did(1), key, "cancel", 4) == "cancelled"
    assert click(db, inbox, NOW, did(1), key, "continue", 5) == "EXPIRED"
    assert db.execute("SELECT count(*) FROM h4_lab.record").fetchone() == (0,)


@pytest.mark.parametrize("already_sent", [True, False])
def test_switch_invalidates_reminders(db, lifted, inbox, already_sent):
    rpc(db, "tick", seconds=600)
    if already_sent:
        dispatch(db, inbox, NOW)
    rpc(db, "switch", "T2", 1, seconds=601)
    dispatch(db, inbox, NOW+timedelta(seconds=2))
    key = f"remind:{lifted}"
    assert (key in inbox.sent) == already_sent
    if already_sent:
        assert click(db, inbox, NOW, did(1), key, "cancel", 6) == "EXPIRED"
    assert db.execute("SELECT state FROM h4_lab.water_event").fetchone() == ("suspended",)


@pytest.mark.parametrize("action,result", [("confirm", "confirmed"), ("reject", "rejected")])
def test_pending_buttons(db, lifted, inbox, action, result):
    rpc(db, "return", eid=lifted, grams=300, stable=True)
    dispatch(db, inbox, NOW)
    key, = inbox.sent
    assert click(db, inbox, NOW, did(3), key, action, 7) == "FORBIDDEN"
    for _ in range(2):
        assert click(db, inbox, NOW, did(1), key, action, 8) == result
    other = "reject" if action == "confirm" else "confirm"
    assert click(db, inbox, NOW, did(1), key, other, 8) == "IDEMPOTENCY_CONFLICT"
    assert click(db, inbox, NOW, did(1), key, other, 9) == "EVENT_CONFLICT"
    assert db.execute("SELECT status FROM h4_lab.record").fetchone() == (result,)


def test_refill_has_no_dm(db, lifted, inbox):
    rpc(db, "return", eid=lifted, grams=500, stable=True)
    dispatch(db, inbox, NOW)
    assert not inbox.sent
