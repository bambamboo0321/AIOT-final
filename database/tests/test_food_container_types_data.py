"""20261218_food_container_types_data.sql on a disposable PostgreSQL (no production access).

    .venv/bin/python -m pytest -v database/tests/test_food_container_types_data.py
"""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.h4_v2.local_pg import private_cluster  # noqa: E402

MIGRATIONS = ROOT / "database" / "migrations"
DATA = MIGRATIONS / "20261218_food_container_types_data.sql"


@pytest.fixture(scope="module")
def db():
    with private_cluster() as sock, psycopg.connect(
        host=sock, hostaddr="", user="h4", dbname="postgres", port=5432, autocommit=True
    ) as conn:
        conn.execute((ROOT / "experiments/h4_v2/legacy_fixture.sql").read_text())
        conn.execute((MIGRATIONS / "20261216_food_catalog.sql").read_text())
        conn.execute((MIGRATIONS / "20261217_food_records.sql").read_text())
        yield conn


def rows(db):
    return db.execute("SELECT name, ref_weight_g, source FROM public.food_container_types ORDER BY name").fetchall()


def test_inserts_two_containers_with_source(db):
    db.execute(DATA.read_text())
    got = {name: (weight, source) for name, weight, source in rows(db)}
    assert set(got) == {"塑膠盒", "木盒"}
    assert got["塑膠盒"][0] == Decimal("15.0") and got["木盒"][0] == Decimal("71.4")
    for _, source in got.values():
        assert "pi-an 實測" in source and "2026-12-17" in source and "歸零前" in source


def test_rerun_does_not_duplicate_or_overwrite(db):
    db.execute("UPDATE public.food_container_types SET ref_weight_g = 99.9 WHERE name = '木盒'")
    db.execute(DATA.read_text())
    assert len(rows(db)) == 2
    assert dict((n, w) for n, w, _ in rows(db))["木盒"] == Decimal("99.9")
