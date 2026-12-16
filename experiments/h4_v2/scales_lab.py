"""Loopback-only playground with fresh PostgreSQL and synthetic credentials."""
from functools import partial
from pathlib import Path
from secrets import token_urlsafe
from time import time

import psycopg
import uvicorn
import os
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.api.webapp import sign_session
from .api import create_app
from .local_pg import private_cluster


def main():
    with private_cluster() as socket:
        connect = partial(psycopg.connect, host=socket, hostaddr="", port=5432,
                          user="h4", dbname="postgres", connect_timeout=3)
        with connect() as db:
            db.execute(Path(__file__).with_name("schema.sql").read_text())
            members = db.execute("""
                SELECT id, discord_id, app_user_id FROM h4_lab.member_identity
                WHERE id IN ('T1','T2','T3') ORDER BY id
            """).fetchall()
        secret = token_urlsafe()
        receiver = token_urlsafe()
        worker = token_urlsafe()
        app = create_app(connect, {}, worker, session_secret=secret, receiver_key=receiver,
                         webapp_origin=os.getenv("WEBAPP_ORIGIN", "http://127.0.0.1:18088"))
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
        print("Disposable lab only. Use these assignments in a second shell:")
        for name, did, uid in members:
            token = sign_session(dict(uid=str(uid), did=did, exp=int(time())+3600), secret)
            print(f"{name}={token} DID_{name}={did}")
        print(f"RECEIVER={receiver} WORKER={worker}", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=18088, access_log=False)


if __name__ == "__main__":
    main()
