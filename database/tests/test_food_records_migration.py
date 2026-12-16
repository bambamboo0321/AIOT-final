"""20261217_food_records.sql on a disposable PostgreSQL (no production access).

    .venv/bin/python -m pytest -v database/tests

Uses experiments/h4_v2's private cluster and its synthetic legacy fixture
(app_users, devices, Supabase-like roles). Supabase's default privileges are
imitated first, so the test also proves the migration strips them.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.h4_v2.local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
U1 = "00000000-0000-4000-8000-000000000001"
T0 = datetime(2026, 12, 17, 12, 5, tzinfo=timezone(timedelta(hours=8)))
DEADLINE = datetime(2026, 12, 18, 4, 0, tzinfo=timezone(timedelta(hours=8)))


@pytest.fixture(scope="module")
def db():
    with private_cluster() as sock, psycopg.connect(
        host=sock, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute((ROOT / "experiments/h4_v2/legacy_fixture.sql").read_text())
        # Supabase-like defaults: new tables give these to every API role.
        conn.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT TRUNCATE, REFERENCES, TRIGGER "
                     "ON TABLES TO anon, authenticated, service_role")
        conn.execute((MIGRATIONS / "20261216_food_catalog.sql").read_text())
        conn.execute((MIGRATIONS / "20261217_food_records.sql").read_text())
        conn.execute("INSERT INTO public.food_catalog(source, source_code, source_version, name_zh, "
                     "kcal_per_100g, kcal_adjusted_per_100g) VALUES ('tfnd','T1','test','雞腿便當',170,165)")
        yield conn


@contextmanager
def rolled_back(db):
    """Run inside a transaction that is always undone, so tests stay independent."""
    with db.transaction(force_rollback=True):
        yield db


def food_id(db):
    return db.execute("SELECT id FROM public.food_catalog WHERE source_code='T1'").fetchone()[0]


def open_record(db, **extra):
    cols = {"user_id": U1, "session_id": uuid4(), "session_version": 1, "local_date": T0.date(),
            "deadline_at": DEADLINE, "before_g": 612.4, "before_at": T0, "before_request_id": uuid4()}
    cols.update(extra)
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    return db.execute(f"INSERT INTO public.food_records ({names}) VALUES ({marks}) RETURNING id",
                      list(cols.values())).fetchone()[0]


def violates(db, sql, params=(), match=None):
    with pytest.raises(psycopg.errors.IntegrityError) as err:
        with rolled_back(db):
            db.execute(sql, params)
    if match:
        assert match in str(err.value), err.value


def test_privileges_and_rls(db):
    rows = dict(db.execute("""
        SELECT relname, relacl::text || ' rls=' || relrowsecurity FROM pg_class
        WHERE relnamespace = 'public'::regnamespace
          AND relname IN ('food_container_types', 'food_ai_estimates', 'food_records')""").fetchall())
    assert rows == {
        "food_container_types": "{h4=arwdDxt/h4,service_role=r/h4} rls=true",
        "food_ai_estimates": "{h4=arwdDxt/h4,service_role=ar/h4} rls=true",
        "food_records": "{h4=arwdDxt/h4,service_role=arw/h4} rls=true",
    }
    for role, sql in (("anon", "SELECT 1 FROM public.food_records"),
                      ("authenticated", "SELECT 1 FROM public.food_records"),
                      ("service_role", "DELETE FROM public.food_records"),
                      ("service_role", "TRUNCATE public.food_records"),
                      ("service_role", "UPDATE public.food_ai_estimates SET confidence = 'high'"),
                      ("service_role", "INSERT INTO public.food_container_types(name, ref_weight_g, source) "
                                       "VALUES ('x', 1, 'x')")):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with rolled_back(db):
                db.execute(f"SET LOCAL ROLE {role}")
                db.execute(sql)


def test_scale_flow_tag_and_nutrients(db):
    with rolled_back(db):
        rid = open_record(db)
        db.execute("""UPDATE public.food_records SET food_name = '雞腿便當', nutrition_source = 'database',
                      food_id = %s, per100_kcal = 165, per100_kcal_raw = 170 WHERE id = %s""", (food_id(db), rid))
        db.execute("""UPDATE public.food_records SET status = 'complete', after_g = 227.0, after_at = %s,
                      after_session_id = %s, after_session_version = 2, after_request_id = %s,
                      eaten_g = 385.4, eaten_basis = 'scale', kcal = 635.9, kcal_raw = 655.2
                      WHERE id = %s""", (T0 + timedelta(minutes=36), uuid4(), uuid4(), rid))
        assert db.execute("SELECT status, eaten_g FROM public.food_records WHERE id = %s",
                          (rid,)).fetchone() == ("complete", Decimal("385.4"))


def test_manual_completion_methods(db):
    with rolled_back(db):
        box = db.execute("INSERT INTO public.food_container_types(name, ref_weight_g, source) "
                         "VALUES ('便當盒', 45.0, 'test') RETURNING id").fetchone()[0]
        for basis, fields, eaten in (
            ("container_type", {"container_type_id": box, "container_weight_g": 45.0}, 567.4),
            ("container_weight", {"container_weight_g": 30.0}, 582.4),
            ("ignore_container", {}, 612.4),
            ("manual", {}, 200.0),
        ):
            rid = open_record(db, status="incomplete")
            sets = ", ".join(f"{k} = %s" for k in fields)
            db.execute(f"UPDATE public.food_records SET status = 'complete', eaten_basis = %s, eaten_g = %s"
                       f"{', ' + sets if sets else ''} WHERE id = %s", [basis, eaten, *fields.values(), rid])


def test_ai_estimate_cache_and_tag(db):
    with rolled_back(db):
        db.execute("""INSERT INTO public.food_ai_estimates(cache_key, name, per_100g, confidence, model,
                      prompt_version, response_sha256, estimated_at, created_by)
                      VALUES ('food-est-v1:openai/gpt-oss-20b:樹豆(乾燥)', '樹豆(乾燥)', %s, 'medium',
                      'openai/gpt-oss-20b', 'food-est-v1', %s, now(), %s)""",
                   (Jsonb({"energy_kcal": 300, "protein_g": 20, "fat_g": 1.5, "carbohydrate_g": 60}),
                    "0" * 64, U1))
        rid = open_record(db)
        db.execute("""UPDATE public.food_records SET food_name = '樹豆（乾燥）', nutrition_source = 'ai_estimate',
                      ai_estimate_key = 'food-est-v1:openai/gpt-oss-20b:樹豆(乾燥)', per100_kcal = 300
                      WHERE id = %s""", (rid,))
    violates(db, """INSERT INTO public.food_ai_estimates(cache_key, name, per_100g, confidence, model,
                    prompt_version, response_sha256, estimated_at)
                    VALUES ('wrong-key', 'x', '{"energy_kcal":1,"protein_g":1,"fat_g":1,"carbohydrate_g":1}',
                    'high', 'm', 'p', %s, now())""", ("0" * 64,), "check")


def test_rejects_inconsistent_records(db):
    def bad(extra: dict, match: str):
        cols = {"user_id": U1, "session_id": uuid4(), "session_version": 1, "local_date": T0.date(),
                "deadline_at": DEADLINE, "before_g": 612.4, "before_at": T0, "before_request_id": uuid4()}
        cols.update(extra)
        violates(db, f"INSERT INTO public.food_records ({', '.join(cols)}) "
                     f"VALUES ({', '.join(['%s'] * len(cols))})", list(cols.values()), match)

    after = {"after_at": T0 + timedelta(minutes=30), "after_session_id": uuid4(), "after_session_version": 2}
    bad({"after_g": 700.0, **after}, "food_records_check")                                         # after > before
    bad({"status": "complete"}, "food_records_complete_has_amount")                    # no amount
    bad({"status": "complete", "after_g": 227.0, **after, "eaten_g": 300.0,
         "eaten_basis": "scale"}, "food_records_basis_fields")                         # wrong subtraction
    bad({"after_g": 227.0}, "food_records_after_together")                              # missing time/snapshot
    bad({"status": "complete", "eaten_g": 700.0, "eaten_basis": "ignore_container"},
        "food_records_basis_fields")
    bad({"food_name": "雞腿便當", "nutrition_source": "database"}, "food_records_tag_fields")  # no food_id
    bad({"per100_kcal": 165.0}, "food_records_tag_fields")                              # numbers without a tag
    bad({"food_name": "x", "nutrition_source": "manual", "per100_kcal": 100.0, "kcal": 50.0},
        "food_records_nutrients_need_amount")                                           # nutrients before eaten_g
    bad({"status": "done"}, "food_records_status_check")
    bad({"deadline_at": T0 - timedelta(hours=1)}, "food_records_deadline_after_before")

    with rolled_back(db):
        req = uuid4()
        open_record(db, before_request_id=req)
        with pytest.raises(psycopg.errors.UniqueViolation):
            open_record(db, before_request_id=req)
