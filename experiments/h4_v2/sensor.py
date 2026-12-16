from secrets import compare_digest
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

WATER = "water_scale_01"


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


def router(connect, key):
    def verify(x_smartintake_sensor_key: str = Header(default="")):
        if not key or not compare_digest(x_smartintake_sensor_key.encode(), key.encode()):
            raise HTTPException(403, "Forbidden")

    routes = APIRouter(prefix="/internal/sensor", dependencies=[Depends(verify)])

    def run(op, device=WATER, **payload):
        if device != WATER:
            raise HTTPException(403, "DEVICE_DENIED")
        payload["device_id"] = device
        try:
            with connect() as conn:
                result = conn.execute("SELECT h4_lab.sensor(%s,%s)", (op, Jsonb(payload))).fetchone()[0]
        except psycopg.Error:
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE") from None
        if "error" in result:
            code = result["error"]
            raise HTTPException({"NOT_FOUND":404,"INVALID_SAMPLE":422}.get(code,409),code)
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
