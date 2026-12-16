"""Direct PostgreSQL adapter for the disposable lab only."""
import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from backend.api.h4_http import WATER, sensor_routes


def router(connect, key):
    def execute(op, payload):
        try:
            with connect() as conn:
                return conn.execute("SELECT h4_lab.sensor(%s,%s)", (op, Jsonb(payload))).fetchone()[0]
        except psycopg.Error:
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE") from None

    return sensor_routes(execute, key)
