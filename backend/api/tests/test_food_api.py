"""/app/api/food/* (stage 1) against a disposable PostgreSQL. No production access, no keys.

    .venv/bin/python -m pytest -v backend/api/tests/test_food_api.py

Database: experiments/h4_v2 private cluster + legacy fixture, then the real migrations
(H4 sessions, B6 binding read, food_catalog, food_records, food_rpc). The API runs as
service_role through a small stand-in for PostgREST (`FakeRest`) that only knows the
calls food.py makes. Live readings are a dict the test fills, like live.py's store.
Covers food.md section 10: F-01 to F-10 (scale part) and F-13.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from psycopg import sql

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from backend.api.food import create_food_router, load_params, totals  # noqa: E402
from backend.api.nutrition_estimate import EstimateRejected  # noqa: E402
from experiments.h4_v2.local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
TZ = ZoneInfo("Asia/Taipei")
ORIGIN = "https://app.example.test"
U = {n: f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3, 4)}


class FakeRest:
    """The PostgREST calls food.py makes, run as service_role."""

    def __init__(self, conn):
        self.conn = conn
        self.calls = []

    def __call__(self, method, table, params=None, payload=None, prefer=None):
        self.calls.append((method, table))
        if method == "POST" and table.startswith("rpc/"):
            name = table[4:]
            types = dict(self.conn.execute(
                "SELECT unnest(proargnames), unnest(proargtypes::regtype[]::text[]) "
                "FROM pg_proc WHERE proname = %s AND pronamespace = 'public'::regnamespace",
                (name,)).fetchall())
            args = sql.SQL(", ").join(
                sql.SQL("{} => %s::text::{}").format(sql.Identifier(k), sql.SQL(types[k]))
                for k in payload)
            values = [None if v is None else json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                      for v in payload.values()]
            query = sql.SQL("SELECT public.{}({})").format(sql.Identifier(name), args)
            return self.conn.execute(query, values).fetchone()[0]
        if method == "GET" and table == "food_records":
            return self.select(params)
        if method == "GET" and table == "food_ai_estimates":
            key = params["cache_key"].split(".", 1)[1]
            return self.rows("SELECT to_jsonb(t) FROM public.food_ai_estimates t WHERE cache_key = %s", [key])
        if method == "GET" and table == "food_container_types":
            assert params["order"] == "name.asc"
            return self.rows("SELECT to_jsonb(t) FROM public.food_container_types t ORDER BY name")
        if method == "GET" and table == "food_catalog":
            # (name_zh.ilike."*X*",common_names.ilike."*X*")
            term = params["or"].split('ilike."*', 1)[1].split('*"', 1)[0]
            assert params["order"] == "name_zh.asc" and params["limit"] == "100"
            return self.rows("SELECT to_jsonb(c) FROM public.food_catalog c WHERE name_zh ILIKE %s "
                             "OR common_names ILIKE %s ORDER BY name_zh LIMIT 100", [f"%{term}%"] * 2)
        raise AssertionError(f"unexpected call {method} {table} {params}")

    def rows(self, query, values=()):
        return [row[0] for row in self.conn.execute(query, values).fetchall()]

    def select(self, params):
        params = dict(params)
        assert params.pop("select") == "*"
        where, values = [], []
        for key in ("id", "user_id", "before_request_id", "after_request_id"):
            if key in params:
                op, value = params.pop(key).split(".", 1)
                assert op == "eq"
                where.append(f"{key} = %s")
                values.append(value)
        if "status" in params:
            assert params.pop("status") == "neq.cancelled"
            where.append("status <> 'cancelled'")
        if "or" in params:
            # (local_date.eq.D,and(status.in.(open,incomplete),local_date.gte.S))
            text = params.pop("or")
            day = text.split("local_date.eq.")[1].split(",")[0]
            since = text.split("local_date.gte.")[1].rstrip("))")
            assert "status.in.(open,incomplete)" in text
            where.append("(local_date = %s OR (status IN ('open','incomplete') AND local_date >= %s))")
            values += [day, since]
        order = " ORDER BY before_at" if params.pop("order", None) == "before_at.asc" else ""
        limit = f" LIMIT {int(params.pop('limit'))}" if "limit" in params else ""
        assert not params, params
        q = f"SELECT to_jsonb(r) FROM public.food_records r WHERE {' AND '.join(where)}{order}{limit}"
        return [row[0] for row in self.conn.execute(q, values).fetchall()]


@pytest.fixture(scope="module")
def pg():
    with private_cluster() as sock:
        with psycopg.connect(host=sock, hostaddr="", user="h4", dbname="postgres",
                             port=5432, autocommit=True) as admin:
            admin.execute((ROOT / "experiments/h4_v2/legacy_fixture.sql").read_text())
            admin.execute("ALTER ROLE service_role BYPASSRLS")   # as on Supabase
            admin.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT TRUNCATE, REFERENCES, "
                          "TRIGGER ON TABLES TO anon, authenticated, service_role")
            for name in ("20261216_h4_sessions", "20261216_h4_food_binding_read",
                         "20261216_food_catalog", "20261217_food_records", "20261217_food_rpc",
                         "20261218_food_tagging"):
                admin.execute((MIGRATIONS / f"{name}.sql").read_text())
            admin.execute("INSERT INTO h4.members VALUES (%s), (%s), (%s)", (U[1], U[2], U[3]))
            admin.execute("INSERT INTO public.devices(device_name, device_type) "
                          "VALUES ('food_scale_01', 'food_scale')")
            with psycopg.connect(host=sock, hostaddr="", user="authenticator", dbname="postgres",
                                 port=5432, autocommit=True) as api:
                api.execute("SET ROLE service_role")
                yield admin, api


class Env:
    def __init__(self, admin, api, groq=True):
        self.admin, self.api = admin, api
        self.rest = FakeRest(api)
        self.live = {}
        self.groq_calls = []
        self.groq_answer = {"recognized": True, "confidence": "medium",
                            "per_100g": {"energy_kcal": 150, "protein_g": 10, "fat_g": 5,
                                         "carbohydrate_g": 20}}
        self.groq_error = None
        app = FastAPI()

        def current_user(request: Request):
            uid = request.headers.get("x-test-uid")
            if not uid:
                raise HTTPException(401, "Not logged in")
            return {"uid": uid}

        app.include_router(create_food_router(
            db_request=self.rest, current_user=current_user, latest_reading=self.live.get,
            webapp_origin=ORIGIN, tz=TZ, params=load_params({}),
            estimate_transport=self.groq if groq else None))
        self.client = TestClient(app)

    def groq(self, payload, api_key):
        self.groq_calls.append(payload)
        if self.groq_error:
            raise EstimateRejected(self.groq_error)
        return json.dumps(self.groq_answer)

    def version(self):
        return self.admin.execute("SELECT version FROM h4.binding").fetchone()[0]

    def switch(self, n):
        out = self.rest("POST", "rpc/h4_switch", payload={
            "p_uid": U[n], "p_did": None, "p_request_id": uuid4(),
            "p_expected_version": self.version()})
        assert out.get("is_mine"), out
        return out["version"]

    def reading(self, weight, *, stable=True, version="current", age=0.0, kind="food"):
        self.live["food_scale_01"] = {
            "kind": kind, "weight_g": weight, "stable": stable, "state": None,
            "binding_version": self.version() if version == "current" else version,
            "received_at": time.time() - age}

    def call(self, n, method, path, body=None, origin=ORIGIN):
        headers = {"x-test-uid": U[n]} if n else {}
        if origin:
            headers["Origin"] = origin
        return self.client.request(method, "/app/api/food" + path, json=body, headers=headers)

    def before(self, n, rid=None):
        return self.call(n, "POST", "/records", {"request_id": str(rid or uuid4())})

    def after(self, n, record_id, rid=None):
        return self.call(n, "POST", f"/records/{record_id}/after", {"request_id": str(rid or uuid4())})

    def count(self):
        return self.admin.execute("SELECT count(*) FROM public.food_records").fetchone()[0]


@pytest.fixture
def env(pg):
    admin, api = pg
    admin.execute("UPDATE public.food_records SET status = 'cancelled'")  # isolate /today between tests
    return Env(admin, api)


def code(resp):
    return resp.status_code, resp.json().get("detail")


# ------------------------------------------------------------------ F-01

def test_f01_before_then_after(env):
    env.switch(1)
    env.reading(612.43)
    r = env.before(1)
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["status"] == "open" and rec["before_g"] == 612.4 and rec["eaten_g"] is None
    before_at = datetime.fromisoformat(rec["before_at"])
    assert before_at.utcoffset() == timedelta(hours=8)
    assert rec["local_date"] == before_at.date().isoformat()
    assert rec["deadline_at"] == f"{before_at.date() + timedelta(days=1)}T04:00:00+08:00"

    env.reading(227.0)
    r = env.after(1, rec["id"])
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["status"], done["after_g"], done["eaten_g"], done["eaten_basis"]) == \
        ("complete", 227.0, 385.4, "scale")
    row = env.admin.execute("SELECT session_version, after_session_version, device_id IS NOT NULL "
                            "FROM public.food_records WHERE id = %s", (rec["id"],)).fetchone()
    assert row == (env.version(), env.version(), True)


# ------------------------------------------------------------------ F-02, F-04

def test_f02_not_owner_creates_nothing(env):
    env.switch(1)
    env.reading(500)
    n = env.count()
    assert code(env.before(2)) == (409, "NOT_SCALE_OWNER")
    assert code(env.before(4)) == (409, "NOT_SCALE_OWNER")   # not an H4 member at all
    assert env.count() == n


def test_f04_after_by_former_owner(env):
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    env.switch(2)
    env.reading(300)
    assert code(env.after(1, rec["id"])) == (409, "NOT_SCALE_OWNER")
    assert env.call(1, "GET", f"/records/{rec['id']}").json()["status"] == "open"


# ------------------------------------------------------------------ F-03

def test_f03_two_people_share_the_scale(env):
    env.switch(1)
    env.reading(612.4)
    a = env.before(1).json()
    env.switch(2)
    env.reading(450.0)
    b = env.before(2).json()
    env.reading(400.0)
    assert env.after(2, b["id"]).json()["eaten_g"] == 50.0
    env.switch(1)
    env.reading(227.0)
    assert env.after(1, a["id"]).json()["eaten_g"] == 385.4
    owners = dict(env.admin.execute(
        "SELECT id::text, user_id::text FROM public.food_records WHERE id IN (%s, %s)",
        (a["id"], b["id"])).fetchall())
    assert owners == {a["id"]: U[1], b["id"]: U[2]}


# ------------------------------------------------------------------ F-05, F-06

def test_f05_reading_from_before_the_switch(env):
    env.switch(1)
    old = env.version()
    env.switch(2)
    env.reading(500, version=old)          # worker has not seen the new version yet
    assert code(env.before(2)) == (409, "NOT_STABLE")
    env.reading(500)
    assert env.before(2).status_code == 201


def test_f06_unstable_offline_empty(env):
    env.switch(1)
    n = env.count()
    env.reading(500, stable=False)
    assert code(env.before(1)) == (409, "NOT_STABLE")
    env.reading(None)
    assert code(env.before(1)) == (409, "NOT_STABLE")
    env.reading(500, age=3)
    assert code(env.before(1)) == (503, "SCALE_OFFLINE")
    env.live.clear()
    assert code(env.before(1)) == (503, "SCALE_OFFLINE")
    env.reading(500, kind="water")
    assert code(env.before(1)) == (503, "SCALE_OFFLINE")
    env.reading(4.9)
    assert code(env.before(1)) == (422, "SCALE_EMPTY")
    env.reading(-6.9)                       # zero drift seen on the real scale
    assert code(env.before(1)) == (422, "SCALE_EMPTY")
    env.reading(500, version=None)          # worker could not read the binding
    assert code(env.before(1)) == (409, "NOT_STABLE")
    assert env.count() == n


def test_rpc_rechecks_binding_in_its_transaction(env):
    """A switch between the API's check and the write is still caught."""
    env.switch(1)
    v = env.version()
    env.switch(2)
    out = env.rest("POST", "rpc/food_before", payload={
        "p_uid": U[1], "p_request_id": uuid4(), "p_session_version": v, "p_before_g": 500})
    assert out == {"error": "NOT_SCALE_OWNER"}
    out = env.rest("POST", "rpc/food_before", payload={
        "p_uid": U[2], "p_request_id": uuid4(), "p_session_version": v, "p_before_g": 500})
    assert out == {"error": "NOT_STABLE"}


# ------------------------------------------------------------------ F-07

def test_f07_after_heavier_than_before(env):
    env.switch(1)
    env.reading(300)
    rec = env.before(1).json()
    env.reading(300.1)
    assert code(env.after(1, rec["id"])) == (422, "AFTER_GT_BEFORE")
    assert env.call(1, "GET", f"/records/{rec['id']}").json()["status"] == "open"
    env.reading(300.04)                     # rounds to 300.0: nothing eaten is allowed
    done = env.after(1, rec["id"]).json()
    assert (done["status"], done["eaten_g"]) == ("complete", 0.0)


# ------------------------------------------------------------------ F-08

def test_f08_retries_with_same_request_id(env):
    env.switch(1)
    env.reading(612.4)
    rid = uuid4()
    first = env.before(1, rid).json()
    env.reading(700)                        # scale changed before the retry arrived
    again = env.before(1, rid)
    assert again.status_code == 201 and again.json() == first
    env.reading(-6.9)                       # ...or was already emptied
    assert env.before(1, rid).json() == first
    assert env.admin.execute("SELECT count(*) FROM public.food_records WHERE before_request_id = %s",
                             (rid,)).fetchone() == (1,)

    env.reading(227)
    aid = uuid4()
    done = env.after(1, first["id"], aid).json()
    env.reading(100)
    assert env.after(1, first["id"], aid).json() == done
    env.live.clear()                        # retry after the scale went offline
    assert env.after(1, first["id"], aid).json() == done
    env.reading(100)

    other = env.before(1).json()
    assert code(env.after(1, other["id"], aid)) == (409, "REQUEST_CONFLICT")
    env.switch(2)
    env.reading(500)
    assert code(env.before(2, rid)) == (409, "REQUEST_CONFLICT")


# ------------------------------------------------------------------ F-09

@pytest.mark.parametrize("at, day, deadline", [
    ("2026-12-16 12:05+08", "2026-12-16", "2026-12-17 04:00+08"),
    ("2026-12-16 23:30+08", "2026-12-16", "2026-12-17 04:00+08"),
    ("2026-12-17 00:40+08", "2026-12-17", "2026-12-18 04:00+08"),
    ("2026-12-17 01:30+08", "2026-12-17", "2026-12-18 04:00+08"),
    ("2026-12-16 16:00+00", "2026-12-17", "2026-12-18 04:00+08"),   # 00:00 Taipei
])
def test_f09_local_day_and_deadline(pg, at, day, deadline):
    admin, api = pg
    got = api.execute("SELECT local_date::text, deadline_at = %s::timestamptz "
                      "FROM public.food_local_day(%s::timestamptz, '04:00')", (deadline, at)).fetchone()
    assert got == (day, True)
    # FOOD_AFTER_DEADLINE_LOCAL = 00:00 keeps the original midnight rule
    midnight = api.execute("SELECT deadline_at FROM public.food_local_day(%s::timestamptz, '00:00')",
                           (at,)).fetchone()[0]
    assert midnight.astimezone(TZ).isoformat() == f"{day}T00:00:00+08:00".replace(
        day, (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat())


def test_f09_after_past_midnight_counts_for_the_previous_day(env):
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    # Pretend it was recorded at 23:30 yesterday; the 04:00 deadline is still ahead.
    env.admin.execute("""
        UPDATE public.food_records SET before_at = d.t, local_date = (d.t AT TIME ZONE 'Asia/Taipei')::date,
               deadline_at = (SELECT deadline_at FROM public.food_local_day(d.t, '04:00'))
        FROM (SELECT date_trunc('day', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei'
                     - interval '30 minutes' AS t) d
        WHERE id = %s""", (rec["id"],))
    now_local = datetime.now(TZ)
    env.reading(200)
    done = env.after(1, rec["id"])
    if now_local.hour < 4:
        assert done.status_code == 200 and done.json()["local_date"] < now_local.date().isoformat()
    else:  # outside 00:00–04:00 the shifted record is already overdue
        assert code(done) == (409, "INVALID_STATE")


# ------------------------------------------------------------------ F-10

def overdue(env, record_id):
    env.admin.execute("UPDATE public.food_records SET before_at = now() - interval '2 days', "
                      "deadline_at = now() - interval '1 second' WHERE id = %s", (record_id,))


def test_f10_overdue_becomes_incomplete(env):
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    overdue(env, rec["id"])
    today = env.call(1, "GET", "/today").json()
    assert [r["id"] for r in today["incomplete"]] == [rec["id"]]
    assert today["records"] == [] and today["open"] == []
    env.reading(200)
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")


def test_after_checks_the_record_before_the_scale(env):
    """An overdue or unknown record answers for itself, whatever the scale or its owner says."""
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    overdue(env, rec["id"])
    env.reading(0)                                               # empty scale
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")
    assert code(env.after(1, uuid4())) == (404, "NOT_FOUND")
    env.switch(2)                                                # no longer the owner
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")
    assert code(env.after(2, rec["id"])) == (404, "NOT_FOUND")   # someone else's record


def test_f10_after_checks_the_deadline_itself(env):
    """No read in between: the after call alone moves it to incomplete and refuses."""
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    overdue(env, rec["id"])
    env.reading(200)
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")
    assert env.admin.execute("SELECT status FROM public.food_records WHERE id = %s",
                             (rec["id"],)).fetchone() == ("incomplete",)


def test_expire_for_everyone(env):
    env.switch(2)
    env.reading(500)
    rec = env.before(2).json()
    overdue(env, rec["id"])
    assert env.rest("POST", "rpc/food_expire", payload={"p_uid": None})["expired"] >= 1


# ------------------------------------------------------------------ F-13, cancel, auth

def test_f13_other_peoples_records(env):
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    assert code(env.call(2, "GET", f"/records/{rec['id']}")) == (404, "NOT_FOUND")
    assert code(env.call(2, "DELETE", f"/records/{rec['id']}")) == (404, "NOT_FOUND")
    env.switch(2)
    env.reading(200)
    assert code(env.after(2, rec["id"])) == (404, "NOT_FOUND")
    assert code(env.call(1, "GET", f"/records/{uuid4()}")) == (404, "NOT_FOUND")


def test_cancel(env):
    env.switch(1)
    env.reading(500)
    rec = env.before(1).json()
    gone = env.call(1, "DELETE", f"/records/{rec['id']}")
    assert gone.status_code == 200 and gone.json()["status"] == "cancelled"
    assert env.call(1, "DELETE", f"/records/{rec['id']}").json()["status"] == "cancelled"
    assert env.call(1, "GET", "/today").json()["open"] == []
    env.reading(200)
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")


def test_login_origin_and_body(env):
    env.switch(1)
    env.reading(500)
    assert env.call(None, "POST", "/records", {"request_id": str(uuid4())}).status_code == 401
    assert code(env.call(1, "POST", "/records", {"request_id": str(uuid4())}, origin=None)) == \
        (403, "INVALID_ORIGIN")
    assert code(env.call(1, "POST", "/records", {"request_id": str(uuid4())},
                         origin="https://evil.example")) == (403, "INVALID_ORIGIN")
    # The browser cannot send a weight or a user id.
    assert env.call(1, "POST", "/records", {"request_id": str(uuid4()), "before_g": 1}).status_code == 422
    assert env.call(1, "POST", "/records", {"request_id": "x"}).status_code == 422
    assert env.call(1, "GET", "/today", origin=None).status_code == 200   # reads need no Origin


# ------------------------------------------------------------------ nutrients and /today totals

def test_today_totals_from_tagged_records(env):
    env.switch(1)
    recs = []
    for before, after in ((612.4, 227.0), (300.0, 100.0), (250.0, 50.0)):
        env.reading(before)
        rec = env.before(1).json()
        env.reading(after)
        recs.append(env.after(1, rec["id"]).json())
    env.reading(400)
    still_open = env.before(1).json()
    # Tagging is stage 2; here service_role sets the snapshot directly and the trigger
    # derives nutrients from eaten_g.
    env.api.execute("""UPDATE public.food_records SET food_name = '雞腿便當', nutrition_source = 'manual',
        per100_kcal = 159, per100_kcal_raw = 166, per100_protein_g = 7.8, per100_fat_g = 5.7,
        per100_carb_g = 19.4 WHERE id = %s""", (recs[0]["id"],))
    env.api.execute("""UPDATE public.food_records SET food_name = '豆漿', nutrition_source = 'manual',
        per100_kcal = 35, per100_kcal_raw = 35, per100_protein_g = 3.5, per100_carb_g = 1.5
        WHERE id = %s""", (recs[1]["id"],))   # fat unknown -> partial
    today = env.call(1, "GET", "/today").json()
    first = next(r for r in today["records"] if r["id"] == recs[0]["id"])
    assert first["nutrients"] == {"kcal": 612.8, "kcal_raw": 639.8, "protein_g": 30.1,
                                  "fat_g": 22.0, "carb_g": 74.8}
    assert first["food"] == {"name": "雞腿便當", "nutrition_source": "manual"}
    t = today["totals"]
    assert t["counted"] == 2 and t["partial"] is True
    assert (t["kcal"], t["fat_g"], t["protein_g"]) == (682.8, 22.0, 37.1)
    assert [r["id"] for r in today["untagged"]] == [recs[2]["id"], still_open["id"]]
    assert [r["id"] for r in today["open"]] == [still_open["id"]]

    # untagging clears the derived nutrients
    env.api.execute("""UPDATE public.food_records SET food_name = NULL, nutrition_source = NULL,
        per100_kcal = NULL, per100_kcal_raw = NULL, per100_protein_g = NULL, per100_fat_g = NULL,
        per100_carb_g = NULL WHERE id = %s""", (recs[1]["id"],))
    assert env.call(1, "GET", f"/records/{recs[1]['id']}").json()["nutrients"] is None


def test_totals_helper_without_records():
    assert totals([]) == {"counted": 0, "partial": False, "kcal": 0, "kcal_raw": 0,
                          "protein_g": 0, "fat_g": 0, "carb_g": 0}


# ------------------------------------------------------------------ privileges

def test_function_privileges(pg):
    admin, api = pg
    acl = dict(admin.execute("""SELECT proname, coalesce(proacl::text, '') FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace AND proname LIKE 'food\\_%'""").fetchall())
    assert acl["food_records_derive"] == "{h4=X/h4}"
    for name in ("food_local_day", "food_expire", "food_before", "food_after", "food_cancel",
                 "food_tag", "food_untag", "food_complete_manually", "food_ai_estimate_save"):
        assert acl[name] == "{h4=X/h4,service_role=X/h4}", (name, acl[name])
    for role in ("anon", "authenticated"):
        api.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
        try:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                api.execute("SELECT public.food_expire(NULL)")
        finally:
            api.execute("SET ROLE service_role")


def test_params_from_env():
    p = load_params({"FOOD_AFTER_DEADLINE_LOCAL": "00:00", "FOOD_EMPTY_G": "8"})
    assert p["FOOD_AFTER_DEADLINE_LOCAL"] == "00:00" and p["FOOD_EMPTY_G"] == 8.0
    for bad in ({"FOOD_AFTER_DEADLINE_LOCAL": "25:00"}, {"FOOD_EMPTY_G": "0"}):
        with pytest.raises(ValueError):
            load_params(bad)


# ================================================================== stage 2

@pytest.fixture(scope="module")
def seeded(pg):
    admin, _ = pg
    admin.execute("""INSERT INTO public.food_catalog (source, source_code, source_version, name_zh,
        common_names, category, kcal_per_100g, kcal_adjusted_per_100g, protein_g_per_100g,
        fat_g_per_100g, carb_g_per_100g, reference_serving_g) VALUES
        ('t', 'T1', 'v', '測白飯', '測米飯,測飯', '穀物類', 183, 180, 3, 0.5, 40, 200),
        ('t', 'T2', 'v', '測白飯糰', NULL, '穀物類', 200, NULL, 4, 2, 40, NULL),
        ('t', 'T3', 'v', '測雞腿肉', NULL, '肉類', 150, 150, 20, 8, 0, NULL)
        ON CONFLICT DO NOTHING""")
    admin.execute("""INSERT INTO public.food_container_types (name, ref_weight_g, source) VALUES
        ('測瓷碗', 150, '測試'), ('測鐵碗', 90.5, '測試'), ('測超重容器', 4000, '測試')
        ON CONFLICT DO NOTHING""")
    ids = dict(admin.execute("SELECT name_zh, id FROM public.food_catalog WHERE source = 't'").fetchall())
    ctypes = dict(admin.execute("SELECT name, id FROM public.food_container_types").fetchall())
    return {"food": {k: str(v) for k, v in ids.items()}, "ctype": {k: str(v) for k, v in ctypes.items()}}


def new_record(env, weight=500.0, n=1):
    env.switch(n)
    env.reading(weight)
    r = env.before(n)
    assert r.status_code == 201, r.text
    return r.json()


def put_food(env, rec, body, n=1):
    return env.call(n, "PUT", f"/records/{rec['id']}/food", body)


def estimate(env, name=None, state="na"):
    name = name or f"測{uuid4().hex[:8]}"
    r = env.call(1, "POST", "/ai-estimate", {"name": name, "state": state})
    return name, r


# ------------------------------------------------------------------ search, container types

def test_search_orders_exact_prefix_then_rest(env, seeded):
    r = env.call(1, "GET", "/search?q=測白飯")
    assert r.status_code == 200
    names = [x["name"] for x in r.json()]
    assert names == ["測白飯", "測白飯糰"]
    first = r.json()[0]
    assert first["food_id"] == seeded["food"]["測白飯"] and first["source"] == "衛福部食品營養成分資料庫"
    assert first["per_100g"] == {"kcal": 180.0, "kcal_raw": 183.0, "protein_g": 3.0,
                                 "fat_g": 0.5, "carb_g": 40.0}
    # no adjusted kcal -> the raw value is shown
    assert r.json()[1]["per_100g"]["kcal"] == 200.0
    # matches common_names too
    assert [x["name"] for x in env.call(1, "GET", "/search?q=測米飯").json()] == ["測白飯"]
    assert len(env.call(1, "GET", "/search?q=測白飯&limit=1").json()) == 1


def test_search_validation_and_login(env, seeded):
    for query in ("q=", "q=%20%20", "q=" + "字" * 51, "q=%25", "q=_", "q=測&limit=0",
                  "q=測&limit=51", "q=測&limit=abc", "q=測&limit=-1"):
        assert code(env.call(1, "GET", f"/search?{query}")) == (422, "VALIDATION_ERROR"), query
    assert env.call(None, "GET", "/search?q=測").status_code == 401
    assert env.call(1, "GET", "/search?q=" + "字" * 50).status_code == 200


def test_container_types(env, seeded):
    r = env.call(1, "GET", "/container-types")
    assert r.status_code == 200
    by_name = {x["name"]: x for x in r.json()}
    assert by_name["測鐵碗"]["ref_weight_g"] == 90.5 and by_name["測鐵碗"]["source"] == "測試"
    assert by_name["測瓷碗"]["id"] == seeded["ctype"]["測瓷碗"]
    assert env.call(None, "GET", "/container-types").status_code == 401


# ------------------------------------------------------------------ tagging

def test_tag_from_catalog_then_nutrients_follow_eaten(env, seeded):
    rec = new_record(env, 500.0)
    r = put_food(env, rec, {"food_id": seeded["food"]["測白飯"]})
    assert r.status_code == 200, r.text
    assert r.json()["food"] == {"name": "測白飯", "nutrition_source": "database"}
    assert r.json()["nutrients"] is None                       # nothing eaten yet
    env.reading(114.6)
    done = env.after(1, rec["id"]).json()
    assert done["eaten_g"] == 385.4
    assert done["nutrients"] == {"kcal": 693.7, "kcal_raw": 705.3, "protein_g": 11.6,
                                 "fat_g": 1.9, "carb_g": 154.2}
    # the record keeps its own copy: changing the catalog later does not move it
    env.admin.execute("UPDATE public.food_catalog SET kcal_adjusted_per_100g = 999 WHERE name_zh = '測白飯'")
    try:
        assert env.call(1, "GET", f"/records/{rec['id']}").json()["nutrients"]["kcal"] == 693.7
    finally:
        env.admin.execute("UPDATE public.food_catalog SET kcal_adjusted_per_100g = 180 WHERE name_zh = '測白飯'")
    # re-tag after completion recalculates
    r = put_food(env, rec, {"food_id": seeded["food"]["測雞腿肉"]})
    assert (r.json()["food"]["name"], r.json()["nutrients"]["kcal"]) == ("測雞腿肉", 578.1)
    # untag clears the nutrients; repeating is harmless
    for _ in range(2):
        r = env.call(1, "DELETE", f"/records/{rec['id']}/food")
        assert r.status_code == 200 and r.json()["food"] is None and r.json()["nutrients"] is None
    assert r.json()["status"] == "complete" and r.json()["eaten_g"] == 385.4


def test_tag_errors(env, seeded):
    rec = new_record(env)
    food = seeded["food"]["測白飯"]
    assert code(put_food(env, rec, {"food_id": str(uuid4())})) == (422, "FOOD_NOT_FOUND")
    assert code(put_food(env, rec, {"ai_estimate_id": "no:such:key"})) == (422, "FOOD_NOT_FOUND")
    for body in ({}, {"food_id": food, "name": "x"}, {"name": "x"},
                 {"per_100g": {"kcal": 1, "protein_g": 0, "fat_g": 0, "carb_g": 0}},
                 {"food_id": food, "ai_estimate_id": "k"}):
        assert put_food(env, rec, body).status_code == 422, body
    bad = {"kcal": 901, "protein_g": 1, "fat_g": 1, "carb_g": 1}
    assert put_food(env, rec, {"name": "x", "per_100g": bad}).status_code == 422
    assert put_food(env, rec, {"name": "x", "per_100g": {**bad, "kcal": -1}}).status_code == 422
    assert put_food(env, rec, {"name": "x" * 51, "per_100g": {**bad, "kcal": 1}}).status_code == 422
    assert put_food(env, rec, {"name": "   ", "per_100g": {**bad, "kcal": 1}}).status_code == 422
    assert put_food(env, rec, {"food_id": food, "x": 1}).status_code == 422
    # someone else's record looks like it does not exist
    assert code(put_food(env, rec, {"food_id": food}, n=2)) == (404, "NOT_FOUND")
    assert code(env.call(2, "DELETE", f"/records/{rec['id']}/food")) == (404, "NOT_FOUND")
    assert put_food(env, rec, {"food_id": food}, n=None).status_code == 401
    assert env.call(1, "PUT", f"/records/{rec['id']}/food", {"food_id": food},
                    origin="https://evil.example").status_code == 403
    # cancelled records cannot be tagged
    env.call(1, "DELETE", f"/records/{rec['id']}")
    assert code(put_food(env, rec, {"food_id": food})) == (409, "INVALID_STATE")
    assert code(env.call(1, "DELETE", f"/records/{rec['id']}/food")) == (409, "INVALID_STATE")


def test_tag_manual(env, seeded):
    rec = new_record(env)
    body = {"name": "  雞腿便當 ", "per_100g": {"kcal": 180, "protein_g": 9, "fat_g": 7, "carb_g": 20}}
    r = put_food(env, rec, body)
    assert r.status_code == 200, r.text
    assert r.json()["food"] == {"name": "雞腿便當", "nutrition_source": "manual"}
    row = env.admin.execute("SELECT food_id, ai_estimate_key, per100_kcal, per100_kcal_raw "
                            "FROM public.food_records WHERE id = %s", (rec["id"],)).fetchone()
    assert row == (None, None, 180, 180)


# ------------------------------------------------------------------ AI estimate

def test_ai_estimate_is_cached_and_stored(env, seeded):
    name = f"測樹豆{uuid4().hex[:6]}"
    calls = len(env.groq_calls)
    r = env.call(1, "POST", "/ai-estimate", {"name": name, "state": "dried"})
    assert r.status_code == 200, r.text
    est = r.json()
    assert est["name"] == f"{name}(乾燥)".lower()
    assert est["per_100g"] == {"kcal": 150, "protein_g": 10, "fat_g": 5, "carb_g": 20}
    assert (est["confidence"], est["needs_review"], est["prompt_version"]) == ("medium", True, "food-est-v1")
    assert est["estimate_id"] == f"food-est-v1:{est['model']}:{est['name']}"
    assert len(env.groq_calls) == calls + 1
    assert env.call(1, "POST", "/ai-estimate", {"name": name, "state": "dried"}).json() == est
    assert len(env.groq_calls) == calls + 1                      # the second one came from the table
    assert env.call(2, "POST", "/ai-estimate", {"name": name, "state": "dried"}).json() == est
    # another state is another estimate; "na" adds nothing to the name
    assert estimate(env, name, "raw")[1].json()["name"] == f"{name}(生)".lower()
    assert estimate(env, name, "na")[1].json()["name"] == name.lower()
    assert len(env.groq_calls) == calls + 3
    row = env.admin.execute("SELECT created_by::text, response_sha256 ~ '^[0-9a-f]{64}$' "
                            "FROM public.food_ai_estimates WHERE cache_key = %s", (est["estimate_id"],)).fetchone()
    assert row == (U[1], True)


def test_ai_estimate_rate_limit_counts_groq_calls_only(env, seeded):
    """6 Groq calls per user per minute (FOOD_ESTIMATE_RATE_PER_MIN); cache hits and other users are free."""
    first = None
    for i in range(6):
        name, r = estimate(env, f"限流{uuid4().hex[:6]}", "cooked")
        assert r.status_code in (200, 429), r.text
        if r.status_code == 429:  # earlier tests of this user already used part of the minute
            break
        first = first or (name, r.json())
    name, r = estimate(env, f"限流{uuid4().hex[:6]}", "cooked")
    assert r.status_code == 429 and r.json()["detail"] == "RATE_LIMITED"
    calls = len(env.groq_calls)
    if first:  # the cache is not rate limited
        again = env.call(1, "POST", "/ai-estimate", {"name": first[0], "state": "cooked"})
        assert again.status_code == 200 and again.json() == first[1]
        assert len(env.groq_calls) == calls
    other = env.call(2, "POST", "/ai-estimate", {"name": f"限流{uuid4().hex[:6]}", "state": "cooked"})
    assert other.status_code == 200


def test_ai_estimate_failures(env, seeded, monkeypatch):
    name = f"測{uuid4().hex[:8]}"
    env.groq_answer = {"recognized": False, "confidence": "low", "per_100g": {}}
    r = env.call(1, "POST", "/ai-estimate", {"name": name, "state": "na"})
    assert (r.status_code, r.json()) == (422, {"detail": "ESTIMATE_REJECTED", "reason": "NOT_RECOGNIZED"})
    env.groq_answer = {"recognized": True, "confidence": "high",
                       "per_100g": {"energy_kcal": 800, "protein_g": 1, "fat_g": 1, "carbohydrate_g": 1}}
    r = env.call(1, "POST", "/ai-estimate", {"name": name, "state": "na"})
    assert (r.status_code, r.json()["reason"]) == (422, "ENERGY_INCONSISTENT")
    assert env.admin.execute("SELECT count(*) FROM public.food_ai_estimates WHERE name LIKE %s",
                             (name + "%",)).fetchone()[0] == 0     # rejected answers are not stored
    r = env.call(1, "POST", "/ai-estimate", {"name": "x" * 60, "state": "na"})
    assert (r.status_code, r.json()["reason"]) == (422, "NAME_TOO_LONG")
    env.groq_error = "UPSTREAM_HTTP_429"
    assert code(env.call(1, "POST", "/ai-estimate", {"name": name, "state": "na"})) == (503, "ESTIMATE_UNAVAILABLE")
    env.groq_error = None
    for body in ({"name": name, "state": "boiled"}, {"name": name}, {"state": "na"}):
        assert env.call(1, "POST", "/ai-estimate", body).status_code == 422
    assert env.call(1, "POST", "/ai-estimate", {"name": name, "state": "na"}, origin=None).status_code == 403
    assert env.call(None, "POST", "/ai-estimate", {"name": name, "state": "na"}).status_code == 401
    # no key and no transport: unavailable, and nothing is called
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    bare = Env(env.admin, env.api, groq=False)
    assert code(bare.call(1, "POST", "/ai-estimate", {"name": name, "state": "na"})) == (503, "ESTIMATE_UNAVAILABLE")


def test_tag_with_ai_estimate(env, seeded):
    rec = new_record(env)
    _, r = estimate(env)
    est = r.json()                                               # confidence medium
    # a medium estimate cannot be used as it is
    assert code(put_food(env, rec, {"ai_estimate_id": est["estimate_id"]})) == (409, "ESTIMATE_NEEDS_REVIEW")
    assert env.call(1, "GET", f"/records/{rec['id']}").json()["food"] is None
    # confirmed with the same numbers -> ai_estimate (values come from the stored estimate)
    r = put_food(env, rec, {"ai_estimate_id": est["estimate_id"], "name": "雞腿便當",
                            "per_100g": est["per_100g"]})
    assert r.status_code == 200, r.text
    assert r.json()["food"] == {"name": "雞腿便當", "nutrition_source": "ai_estimate"}
    # one number changed -> manual, the estimate stays linked
    edited = {**est["per_100g"], "kcal": 160}
    r = put_food(env, rec, {"ai_estimate_id": est["estimate_id"], "name": "雞腿便當", "per_100g": edited})
    assert r.json()["food"]["nutrition_source"] == "manual"
    row = env.admin.execute("SELECT ai_estimate_key, per100_kcal FROM public.food_records WHERE id = %s",
                            (rec["id"],)).fetchone()
    assert row == (est["estimate_id"], 160)
    # high confidence can be used without editing
    env.groq_answer["confidence"] = "high"
    _, r2 = estimate(env)
    assert r2.json()["needs_review"] is False
    r = put_food(env, rec, {"ai_estimate_id": r2.json()["estimate_id"]})
    assert r.json()["food"]["nutrition_source"] == "ai_estimate"
    assert r.json()["food"]["name"] == r2.json()["name"]
    # untag drops the link too
    env.call(1, "DELETE", f"/records/{rec['id']}/food")
    assert env.admin.execute("SELECT ai_estimate_key FROM public.food_records WHERE id = %s",
                             (rec["id"],)).fetchone() == (None,)
    # editing without an estimate id is just manual
    r = put_food(env, rec, {"name": "x", "per_100g": est["per_100g"]})
    assert r.json()["food"]["nutrition_source"] == "manual"


# ------------------------------------------------------------------ complete-manually

def complete(env, rec, method, value=None, n=1, rid=None):
    body = {"request_id": str(rid or uuid4()), "method": method}
    if value is not None:
        body["value"] = value
    return env.call(n, "POST", f"/records/{rec['id']}/complete-manually", body)


def basis(env, rec):
    return env.admin.execute("SELECT eaten_basis, container_type_id::text, container_weight_g, after_g "
                             "FROM public.food_records WHERE id = %s", (rec["id"],)).fetchone()


def test_complete_each_method(env, seeded):
    ct = seeded["ctype"]
    for method, value, eaten, expect in (
        ("container_type", ct["測瓷碗"], 350.0, ("container_type", ct["測瓷碗"], 150, None)),
        ("container_weight", 120.5, 379.5, ("container_weight", None, 120.5, None)),
        ("ignore_container", None, 500.0, ("ignore_container", None, None, None)),
        ("eaten_g", 230, 230.0, ("manual", None, None, None)),
        ("eaten_g", 0, 0.0, ("manual", None, None, None)),
    ):
        rec = new_record(env, 500.0)
        r = complete(env, rec, method, value)
        assert r.status_code == 200, (method, r.text)
        assert (r.json()["status"], r.json()["eaten_g"], r.json()["after_g"]) == ("complete", eaten, None)
        assert basis(env, rec) == expect, method
        assert r.json()["eaten_basis"] == expect[0]


def test_complete_from_incomplete_and_nutrients(env, seeded):
    rec = new_record(env, 500.0)
    put_food(env, rec, {"food_id": seeded["food"]["測白飯"]})
    env.admin.execute("UPDATE public.food_records SET status = 'incomplete' WHERE id = %s", (rec["id"],))
    r = complete(env, rec, "container_weight", 100)
    assert (r.status_code, r.json()["eaten_g"]) == (200, 400.0)
    assert r.json()["nutrients"]["kcal"] == 720.0
    today = env.call(1, "GET", "/today").json()
    assert rec["id"] in [x["id"] for x in today["records"]] and not today["incomplete"]


def test_complete_errors(env, seeded):
    ct = seeded["ctype"]
    rec = new_record(env, 500.0)
    assert code(complete(env, rec, "container_weight", 500.1)) == (422, "NEGATIVE_AMOUNT")
    assert code(complete(env, rec, "container_type", ct["測超重容器"])) == (422, "NEGATIVE_AMOUNT")
    assert code(complete(env, rec, "container_type", str(uuid4()))) == (422, "FOOD_NOT_FOUND")
    for method, value in (("container_type", "not-a-uuid"), ("container_type", None),
                          ("container_weight", 0), ("container_weight", -5), ("container_weight", None),
                          ("container_weight", "12"), ("container_weight", True),
                          ("container_weight", 20001), ("eaten_g", -1), ("eaten_g", 5000.1),
                          ("eaten_g", None), ("eaten_g", [1]), ("ignore_container", 5)):
        assert code(complete(env, rec, method, value)) == (422, "VALIDATION_ERROR"), (method, value)
    assert complete(env, rec, "weigh_it", 1).status_code == 422
    assert env.call(1, "POST", f"/records/{rec['id']}/complete-manually", {"method": "ignore_container"}
                    ).status_code == 422                          # no request_id
    assert code(complete(env, rec, "ignore_container", n=2)) == (404, "NOT_FOUND")
    assert complete(env, rec, "ignore_container", n=None).status_code == 401
    assert env.call(1, "POST", f"/records/{rec['id']}/complete-manually",
                    {"request_id": str(uuid4()), "method": "ignore_container"}, origin=None).status_code == 403
    assert env.admin.execute("SELECT status FROM public.food_records WHERE id = %s",
                             (rec["id"],)).fetchone() == ("open",)       # nothing above changed it
    # eaten_g edge: exactly the maximum is fine
    assert complete(env, rec, "eaten_g", 5000).status_code == 200
    # already complete, cancelled -> INVALID_STATE; scale after-weight no longer works either
    assert code(complete(env, rec, "ignore_container")) == (409, "INVALID_STATE")
    env.reading(100)
    assert code(env.after(1, rec["id"])) == (409, "INVALID_STATE")
    gone = new_record(env)
    env.call(1, "DELETE", f"/records/{gone['id']}")
    assert code(complete(env, gone, "ignore_container")) == (409, "INVALID_STATE")


def test_complete_is_idempotent(env, seeded):
    rec = new_record(env, 500.0)
    rid = uuid4()
    first = complete(env, rec, "container_weight", 100, rid=rid)
    assert first.status_code == 200
    again = complete(env, rec, "container_weight", 100, rid=rid)
    assert (again.status_code, again.json()) == (200, first.json())
    other = new_record(env, 400.0)
    assert code(complete(env, other, "ignore_container", rid=rid)) == (409, "REQUEST_CONFLICT")
    assert code(complete(env, rec, "ignore_container", n=2, rid=rid)) == (409, "REQUEST_CONFLICT")
    assert env.admin.execute("SELECT status FROM public.food_records WHERE id = %s",
                             (other["id"],)).fetchone() == ("open",)


# ------------------------------------------------------------------ privileges (stage 2)

def test_stage2_functions_not_callable_by_anon(pg):
    _, api = pg
    for role in ("anon", "authenticated"):
        api.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
        try:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                api.execute("SELECT public.food_untag(%s, %s)", (U[1], uuid4()))
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                api.execute("SELECT public.food_complete_manually(%s, %s, %s, 'ignore_container', NULL, NULL)",
                            (U[1], uuid4(), uuid4()))
        finally:
            api.execute("SET ROLE service_role")


def test_tables_not_writable_by_service_role_where_not_granted(pg):
    _, api = pg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        api.execute("UPDATE public.food_ai_estimates SET confidence = 'high'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        api.execute("INSERT INTO public.food_container_types (name, ref_weight_g, source) VALUES ('x', 1, 'x')")
