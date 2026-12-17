"""Single-presenter H4 walkthrough. Only starts against a new private cluster."""
from pathlib import Path

import psycopg
import uvicorn
from uuid import UUID

from fastapi import Header, HTTPException
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from psycopg.rows import dict_row
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api import create_app
from .local_pg import private_cluster

ROOT = Path(__file__).parent


USERS = {"demo-"+alias: alias for alias in ("T1", "T2", "T3")}


class Meal(BaseModel, extra="forbid"):
    request_id: UUID
    record_id: UUID | None = None
    version: int = Field(gt=0)
    grams: float = Field(ge=5, le=20000, allow_inf_nan=False)


def demo_app(socket):
    def connect():
        return psycopg.connect(host=socket, hostaddr="", port=5432, dbname="postgres",
                               user="h4", autocommit=True, connect_timeout=4)

    with connect() as db:
        db.execute((ROOT / "schema.sql").read_text())

        db.execute((ROOT / "legacy_fixture.sql").read_text())
        # Adapt the H4 lab station to H3's binding shape without copying owner state.
        db.execute("""
            INSERT INTO devices(device_name,device_type) VALUES ('food_scale_01','food_scale');
            CREATE SCHEMA h4;
            CREATE VIEW h4.binding AS
                SELECT m.app_user_id AS owner_id, s.session_id, s.version
                FROM h4_lab.station s JOIN h4_lab.member m ON m.id=s.owner;
        """)
        for name in ("20261216_food_catalog", "20261217_food_records", "20261217_food_rpc"):
            db.execute((ROOT.parents[1] / "database/migrations" / (name+".sql")).read_text())

    app = create_app(connect, USERS, "demo-worker")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def reset():
        with connect() as db, db.transaction():
            db.execute("""
                TRUNCATE public.food_records, h4_lab.worker_receipt, h4_lab.receipt, h4_lab.record,
                         h4_lab.outbox, h4_lab.water_event;
                UPDATE h4_lab.station SET owner='T1', version=1,
                    session_id=gen_random_uuid(), baseline=450;
            """)

    reset()

    @app.get("/")
    def index():
        return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-store"})

    @app.post("/demo/reset")
    def restart(x_demo: str = Header()):
        if x_demo == "restart":
            reset()
        return snapshot()

    @app.post("/demo/meal")
    def capture(meal: Meal, authorization: str = Header("")):
        actor = USERS.get(authorization.removeprefix("Bearer "))
        if not authorization.startswith("Bearer ") or not actor:
            raise HTTPException(401)
        with connect() as db:
            uid = db.execute("SELECT app_user_id FROM h4_lab.member WHERE id=%s", (actor,)).fetchone()[0]
            if meal.record_id:
                result = db.execute("SELECT food_after(%s,%s,%s,%s,%s::numeric)",
                                    (uid, meal.record_id, meal.request_id, meal.version, meal.grams))
            else:
                result = db.execute("SELECT food_before(%s,%s,%s,%s::numeric)",
                                    (uid, meal.request_id, meal.version, meal.grams))
            reply = result.fetchone()[0]
            if "error" in reply:
                code = reply["error"]
                raise HTTPException(404 if code == "NOT_FOUND" else 409, code)
            return {"id": reply["record"]["id"]}

    @app.get("/demo/state")
    def snapshot():
        with connect() as db, db.transaction(), db.cursor(row_factory=dict_row) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            station = cur.execute("SELECT * FROM h4_lab.station").fetchone()
            events = cur.execute("""
                SELECT e.id, e.owner, e.state, e.before_g, e.after_g, e.origin_version,
                       r.ml, r.status FROM h4_lab.water_event e
                LEFT JOIN h4_lab.record r ON r.source_event_id=e.id ORDER BY started_at
            """).fetchall()
            notices = cur.execute("""
                SELECT recipient, new_owner, event_id,
                       to_char(at_time AT TIME ZONE 'Asia/Taipei','HH24:MI:SS') AS sent
                FROM h4_lab.outbox WHERE kind='switch' ORDER BY at_time
            """).fetchall()
            meals = cur.execute("""
                SELECT f.id, m.id AS owner, f.before_g, f.after_g, f.eaten_g, f.status,
                       f.session_version, f.after_session_version
                FROM food_records f JOIN h4_lab.member m ON m.app_user_id=f.user_id
                ORDER BY f.before_at
            """).fetchall()
            return dict(station=station, events=events, notices=notices, meals=meals)

    return app


if __name__ == "__main__":
    with private_cluster() as socket:
        uvicorn.run(demo_app(socket), host="127.0.0.1", port=18089)
