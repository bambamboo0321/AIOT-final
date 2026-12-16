"""Direct PostgreSQL adapter for the disposable lab only."""
from uuid import UUID

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from backend.api.h4_http import scale_routes


def router(connect, session_secret, receiver_key, webapp_origin=None):
    def run(identity, switch, device_id):
        actor = (identity, None) if isinstance(identity, UUID) else (None, identity)
        try:
            with connect() as db, db.transaction():
                if switch is None:
                    db.execute("SET TRANSACTION READ ONLY")
                db.execute("SET LOCAL lock_timeout='750ms'")
                db.execute("SET LOCAL statement_timeout='1500ms'")
                if switch is None:
                    row = db.execute("""
                        SELECT h4_lab.scale_snapshot(s, m.id, 'status', statement_timestamp())
                        FROM h4_lab.member_identity m CROSS JOIN h4_lab.station s
                        WHERE m.app_user_id=%s OR m.discord_id=%s
                    """, actor).fetchone()
                else:
                    body = dict(action="switch", view="scales", version=switch.expected_version)
                    row = db.execute("""
                        SELECT h4_lab.operate(id, %s, %s) FROM h4_lab.member_identity
                        WHERE app_user_id=%s OR discord_id=%s
                    """, (switch.request_id, Jsonb(body), *actor)).fetchone()
                if not row:
                    raise HTTPException(403, "NOT_A_MEMBER")
                result = row[0]
                if not result["outcome"].isupper():
                    return result
            # Commit conflict receipts too. The same failed request must stay failed.
            raise HTTPException(409, result["outcome"])
        except psycopg.Error:
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE") from None

    return scale_routes(run, session_secret, receiver_key, webapp_origin)
