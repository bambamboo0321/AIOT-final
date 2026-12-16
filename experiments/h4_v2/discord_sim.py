"""Local Discord inboxes only. No Discord SDK, token, server or network sender."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from .local_pg import private_cluster

TAIPEI = ZoneInfo("Asia/Taipei")
LABELS = {"continue": "還在使用", "cancel": "取消這次", "confirm": "確認紀錄", "reject": "拒絕"}


@dataclass(frozen=True)
class Message:
    key: str
    recipient: str
    event: UUID | None
    text: str
    buttons: tuple[str, ...] = ()


class Inbox:
    """Synthetic delivery with per-message deduplication and one-shot faults."""
    def __init__(self):
        self.sent = {}
        self.fail_once = {}

    def send(self, msg):
        fault = self.fail_once.pop(msg.key, None)
        if fault == "offline":
            raise ConnectionError
        self.sent.setdefault(msg.key, msg)
        if fault == "lost_ack":
            raise TimeoutError


def operate(db, at, action, actor="worker", request=None, **fields):
    payload = dict(action=action, device_id="water_scale_01", **fields)
    return db.execute("SELECT h4_lab.operate(%s,%s,%s,%s)",
                      (actor, request or uuid4(), Jsonb(payload), at)).fetchone()[0]["outcome"]


def dispatch(db, inbox, at):
    """One local delivery pass. Receiver notices and Worker DMs stay distinct."""
    failures = []
    with db.transaction():
        db.execute("SELECT singleton FROM h4_lab.station FOR UPDATE")
        rows = db.execute("""
            SELECT o.notice_key,m.discord_id,o.event_id,o.kind,o.at_time,u.display_name,e.state
            FROM h4_lab.outbox o JOIN h4_lab.member_identity m ON m.id=o.recipient
            LEFT JOIN h4_lab.member_identity u ON u.id=o.new_owner
            LEFT JOIN h4_lab.water_event e ON e.id=o.event_id
            WHERE o.delivered_at IS NULL ORDER BY o.at_time,o.notice_key
        """).fetchall()
        for key, recipient, event, kind, when, name, state in rows:
            if kind == "switch":
                note = f"量測 {event} 已暫停，換回本人後放回杯子即可繼續。" if event else "沒有量測被暫停。"
                msg = Message(key, recipient, event,
                              f"{name} 於 {when.astimezone(TAIPEI):%H:%M} 接手雙秤。{note}")
            elif kind == "remind" and state == "collecting":
                msg = Message(key, recipient, event, "杯子已拿起滿 10 分鐘，還在使用嗎？",
                              ("continue", "cancel"))
            else:
                continue  # Never send or acknowledge a stale reminder.
            try:
                inbox.send(msg)
            except (ConnectionError, TimeoutError):
                failures.append(key)
                continue
            db.execute("UPDATE h4_lab.outbox SET delivered_at=%s WHERE notice_key=%s", (at, key))

        # Stand in for the Worker's response handling, deduplicated by record_id.
        for rid, recipient, event, amount in db.execute("""
            SELECT r.id,m.discord_id,e.id,r.ml FROM h4_lab.record r
            JOIN h4_lab.water_event e ON e.id=r.source_event_id
            JOIN h4_lab.member_identity m ON m.id=e.owner WHERE r.status='pending'
        """):
            key = f"record:{rid}"
            if key not in inbox.sent:
                try:
                    inbox.send(Message(key, recipient, event, f"偵測到 {amount} mL 飲水，請確認。",
                                       ("confirm", "reject")))
                except (ConnectionError, TimeoutError):
                    failures.append(key)
    return failures


def click(db, inbox, at, discord_id, key, action, interaction_id):
    """discord_id represents the simulated verified sender, never a button parameter."""
    msg = inbox.sent.get(key)
    if not msg or msg.recipient != discord_id or action not in msg.buttons:
        return "FORBIDDEN"
    rid = uuid5(NAMESPACE_URL, "discord:interaction:" + str(interaction_id))
    with db.transaction():
        db.execute("SELECT singleton FROM h4_lab.station FOR UPDATE")
        row = db.execute("""SELECT e.owner,e.state FROM h4_lab.water_event e
            JOIN h4_lab.member_identity m ON e.owner=m.id WHERE e.id=%s AND m.discord_id=%s""",
                         (msg.event, discord_id)).fetchone()
        if not row:
            return "FORBIDDEN"
        if action in ("continue", "cancel") and row[1] != "collecting":
            if not db.execute("SELECT 1 FROM h4_lab.receipt WHERE id=%s", (rid,)).fetchone():
                return "EXPIRED"
        return operate(db, at, action, row[0], rid, event_id=str(msg.event))


def demo(db):
    inbox = Inbox()
    start = datetime(2026, 12, 16, 14, 2, tzinfo=TAIPEI)
    event = str(uuid4())
    operate(db, start, "switch", "T1", version=0)
    operate(db, start, "baseline", version=1, grams=450, stable=True)
    operate(db, start, "start", version=1, event_id=event)
    later = start + timedelta(minutes=10)
    operate(db, later, "tick")
    dispatch(db, inbox, later)
    reminder = inbox.sent["remind:" + event]
    print("還在使用 →", click(db, inbox, later, reminder.recipient, reminder.key, "continue", 1))
    operate(db, later + timedelta(minutes=1), "switch", "T2", version=1)
    operate(db, later + timedelta(minutes=2), "baseline", version=2, grams=600, stable=True)
    back = start + timedelta(minutes=68)
    operate(db, back, "switch", "T1", version=2)
    operate(db, back, "return", version=3, event_id=event, grams=300, stable=True)
    dispatch(db, inbox, back)
    for msg in inbox.sent.values():
        print(f"私訊 …{msg.recipient[-3:]}  {msg.text}", *(f"[{LABELS[b]}]" for b in msg.buttons))
    pending = next(m for m in inbox.sent.values() if "confirm" in m.buttons)
    print("本人確認 →", click(db, inbox, back, pending.recipient, pending.key, "confirm", 2))


if __name__ == "__main__":
    with private_cluster() as path, psycopg.connect(host=path, hostaddr="", user="h4",
            dbname="postgres", port=5432, autocommit=True) as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        demo(db)
