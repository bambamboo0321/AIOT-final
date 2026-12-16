"""Local H4 adapters for a signed Web session and a trusted Discord Receiver."""
from secrets import compare_digest
from typing import Literal
from uuid import UUID, uuid4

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


class DiscordSwitch(Switch, DiscordActor):
    pass


class Snapshot(BaseModel):
    outcome: Literal["status", "changed", "unchanged"]
    owner: str | None
    version: int
    session_id: UUID | None
    ready: bool
    is_mine: bool
    water_state: Literal["idle", "lifted", "suspended"]
    my_water_state: Literal["idle", "lifted", "suspended"]


def router(connect, session_secret, receiver_key):
    routes = APIRouter(tags=["H4 scales"])

    def web_actor(request: Request):
        try:
            session = verify_session(request.cookies.get(SESSION_COOKIE), session_secret)
        except (ValueError, TypeError, UnicodeError):
            session = None
        if not session or not isinstance(session.get("did"), str):
            raise HTTPException(401, "LOGIN_REQUIRED")
        return session["did"]

    def receiver(x_smartintake_internal_key: str = Header(default="")):
        if not compare_digest(x_smartintake_internal_key.encode(), receiver_key.encode()):
            raise HTTPException(401, "INVALID_RECEIVER")

    def operate(did: str, response: Response, switch: Switch | None = None):
        response.headers["Cache-Control"] = "private, no-store"
        body = {"action": "status", "view": "scales"}
        rid = uuid4()
        if switch is not None:
            body.update(action="switch", version=switch.expected_version)
            rid = switch.request_id
        try:
            with connect() as db, db.transaction():
                db.execute("SET LOCAL lock_timeout='750ms'")
                db.execute("SET LOCAL statement_timeout='1500ms'")
                row = db.execute("""
                    SELECT h4_lab.operate(id, %s, %s) FROM h4_lab.member
                    WHERE discord_id=%s
                """, (rid, Jsonb(body), did)).fetchone()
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
    def web_status(response: Response, did: str = Depends(web_actor)) -> Snapshot:
        return operate(did, response)

    @routes.post("/app/api/scales/switch")
    def web_switch(body: Switch, request: Request, response: Response,
                   did: str = Depends(web_actor)) -> Snapshot:
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "INVALID_ORIGIN")
        return operate(did, response, body)

    @routes.post("/internal/discord/h4/scales/status", dependencies=[Depends(receiver)])
    def discord_status(body: DiscordActor, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response)

    @routes.post("/internal/discord/h4/scales/switch", dependencies=[Depends(receiver)])
    def discord_switch(body: DiscordSwitch, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response, body)

    return routes
