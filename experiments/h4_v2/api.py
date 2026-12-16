"""In-process test adapter. Keys are synthetic and supplied by the local harness."""
from typing import Literal
from uuid import UUID
from .sensor import router

import psycopg
from fastapi import FastAPI, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    action: Literal["switch", "status", "continue", "cancel", "confirm", "reject",
                    "baseline", "start", "return", "tick"]
    version: int | None = Field(default=None, ge=0, strict=True)
    event_id: UUID | None = None
    device_id: str | None = None
    grams: float | None = Field(default=None, strict=True, allow_inf_nan=False)
    stable: bool | None = Field(default=None, strict=True)


def create_app(connect, users, worker_key, *, session_secret=None, receiver_key=None,
               webapp_origin=None):
    if not worker_key or worker_key in users or "worker" in users.values() or "" in users:
        raise ValueError("Separate user and Worker credentials required")
    app = FastAPI(title="H4 v0.2 disposable lab")

    app.include_router(router(connect,worker_key))
    if session_secret is not None or receiver_key is not None:
        from .scales import router as scales_router
        keys = {session_secret, receiver_key, worker_key}
        if not session_secret or not receiver_key or len(keys) != 3 or keys.intersection(users):
            raise ValueError("Use distinct Web, Receiver, Worker and lab credentials")
        app.include_router(scales_router(connect, session_secret, receiver_key, webapp_origin))

    @app.post("/h4")
    def execute(cmd: Command, authorization: str = Header(default="")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401)
        key = authorization[7:]
        who = "worker" if key == worker_key else users.get(key)
        if not who:
            raise HTTPException(401)
        if cmd.action in ("start", "baseline", "return"):
            raise HTTPException(403)
        if cmd.action in ("start", "return", "continue", "cancel", "confirm", "reject") and not cmd.event_id:
            raise HTTPException(422)
        body = cmd.model_dump(mode="json", exclude={"request_id"}, exclude_none=True)
        try:
            with connect() as conn:
                result = conn.execute("SELECT h4_lab.operate(%s,%s,%s)",
                                      (who, cmd.request_id, Jsonb(body))).fetchone()[0]
        except psycopg.errors.RaiseException as exc:
            if exc.diag.message_primary in ("FORBIDDEN", "DEVICE_DENIED"):
                raise HTTPException(403) from None
            raise HTTPException(503) from None
        except psycopg.Error:
            raise HTTPException(503) from None
        code = result["outcome"]
        if code.isupper():
            raise HTTPException({"NOT_FOUND": 404, "INVALID_SAMPLE": 422}.get(code, 409), code)
        return result
    return app
