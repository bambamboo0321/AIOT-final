"""Live scale readings for the Web App (contracts/scale-live.md).

Display only: nothing here creates, changes or confirms a record.

  Sensor Worker  --POST /internal/scales/live (Sensor Key, ~2 Hz)-->  memory
  Browser        <--GET /app/api/scales/live (SSE, session cookie)--  memory

All logged-in users see both scales (Web App decision W6). The owner shown is
looked up on the server from the device binding, never taken from the worker.
"""

import asyncio
import json
import time
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

ONLINE_S = 10          # no reading for this long -> offline
OWNER_CACHE_S = 5      # binding lookup cache
TICK_S = 0.5           # SSE check interval
HEARTBEAT_S = 15       # keep Cloudflare / Nginx from closing idle streams
STREAM_MAX_S = 600     # client reconnects (and re-checks the session) after this

LABELS = {"water": "水杯杯墊", "food": "食物秤"}
H4_DEVICES = ("water_scale_01", "food_scale_01")
STATE_LABELS = {
    # water worker (hardware/water_worker/fsm.py)
    "NO_OWNER": "未綁定使用者",
    "NEED_BASELINE": "等待放上杯子",
    "IGNORE_NEXT_LIFT": "等待拿走前一位的杯子",
    "CUP_PRESENT": "杯子在秤上",
    "LIFTED": "拿起中",
    "SUSPENDED": "量測暫停中",
    # food scale (hardware/smartintake_hw/live.py)
    "EMPTY": "空秤",
    "SETTLING": "等待穩定",
    "LOADED": "秤上有東西",
}


class LiveInput(BaseModel):
    device_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    kind: Literal["water", "food"]
    weight_g: float | None = Field(default=None, ge=-1000, le=20000)
    stable: bool = False
    state: str | None = Field(default=None, max_length=32, pattern=r"^[A-Z0-9_]+$")
    binding_version: int | None = None
    observed_at: datetime | None = None


def create_live_routers(*, verify_sensor_key, current_user, db_request, h4_status=None):
    store = {}        # device_id -> latest reading
    owners = {}       # device_id -> (fetched_at, owner dict | None)

    internal = APIRouter()
    public = APIRouter(prefix="/app/api")

    @internal.post("/internal/scales/live", dependencies=[Depends(verify_sensor_key)])
    def ingest(data: LiveInput):
        store[data.device_id] = {
            "kind": data.kind,
            "weight_g": data.weight_g,
            "stable": data.stable,
            "state": data.state,
            "binding_version": data.binding_version,
            "received_at": time.time(),
        }
        return {"status": "ok"}

    def owner_of(device_id, uid):
        cached = owners.get(device_id)
        if cached and time.time() - cached[0] < OWNER_CACHE_S:
            return cached[1]
        owner = None
        if h4_status and device_id in H4_DEVICES:
            # H4 binding is the source of truth once enabled (owner = app_users.id).
            try:
                snap = h4_status(uid, device_id)
                o = snap.get("owner")
                owner = {"id": str(o["id"]), "name": o["name"]} if o else None
                owners[device_id] = (time.time(), owner)
                return owner
            except Exception as exc:
                print(f"Live H4 owner lookup failed: {type(exc).__name__}", flush=True)
                return cached[1] if cached else None
        try:
            devices = db_request("GET", "devices", {
                "select": "current_user_id",
                "device_name": f"eq.{device_id}",
                "limit": "1",
            }) or []
            user_id = devices[0].get("current_user_id") if devices else None
            if user_id:
                users = db_request("GET", "app_users", {
                    "select": "id,display_name", "id": f"eq.{user_id}", "limit": "1",
                }) or []
                if users:
                    owner = {"id": str(users[0]["id"]), "name": users[0]["display_name"]}
        except Exception as exc:  # display only: never fail the stream on lookup
            print(f"Live owner lookup failed: {type(exc).__name__}", flush=True)
            owner = cached[1] if cached else None
        owners[device_id] = (time.time(), owner)
        return owner

    def snapshot(user):
        now = time.time()
        scales = []
        for device_id, r in sorted(store.items(), key=lambda kv: kv[1]["kind"] != "water"):
            age = now - r["received_at"]
            owner = owner_of(device_id, user["uid"])
            weight = r["weight_g"]
            scales.append({
                "device_id": device_id,
                "kind": r["kind"],
                "label": LABELS[r["kind"]],
                "online": age < ONLINE_S,
                "weight_g": round(weight, 1) if weight is not None else None,
                "stable": r["stable"],
                "state": r["state"],
                "state_label": STATE_LABELS.get(r["state"] or "", r["state"]),
                "owner_name": owner["name"] if owner else None,
                "owner_is_me": bool(owner and owner["id"] == user["uid"]),
                "age_s": round(age, 1),
            })
        return {"scales": scales}

    @public.get("/scales")
    def scales_snapshot(request: Request):
        return snapshot(current_user(request))

    @public.get("/scales/live")
    async def scales_live(request: Request):
        user = current_user(request)  # 401 before the stream starts

        async def events():
            started = last_sent_at = time.monotonic()
            last = None
            yield "retry: 3000\n\n"
            while time.monotonic() - started < STREAM_MAX_S:
                if await request.is_disconnected():
                    return
                data = await run_in_threadpool(snapshot, user)
                # age_s changes every tick; compare without it
                key = json.dumps([{k: v for k, v in s.items() if k != "age_s"} for s in data["scales"]])
                if key != last:
                    last = key
                    last_sent_at = time.monotonic()
                    yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
                elif time.monotonic() - last_sent_at > HEARTBEAT_S:
                    last_sent_at = time.monotonic()
                    yield ": ping\n\n"
                await asyncio.sleep(TICK_S)

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        })

    internal.latest = store.get  # read-only use by food.py (capture on 記錄); never mutate
    return internal, public
