"""Food records for the Web App (/app/api/food/*), contracts/food.md v0.2.

Stage 1: before / after (scale), read one, today, cancel, overdue -> incomplete.
Stage 2 (later PR): search, tagging, AI estimate, container types, manual completion.

  Browser --POST /app/api/food/records (session cookie, request_id only)--> here
  here: H4 binding (rpc/h4_status) + latest live reading (live.py memory) -> capture
  here --rpc/food_before|food_after--> Supabase (re-checks the binding in one transaction)

The browser never sends a user id, a weight or nutrients (food.md section 4).
"""

import os
import time
from datetime import date, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

DEVICE_ID = "food_scale_01"

# food.md section 9. Untested defaults, adjustable (Illustrative).
DEFAULTS = {
    "FOOD_READING_MAX_AGE_S": 2.0,
    "FOOD_EMPTY_G": 5.0,
    "FOOD_AFTER_DEADLINE_LOCAL": "04:00",
    "FOOD_PENDING_DAYS": 7,     # how far back GET /today lists incomplete records
}

# RPC error code -> HTTP status (food.md section 8)
RPC_ERRORS = {
    "NOT_FOUND": 404,
    "NOT_SCALE_OWNER": 409,
    "NOT_STABLE": 409,
    "INVALID_STATE": 409,
    "REQUEST_CONFLICT": 409,
    "AFTER_GT_BEFORE": 422,
    "INVALID_REQUEST": 422,
}
NUTRIENTS = ("kcal", "kcal_raw", "protein_g", "fat_g", "carb_g")


class RequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


def load_params(env=os.environ):
    p = {}
    for key, default in DEFAULTS.items():
        raw = env.get(key)
        p[key] = default if raw in (None, "") else type(default)(raw)
    hh, mm = p["FOOD_AFTER_DEADLINE_LOCAL"].split(":")
    if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
        raise ValueError("FOOD_AFTER_DEADLINE_LOCAL must be HH:MM")
    if p["FOOD_READING_MAX_AGE_S"] <= 0 or p["FOOD_EMPTY_G"] <= 0 or p["FOOD_PENDING_DAYS"] < 1:
        raise ValueError("Invalid FOOD_* parameter")
    return p


def _num(value):
    return None if value is None else float(value)


def _local(ts, tz):
    if ts is None:
        return None
    return datetime.fromisoformat(ts).astimezone(tz).isoformat()


def present(row, tz):
    """food_records row (PostgREST / to_jsonb) -> API record, food.md 4.7."""
    food = None
    if row.get("food_name"):
        food = {"name": row["food_name"], "nutrition_source": row["nutrition_source"]}
    nutrients = None
    if any(row.get(k) is not None for k in NUTRIENTS):
        nutrients = {k: _num(row.get(k)) for k in NUTRIENTS}
    return {
        "id": row["id"],
        "status": row["status"],
        "local_date": row["local_date"],
        "before_g": _num(row["before_g"]),
        "before_at": _local(row["before_at"], tz),
        "after_g": _num(row.get("after_g")),
        "after_at": _local(row.get("after_at"), tz),
        "eaten_g": _num(row.get("eaten_g")),
        "eaten_basis": row.get("eaten_basis"),
        "food": food,
        "nutrients": nutrients,
        "deadline_at": _local(row["deadline_at"], tz),
    }


def totals(records):
    """Sum of complete, tagged records with eaten_g. NULL nutrients are not 0 (food.md 4.6)."""
    counted = [r for r in records if r["status"] == "complete"
               and r["food"] is not None and r["eaten_g"] is not None]
    out = {"counted": len(counted), "partial": False}
    for k in NUTRIENTS:
        values = [(r["nutrients"] or {}).get(k) for r in counted]
        if any(v is None for v in values):
            out["partial"] = True
        out[k] = round(sum(v for v in values if v is not None), 1)
    return out


def create_food_router(*, db_request, current_user, latest_reading, webapp_origin,
                       tz, params=None, clock=time.time):
    """latest_reading(device_id) -> the live.py entry (weight_g, stable, binding_version,
    received_at, kind) or None. clock must be the same clock live.py stamps received_at with."""
    p = params or load_params()
    router = APIRouter(prefix="/app/api/food")

    def uid_of(request, write=False):
        user = current_user(request)  # 401 when not logged in
        if write and request.headers.getlist("origin") != [webapp_origin]:
            raise HTTPException(403, "INVALID_ORIGIN")
        return str(UUID(user["uid"]))

    def rpc(name, payload):
        result = db_request("POST", f"rpc/{name}", payload=payload)
        if not isinstance(result, dict):
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
        code = result.get("error")
        if code:
            status = RPC_ERRORS.get(code)
            if not status:
                raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
            raise HTTPException(status, "VALIDATION_ERROR" if code == "INVALID_REQUEST" else code)
        return result

    def capture(uid):
        """food.md section 3. Returns (weight_g, session_version)."""
        snap = db_request("POST", "rpc/h4_status", payload={
            "p_uid": uid, "p_did": None, "p_device_id": DEVICE_ID})
        if not isinstance(snap, dict):
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
        if snap.get("error") == "NOT_A_MEMBER" or (not snap.get("error") and not snap.get("is_mine")):
            raise HTTPException(409, "NOT_SCALE_OWNER")                       # 1
        if snap.get("error") or not isinstance(snap.get("version"), int):
            raise HTTPException(503, "TEMPORARILY_UNAVAILABLE")
        r = latest_reading(DEVICE_ID)
        if not r or r.get("kind") != "food" or clock() - r["received_at"] > p["FOOD_READING_MAX_AGE_S"]:
            raise HTTPException(503, "SCALE_OFFLINE")                          # 2
        if not r.get("stable") or r.get("weight_g") is None:
            raise HTTPException(409, "NOT_STABLE")                             # 3
        if r.get("binding_version") != snap["version"]:
            raise HTTPException(409, "NOT_STABLE")                             # 4 (switched, no new reading yet)
        if r["weight_g"] < p["FOOD_EMPTY_G"]:
            raise HTTPException(422, "SCALE_EMPTY")                            # 5
        return round(float(r["weight_g"]), 1), snap["version"]

    def replayed(column, request_id, uid, record_id=None):
        """A retry returns the original result, even if the scale changed since (food.md 4).
        The RPC checks the same again inside its transaction."""
        rows = db_request("GET", "food_records", {
            "select": "*", column: f"eq.{request_id}", "limit": "1"}) or []
        if not rows:
            return None
        row = rows[0]
        if row["user_id"] != uid or (record_id and row["id"] != str(record_id)):
            raise HTTPException(409, "REQUEST_CONFLICT")
        return present(row, tz)

    @router.post("/records", status_code=201)
    def record_before(data: RequestInput, request: Request):
        uid = uid_of(request, write=True)
        if (old := replayed("before_request_id", data.request_id, uid)):
            return old
        weight, version = capture(uid)
        result = rpc("food_before", {
            "p_uid": uid, "p_request_id": str(data.request_id), "p_session_version": version,
            "p_before_g": weight, "p_deadline_local": p["FOOD_AFTER_DEADLINE_LOCAL"]})
        return present(result["record"], tz)

    @router.post("/records/{record_id}/after")
    def record_after(record_id: UUID, data: RequestInput, request: Request):
        uid = uid_of(request, write=True)
        if (old := replayed("after_request_id", data.request_id, uid, record_id)):
            return old
        weight, version = capture(uid)
        result = rpc("food_after", {
            "p_uid": uid, "p_record_id": str(record_id), "p_request_id": str(data.request_id),
            "p_session_version": version, "p_after_g": weight})
        return present(result["record"], tz)

    @router.delete("/records/{record_id}")
    def record_cancel(record_id: UUID, request: Request):
        uid = uid_of(request, write=True)
        result = rpc("food_cancel", {"p_uid": uid, "p_record_id": str(record_id)})
        return present(result["record"], tz)

    @router.get("/records/{record_id}")
    def record_get(record_id: UUID, request: Request):
        uid = uid_of(request)
        rpc("food_expire", {"p_uid": uid})
        rows = db_request("GET", "food_records", {
            "select": "*", "id": f"eq.{record_id}", "user_id": f"eq.{uid}", "limit": "1"}) or []
        if not rows:
            raise HTTPException(404, "NOT_FOUND")
        return present(rows[0], tz)

    @router.get("/today")
    def today(request: Request):
        uid = uid_of(request)
        rpc("food_expire", {"p_uid": uid})
        day = datetime.fromtimestamp(clock(), tz).date()
        since = day - timedelta(days=p["FOOD_PENDING_DAYS"] - 1)
        rows = db_request("GET", "food_records", {
            "select": "*",
            "user_id": f"eq.{uid}",
            "or": f"(local_date.eq.{day.isoformat()},"
                  f"and(status.in.(open,incomplete),local_date.gte.{since.isoformat()}))",
            "status": "neq.cancelled",
            "order": "before_at.asc",
        }) or []
        records = [present(r, tz) for r in rows]
        mine_today = [r for r in records if r["local_date"] == day.isoformat()]
        complete = [r for r in mine_today if r["status"] == "complete"]
        return {
            "date": day.isoformat(),
            "records": complete,
            "open": [r for r in records if r["status"] == "open"],
            "incomplete": [r for r in records if r["status"] == "incomplete"],
            "untagged": [r for r in mine_today if r["food"] is None],
            "totals": totals(complete),
        }

    return router
