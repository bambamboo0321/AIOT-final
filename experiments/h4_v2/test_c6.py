"""C6: exercise installed RPCs with a transaction-local clock in a private cluster."""
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from . import test_postgrest as pg
from .test_postgrest import admin, api, cluster, lift, owner, switch, write


@pytest.fixture
def clock(admin, api, monkeypatch):
    # No system clock changes or test hooks in the deployment SQL.
    with admin.transaction(force_rollback=True):
        for func in ("h4.snapshot", "public.h4_sensor_read", "public.h4_switch",
                     "public.h4_sensor_write", "public.h4_tick"):
            ddl = admin.execute("SELECT pg_get_functiondef(%s::regproc)", (func,)).fetchone()[0]
            for fn in ("statement_timestamp()", "clock_timestamp()"):
                ddl = ddl.replace(fn, "current_setting('c6.now')::timestamptz")
            admin.execute(ddl)
        admin.execute("SET LOCAL TIME ZONE 'UTC'")
        admin.execute("SET LOCAL ROLE service_role")

        def at(stamp):
            value = stamp + "+08:00"
            admin.execute("SELECT set_config('c6.now', %s, true)", (value,))
            monkeypatch.setattr(pg, "now", lambda: value)
            return admin

        yield at


@pytest.mark.parametrize("pause,check,expired", [
    ("2026-12-17 23:59", "2026-12-18 00:00", False),
    ("2026-12-17 23:59", "2026-12-18 03:59:59.999999", False),
    ("2026-12-18 03:59", "2026-12-18 04:00", True),
    ("2026-12-17 23:59", "2026-12-18 04:00", True),
    ("2026-12-18 04:00", "2026-12-19 03:59:59", False),
    ("2026-12-18 04:00", "2026-12-19 04:00", True),
])
@pytest.mark.parametrize("tick", [False, True])
def test_water_day(clock, pause, check, expired, tick):
    eid = lift(clock("2026-12-17 23:58"))
    switch(clock(pause), 2, 1)
    db = clock(check)
    status = db.execute("SELECT h4_status(%s,NULL,'water_scale_01')", (owner(1)["id"],)).fetchone()[0]
    assert status["my_water_state"] == ("idle" if expired else "suspended")
    payload = Jsonb(dict(device_id="water_scale_01", event_id=eid))
    event = db.execute("SELECT h4_sensor_read('event',%s)", (payload,)).fetchone()[0]
    assert event["state"] == event["status"] == ("incomplete" if expired else "suspended")
    state = "SELECT state FROM h4.water_events"
    assert db.execute(state).fetchone() == ("suspended",)  # reads never write
    if tick:
        db.execute("SELECT h4_tick()")
        assert db.execute(state).fetchone() == (event["state"],)
    switch(db, 1, 2)
    result = write(db, "baseline", request_id=str(uuid4()), expected_version=3, weight_g=300)
    db.execute("RESET ROLE")  # audit fixture rows only after service_role has completed the RPCs
    records = db.execute("SELECT user_id::text, amount_ml FROM water_records WHERE source_event_id=%s",
                         (eid,)).fetchall()
    if expired:
        assert db.execute(state).fetchone() == ("incomplete",)
        assert result == {"resumed": None} and not records
    else:
        assert result["resumed"]["event_id"] == eid
        assert records == [(owner(1)["id"], 150)]


def test_collecting_survives_0400(clock):
    lift(clock("2026-12-18 03:59"))
    db = clock("2026-12-18 04:00")
    db.execute("SELECT h4_tick()")
    assert db.execute("SELECT state FROM h4.water_events").fetchone() == ("collecting",)


def test_reapply_preserves_grants_and_active_binding(admin, api):
    switch(api, 1, 0)
    acl = """SELECT oid, proacl, proowner, prosecdef FROM pg_proc
             WHERE oid IN ('h4.snapshot'::regproc, 'h4.expire_paused'::regproc,
                           'public.h4_sensor_read'::regproc) ORDER BY oid"""
    before = admin.execute(acl).fetchall()
    admin.execute(pg.MIGRATION.with_name("20261218_h4_binding_owner_day.sql").read_text())
    assert admin.execute(acl).fetchall() == before
    assert api.execute("SELECT owner_id::text, version FROM h4.binding").fetchone() == (owner(1)["id"], 1)
