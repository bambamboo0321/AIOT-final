"""Single-worker local simulator. All identities are synthetic."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from typing import Literal

STATION, WATER, FOOD = [str(UUID(int=i)) for i in (1, 3, 4)]
DEVICES = {WATER: ("drink_candidate", 120), FOOD: ("food_weight", 300)}
WEB = "/app/api/stations/{station_id}"
EVENTS = "/internal/sensor/events"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Version(Model):
    expected_version: int = Field(strict=True, ge=0)


class Switch(Version):
    request_id: UUID


class Start(Version):
    event_id: UUID
    device_id: UUID
    expected_session_id: UUID | None
    event_type: Literal["drink_candidate", "food_weight"]
    observed_at: AwareDatetime


class Measurement(Model):
    net_g: float = Field(strict=True, gt=0, le=10000, allow_inf_nan=False)


class Complete(Model):
    measurement: Measurement
    observed_at: AwareDatetime


class Cancel(Model):
    reason: Literal["unstable", "user_cancelled", "reset"]


class Decision(Model):
    action: Literal["confirm", "reject"]


def error(status, code, rid=None):
    return JSONResponse(dict(error=dict(code=code, message=code.replace("_", " "),
                                        retryable=status == 503), request_id=rid), status)


def create_app(clock=lambda: datetime.now(timezone.utc), *, origin="http://127.0.0.1:18084"):
    api = FastAPI(title="H4 local mock")
    lock = Lock()
    state = dict(version=0, owner=None, session=None, requests={}, events={},
                 records={}, history=[], quarantine=[])
    api.state.data = state
    api.state.before_commit = lambda: None

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(422, "INVALID_PAYLOAD")

    def transact(operation):
        # Publish only after the entire operation succeeds. Keep response objects detached.
        with lock:
            draft = deepcopy(state)
            now = clock()
            for event in draft["events"].values():
                if event["state"] == "collecting" and now >= event["expires_at"]:
                    event["state"] = "expired"
            try:
                result = operation(draft, now)
                api.state.before_commit()
            except OSError:
                return error(503, "TEMPORARILY_UNAVAILABLE")
            state.update(draft)
            return result

    def web(request, station_id, operation):
        actor = request.headers.get("x-mock-user")
        if not actor:
            return error(401, "UNAUTHENTICATED")
        if actor not in ("U1", "U2", "U3"):
            return error(403, "FORBIDDEN")
        if station_id != STATION:
            return error(404, "NOT_FOUND")
        if request.method == "POST" and (
            request.headers.get("origin") != origin
            or request.headers.get("x-csrf-token") != "mock-" + actor
        ):
            return error(403, "FORBIDDEN")
        return transact(lambda s, now: operation(s, now, actor))

    def binding(s, now, actor=None):
        result = dict(station_id=STATION, state="active" if s["owner"] else "unbound",
                      session_id=s["session"], session_version=s["version"],
                      device_ids=list(DEVICES), server_time=now.isoformat(),
                      measurement_in_progress=any(e["state"] == "collecting"
                                                  for e in s["events"].values()))
        if actor:
            result["active_user"] = s["owner"] and dict(display_name=s["owner"],
                                                        is_self=actor == s["owner"])
        return result

    @api.get(WEB + "/binding")
    def get_binding(request: Request, station_id: str):
        return web(request, station_id, binding)

    @api.post(WEB + "/switch")
    @api.post(WEB + "/release")
    def change(request: Request, station_id: str, body: Switch):
        release = request.url.path.endswith("/release")
        rid = str(body.request_id)

        def apply(s, now, actor):
            key = (actor, release, body.expected_version)
            previous = s["requests"].get(rid)
            if previous:
                if previous[0] != key:
                    return error(409, "IDEMPOTENCY_CONFLICT", rid)
                return previous[1]
            if body.expected_version != s["version"]:
                result = error(409, "VERSION_CONFLICT", rid)
            elif release and actor != s["owner"]:
                return error(403, "FORBIDDEN", rid)
            elif not release and s["owner"] == actor:
                result = dict(request_id=rid, outcome="unchanged", committed_version=s["version"],
                              binding=binding(s, now, actor))
            elif binding(s, now)["measurement_in_progress"]:
                result = error(409, "MEASUREMENT_IN_PROGRESS", rid)
            else:
                if s["session"]:
                    s["history"][-1]["ended_at"] = now
                s["version"] += 1
                s["session"] = None if release else str(uuid4())
                s["owner"] = None if release else actor
                if not release:
                    s["history"].append(dict(id=s["session"], owner=actor, started_at=now,
                                             version=s["version"], ended_at=None))
                result = dict(request_id=rid, outcome="released" if release else "changed",
                              committed_version=s["version"], binding=binding(s, now, actor))
            s["requests"][rid] = (key, result)
            return result
        return web(request, station_id, apply)

    @api.get(WEB + "/switch-requests/{rid}")
    def lookup(request: Request, station_id: str, rid: UUID):
        def find(s, now, actor):
            row = s["requests"].get(str(rid))
            return row[1] if row and row[0][0] == actor else error(404, "NOT_FOUND")
        return web(request, station_id, find)

    @api.get("/internal/sensor/devices/{device_id}/binding")
    def sensor_binding(request: Request, device_id: str):
        if device_id not in DEVICES or request.headers.get("x-mock-device") != device_id:
            return error(401, "UNAUTHENTICATED")
        return transact(binding)

    def snapshot(e):
        return {k: v for k, v in e.items() if k not in ("owner", "start", "finish")}

    @api.post(EVENTS + "/start")
    def start(request: Request, body: Start):
        device, eid = str(body.device_id), str(body.event_id)
        if device not in DEVICES or request.headers.get("x-mock-device") != device:
            return error(401, "UNAUTHENTICATED")
        kind, seconds = DEVICES[device]
        if body.event_type != kind:
            return error(422, "INVALID_PAYLOAD")

        def begin(s, now):
            previous = s["events"].get(eid)
            if previous:
                if previous["device_id"] != device:
                    return error(404, "NOT_FOUND")
                if previous["start"] != body:
                    return error(409, "IDEMPOTENCY_CONFLICT")
                return snapshot(previous)
            if any(q["event_id"] == eid for q in s["quarantine"]):
                return error(409, "EVENT_STATE_CONFLICT")
            if not s["session"]:
                reason = "UNBOUND"
            elif body.expected_version != s["version"] or str(body.expected_session_id) != s["session"]:
                reason = "VERSION_CONFLICT"
            elif any(e["device_id"] == device and e["state"] == "collecting"
                     for e in s["events"].values()):
                reason = "MEASUREMENT_IN_PROGRESS"
            else:
                event = dict(event_id=eid, device_id=device, station_id=STATION,
                             owner=s["owner"], session_id=s["session"], session_version=s["version"],
                             event_type=kind, start=body, started_at=now, state="collecting",
                             expires_at=now + timedelta(seconds=seconds))
                s["events"][eid] = event
                return JSONResponse(snapshot_json(event), 201)
            s["quarantine"].append(dict(event_id=eid, device_id=device, reason=reason,
                                        received_at=now, payload=body))
            return error(409, reason)
        return transact(begin)

    def snapshot_json(event):
        return jsonable_encoder(snapshot(event))

    def quarantine(s, eid, device, reason, now, body):
        if not any(q["event_id"] == eid and q["device_id"] == device
                   and q["payload"] == body for q in s["quarantine"]):
            s["quarantine"].append(dict(event_id=eid, device_id=device, reason=reason,
                                        received_at=now, payload=body))

    def event_action(request, eid, body=None):
        device = request.headers.get("x-mock-device")
        if device not in DEVICES:
            return error(401, "UNAUTHENTICATED")

        def apply(s, now):
            event = s["events"].get(eid)
            if not event and isinstance(body, Complete):
                quarantine(s, eid, device, "NO_START", now, body)
                return error(409, "EVENT_STATE_CONFLICT")
            if not event or event["device_id"] != device:
                return error(404, "NOT_FOUND")
            if body is None:
                return snapshot(event)
            if event.get("finish") == body:
                return snapshot(event)
            if event["state"] != "collecting":
                if event["state"] == "expired" and isinstance(body, Complete):
                    quarantine(s, eid, device, "EXPIRED", now, body)
                code = ("IDEMPOTENCY_CONFLICT" if type(event.get("finish")) is type(body)
                        else "EVENT_STATE_CONFLICT")
                return error(409, code)
            if isinstance(body, Cancel):
                event.update(state="cancelled", finish=body)
                return snapshot(event)
            if device == WATER and not 10 <= body.measurement.net_g <= 500:
                return error(422, "INVALID_PAYLOAD")
            rid = str(uuid4())
            event.update(state="completed", finish=body, completed_at=now, record_id=rid)
            s["records"][rid] = dict(snapshot(event), owner=event["owner"],
                                     net_g=body.measurement.net_g, status="pending")
            return JSONResponse(snapshot_json(event), 201)
        return transact(apply)

    @api.get(EVENTS + "/{eid}")
    def read(request: Request, eid: UUID):
        return event_action(request, str(eid))

    @api.post(EVENTS + "/{eid}/complete")
    def complete(request: Request, eid: UUID, body: Complete):
        return event_action(request, str(eid), body)

    @api.post(EVENTS + "/{eid}/cancel")
    def cancel(request: Request, eid: UUID, body: Cancel):
        return event_action(request, str(eid), body)

    @api.get(WEB + "/records")
    def records(request: Request, station_id: str):
        return web(request, station_id, lambda s, now, actor: [
            r for r in s["records"].values() if r["owner"] == actor])

    @api.post(WEB + "/records/{rid}")
    def resolve(request: Request, station_id: str, rid: UUID, body: Decision):
        def decide(s, now, actor):
            record = s["records"].get(str(rid))
            if not record or record["owner"] != actor:
                return error(404, "NOT_FOUND")
            status = "confirmed" if body.action == "confirm" else "rejected"
            if record["status"] not in ("pending", status):
                return error(409, "EVENT_STATE_CONFLICT")
            record["status"] = status
            return record
        return web(request, station_id, decide)
    return api


app = create_app()
