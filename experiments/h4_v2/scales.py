"""Local H4 adapters for a signed Web session and a trusted Discord Receiver."""
import os
from urllib.parse import urlsplit
from secrets import compare_digest
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from backend.api.webapp import SESSION_COOKIE, verify_session


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(strict=True, ge=0, le=2**63 - 1)


class DiscordActor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")


# Both device names resolve to the one lab station. This is not a sensor write grant.
DeviceId = Literal["water_scale_01", "food_scale_01"]


class DiscordStatus(DiscordActor):
    device_id: DeviceId | None = None


class DiscordSwitch(Switch, DiscordActor):
    pass


class Owner(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    name: str


class Snapshot(BaseModel):
    outcome: Literal["status", "changed", "unchanged"]
    state: Literal["unbound", "active"]
    owner: Owner | None
    version: int
    session_id: UUID | None
    ready: bool
    is_mine: bool
    water_state: Literal["idle", "lifted", "suspended"]
    my_water_state: Literal["idle", "lifted", "suspended"]


def router(connect, session_secret, receiver_key, webapp_origin=None):
    origin = webapp_origin if webapp_origin is not None else os.getenv("WEBAPP_ORIGIN", "")
    parsed = urlsplit(origin)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
            or origin != f"{parsed.scheme}://{parsed.netloc}" or "*" in origin
            or any(c.isspace() for c in origin)):
        raise ValueError("WEBAPP_ORIGIN must be a single HTTP(S) origin without a path")
    # Validate the optional port at startup, never infer the origin from proxy headers.
    if parsed.port == 0:
        raise ValueError("Invalid WEBAPP_ORIGIN port")
    routes = APIRouter(tags=["H4 scales"])

    def web_actor(request: Request):
        try:
            session = verify_session(request.cookies.get(SESSION_COOKIE), session_secret)
        except (ValueError, TypeError, UnicodeError):
            session = None
        if not session or not isinstance(session.get("uid"), str):
            raise HTTPException(401, "LOGIN_REQUIRED")
        try:
            return UUID(session["uid"])
        except ValueError:
            raise HTTPException(401, "LOGIN_REQUIRED") from None

    def receiver(x_smartintake_internal_key: str = Header(default="")):
        if not compare_digest(x_smartintake_internal_key.encode(), receiver_key.encode()):
            raise HTTPException(401, "INVALID_RECEIVER")

    def operate(identity: UUID | str, response: Response, switch: Switch | None = None):
        response.headers["Cache-Control"] = "private, no-store"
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
                    return Snapshot.model_validate(result)
            # Commit conflict receipts too. The same failed request must stay failed.
            raise HTTPException(409, result["outcome"])
        except psycopg.Error:
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE") from None

    @routes.get("/app/api/scales/status")
    def web_status(response: Response, device_id: DeviceId | None = None,
                   uid: UUID = Depends(web_actor)) -> Snapshot:
        return operate(uid, response)

    @routes.post("/app/api/scales/switch")
    def web_switch(body: Switch, request: Request, response: Response,
                   uid: UUID = Depends(web_actor)) -> Snapshot:
        if request.headers.getlist("origin") != [origin]:
            raise HTTPException(403, "INVALID_ORIGIN")
        return operate(uid, response, body)

    @routes.post("/internal/discord/h4/scales/status", dependencies=[Depends(receiver)])
    def discord_status(body: DiscordStatus, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response)

    @routes.post("/internal/discord/h4/scales/switch", dependencies=[Depends(receiver)])
    def discord_switch(body: DiscordSwitch, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response, body)

    return routes
