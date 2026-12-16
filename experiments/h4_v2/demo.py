"""Single-presenter H4 walkthrough. Only starts against a new private cluster."""
from pathlib import Path

import psycopg
import uvicorn
from fastapi import Header
from fastapi.responses import FileResponse
from psycopg.rows import dict_row
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api import create_app
from .local_pg import private_cluster

ROOT = Path(__file__).parent


def demo_app(socket):
    def connect():
        return psycopg.connect(host=socket, hostaddr="", port=5432, dbname="postgres",
                               user="h4", autocommit=True, connect_timeout=4)

    with connect() as db:
        db.execute((ROOT / "schema.sql").read_text())

    app = create_app(connect, {"demo-T1": "T1", "demo-T2": "T2"}, "demo-worker")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def reset():
        with connect() as db, db.transaction():
            db.execute("""
                TRUNCATE h4_lab.worker_receipt, h4_lab.receipt, h4_lab.record,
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
            return dict(station=station, events=events, notices=notices)

    return app


if __name__ == "__main__":
    with private_cluster() as socket:
        uvicorn.run(demo_app(socket), host="127.0.0.1", port=18087)
