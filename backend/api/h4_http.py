"""Common HTTP contract for the PostgREST backend and the isolated lab."""
import os
from urllib.parse import urlsplit
from secrets import compare_digest
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

if __package__:
    from .webapp import SESSION_COOKIE, verify_session
else:
    from webapp import SESSION_COOKIE, verify_session


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(strict=True, ge=0, le=2**63 - 1)


class DiscordActor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")


# Both device names resolve to the one station. This is not a sensor write grant.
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


def scale_routes(run, session_secret, receiver_key, webapp_origin=None):
    origin = webapp_origin if webapp_origin is not None else os.getenv("WEBAPP_ORIGIN", "")
    parsed = urlsplit(origin)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
            or origin != f"{parsed.scheme}://{parsed.netloc}" or "*" in origin
            or any(c.isspace() for c in origin)):
        raise ValueError("WEBAPP_ORIGIN must be a single HTTP(S) origin without a path")
    # Validate the optional port at startup, never infer the origin from proxy headers.
    if parsed.port == 0:
        raise ValueError("Invalid WEBAPP_ORIGIN port")
    if not session_secret or not receiver_key:
        raise ValueError("H4 needs Web and Receiver credentials")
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

    def operate(identity, response, switch=None, device_id=None):
        response.headers["Cache-Control"] = "private, no-store"
        result = run(identity, switch, device_id)
        return Snapshot.model_validate(result)

    @routes.get("/app/api/scales/status")
    def web_status(response: Response, device_id: DeviceId | None = None,
                   uid: UUID = Depends(web_actor)) -> Snapshot:
        return operate(uid, response, device_id=device_id)

    @routes.post("/app/api/scales/switch")
    def web_switch(body: Switch, request: Request, response: Response,
                   uid: UUID = Depends(web_actor)) -> Snapshot:
        if request.headers.getlist("origin") != [origin]:
            raise HTTPException(403, "INVALID_ORIGIN")
        return operate(uid, response, body)

    @routes.post("/internal/discord/h4/scales/status", dependencies=[Depends(receiver)])
    def discord_status(body: DiscordStatus, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response, device_id=body.device_id)

    @routes.post("/internal/discord/h4/scales/switch", dependencies=[Depends(receiver)])
    def discord_switch(body: DiscordSwitch, response: Response) -> Snapshot:
        return operate(body.discord_user_id, response, body)

    return routes


WATER = "water_scale_01"
BINDING_DEVICES = ("water_scale_01", "food_scale_01")


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed_at: AwareDatetime


class Start(Sample):
    event_id: UUID
    device_id: str
    event_type: Literal["drink_candidate"]
    expected_session_id: UUID | None
    expected_version: int = Field(ge=0, strict=True)
    weight_before_g: float = Field(gt=0, le=10000, strict=True)


class Complete(Sample):
    weight_after_g: float = Field(gt=0, le=10000, strict=True)


class Baseline(Sample):
    request_id: UUID
    expected_version: int = Field(ge=0, strict=True)
    weight_g: float = Field(gt=0, le=10000, strict=True)


def sensor_routes(execute, key):
    def verify(x_smartintake_sensor_key: str = Header(default="")):
        if not key or not compare_digest(x_smartintake_sensor_key.encode(), key.encode()):
            raise HTTPException(403, "Forbidden")

    routes = APIRouter(prefix="/internal/sensor", dependencies=[Depends(verify)])

    def run(op, device=WATER, **payload):
        allowed = BINDING_DEVICES if op == "binding" else (WATER,)
        if device not in allowed:
            raise HTTPException(403, "DEVICE_DENIED")
        payload["device_id"] = device
        result = execute(op, payload)
        if "error" in result:
            code = result["error"]
            raise HTTPException({"DEVICE_DENIED":403,"NOT_FOUND":404,"INVALID_SAMPLE":422}.get(code,409),code)
        return result

    @routes.get("/devices/{device_id}/binding")
    def binding(device_id: str):
        return run("binding",device_id)

    @routes.post("/events/start",status_code=201)
    def start(body: Start):
        return run("start",body.device_id,**body.model_dump(mode="json",exclude={"device_id"}))

    @routes.post("/events/{event_id}/complete")
    def complete(event_id: UUID,body: Complete):
        return run("complete",event_id=str(event_id),**body.model_dump(mode="json"))

    @routes.post("/devices/{device_id}/baseline")
    def baseline(device_id: str,body: Baseline):
        return run("baseline",device_id,**body.model_dump(mode="json"))

    @routes.get("/events/{event_id}")
    def event(event_id: UUID):
        return run("event",event_id=str(event_id))

    return routes
