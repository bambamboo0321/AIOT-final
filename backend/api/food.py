"""Food records for the Web App (/app/api/food/*), contracts/food.md v0.2.

Stage 1: before / after (scale), read one, today, cancel, overdue -> incomplete.
Stage 2: search, tagging (PUT/DELETE .../food), AI estimate, container types, complete-manually.

  Browser --POST /app/api/food/records (session cookie, request_id only)--> here
  here: H4 binding (rpc/h4_status) + latest live reading (live.py memory) -> capture
  here --rpc/food_before|food_after--> Supabase (re-checks the binding in one transaction)

The browser never sends a user id, a weight or nutrients (food.md section 4).
"""

import math
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

try:  # run from backend/api (the container) or from the repo root (tests)
    from nutrition_estimate import (DEFAULT_MODEL, ENERGY_MAX, MACRO_MAX, PROMPT_VERSION,
                                    EstimateRejected, estimate_per_100g, normalize_name)
except ImportError:
    from backend.api.nutrition_estimate import (DEFAULT_MODEL, ENERGY_MAX, MACRO_MAX, PROMPT_VERSION,
                                                EstimateRejected, estimate_per_100g, normalize_name)
try:
    import food_photo
except ImportError:
    from backend.api import food_photo

DEVICE_ID = "food_scale_01"

# food.md section 9. Untested defaults, adjustable (Illustrative).
DEFAULTS = {
    "FOOD_READING_MAX_AGE_S": 2.0,
    "FOOD_EMPTY_G": 5.0,
    "FOOD_AFTER_DEADLINE_LOCAL": "04:00",
    "FOOD_PENDING_DAYS": 7,     # how far back GET /today lists incomplete records
    "FOOD_MAX_EATEN_G": 5000.0,  # manual eaten_g upper bound (same as nutrition_estimate.GRAMS_MAX)
    # food.md 4.4b photo candidates; model and prompt are settings so a model swap needs no code change
    "FOOD_PHOTO_MODEL": "qwen/qwen3.8-27b",
    "FOOD_PHOTO_EFFORT": "none",
    "FOOD_PHOTO_PROMPT_VERSION": "photo-v2",
    "FOOD_PHOTO_MAX_BYTES": 4 * 1024 * 1024,
    "FOOD_PHOTO_RATE_PER_MIN": 6,
    "FOOD_ESTIMATE_RATE_PER_MIN": 6,   # /ai-estimate calls that reach Groq (cache hits are free)
}

# RPC error code -> HTTP status (food.md section 8)
RPC_ERRORS = {
    "NOT_FOUND": 404,
    "NOT_SCALE_OWNER": 409,
    "NOT_STABLE": 409,
    "INVALID_STATE": 409,
    "REQUEST_CONFLICT": 409,
    "AFTER_GT_BEFORE": 422,
    "NEGATIVE_AMOUNT": 422,
    "FOOD_NOT_FOUND": 422,
    "INVALID_REQUEST": 422,
}
SOURCE_LABEL = "衛福部食品營養成分資料庫"
STATE_LABEL = {"raw": "生", "cooked": "熟", "dried": "乾燥"}
CATALOG_COLUMNS = ("id,name_zh,category,kcal_per_100g,kcal_adjusted_per_100g,protein_g_per_100g,"
                   "fat_g_per_100g,carb_g_per_100g,reference_serving_g,quality_flags")
NUTRIENTS = ("kcal", "kcal_raw", "protein_g", "fat_g", "carb_g")


class RequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class Per100(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    kcal: float = Field(ge=0, le=ENERGY_MAX)
    protein_g: float = Field(ge=0, le=MACRO_MAX)
    fat_g: float = Field(ge=0, le=MACRO_MAX)
    carb_g: float = Field(ge=0, le=MACRO_MAX)


class TagInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    food_id: Optional[UUID] = None
    ai_estimate_id: Optional[str] = Field(None, max_length=200)
    name: Optional[str] = Field(None, max_length=100)
    per_100g: Optional[Per100] = None


class EstimateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=100)
    state: Literal["raw", "cooked", "dried", "na"]


class CompleteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    method: Literal["container_type", "container_weight", "ignore_container", "eaten_g"]
    value: Any = None


def load_params(env=os.environ):
    p = {}
    for key, default in DEFAULTS.items():
        raw = env.get(key)
        p[key] = default if raw in (None, "") else type(default)(raw)
    hh, mm = p["FOOD_AFTER_DEADLINE_LOCAL"].split(":")
    if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
        raise ValueError("FOOD_AFTER_DEADLINE_LOCAL must be HH:MM")
    if p["FOOD_PHOTO_PROMPT_VERSION"] not in food_photo.PROMPTS:
        raise ValueError("FOOD_PHOTO_PROMPT_VERSION is unknown")
    if p["FOOD_PHOTO_MAX_BYTES"] < 1 or p["FOOD_PHOTO_RATE_PER_MIN"] < 1 \
            or p["FOOD_ESTIMATE_RATE_PER_MIN"] < 1:
        raise ValueError("Invalid FOOD_PHOTO_* parameter")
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


def estimate_view(row):
    per = row["per_100g"]
    return {"estimate_id": row["cache_key"], "name": row["name"],
            "per_100g": {"kcal": per["energy_kcal"], "protein_g": per["protein_g"],
                         "fat_g": per["fat_g"], "carb_g": per["carbohydrate_g"]},
            "confidence": row["confidence"], "needs_review": row["confidence"] != "high",
            "model": row["model"], "prompt_version": row["prompt_version"]}


def _reject(reason):
    return JSONResponse({"detail": "ESTIMATE_REJECTED", "reason": reason}, status_code=422)


def create_food_router(*, db_request, current_user, latest_reading, webapp_origin,
                       tz, params=None, clock=time.time, groq_api_key=None,
                       estimate_transport=None, estimate_model=DEFAULT_MODEL, photo_transport=None):
    """latest_reading(device_id) -> the live.py entry (weight_g, stable, binding_version,
    received_at, kind) or None. clock must be the same clock live.py stamps received_at with.
    groq_api_key defaults to $GROQ_API_KEY; estimate_transport replaces the Groq call (tests)."""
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

    def require_open(record_id, uid):
        """404 / 409 INVALID_STATE for a record that cannot take an after weight."""
        rpc("food_expire", {"p_uid": uid})  # overdue records leave "open" here
        rows = db_request("GET", "food_records", {
            "select": "*", "id": f"eq.{record_id}", "user_id": f"eq.{uid}", "limit": "1"}) or []
        if not rows:
            raise HTTPException(404, "NOT_FOUND")
        if rows[0]["status"] != "open":
            raise HTTPException(409, "INVALID_STATE")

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
        require_open(record_id, uid)  # before the scale (food.md 4.2); the RPC checks again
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

    # ------------------------------------------------------------ stage 2
    def get_estimate(key):
        rows = db_request("GET", "food_ai_estimates", {
            "select": "*", "cache_key": f"eq.{key}", "limit": "1"}) or []
        return rows[0] if rows else None

    def bad_request():
        return HTTPException(422, "VALIDATION_ERROR")

    @router.get("/search")
    def search(request: Request, q: str = "", limit: str = "20"):
        uid_of(request)
        term = q.strip()
        if not 1 <= len(term) <= 50 or not limit.isdigit() or not 1 <= int(limit) <= 50:
            raise bad_request()
        safe = "".join(ch for ch in term if ch not in '"\\*%_' and ch.isprintable())
        if not safe.strip():
            raise bad_request()
        pattern = f'"*{safe}*"'
        rows = db_request("GET", "food_catalog", {
            "select": CATALOG_COLUMNS + ",common_names",
            "or": f"(name_zh.ilike.{pattern},common_names.ilike.{pattern})",
            "order": "name_zh.asc", "limit": "100"}) or []
        # PostgREST can only sort by column: put exact and prefix matches first here.
        rows.sort(key=lambda r: (r["name_zh"] != safe, not r["name_zh"].startswith(safe),
                                 len(r["name_zh"]), r["name_zh"]))
        return [{
            "food_id": r["id"], "name": r["name_zh"], "category": r.get("category"),
            "per_100g": {
                "kcal": _num(r["kcal_adjusted_per_100g"] if r.get("kcal_adjusted_per_100g") is not None
                             else r.get("kcal_per_100g")),
                "kcal_raw": _num(r.get("kcal_per_100g")),
                "protein_g": _num(r.get("protein_g_per_100g")),
                "fat_g": _num(r.get("fat_g_per_100g")),
                "carb_g": _num(r.get("carb_g_per_100g"))},
            "reference_serving_g": _num(r.get("reference_serving_g")),
            "quality_flags": r.get("quality_flags") or [],
            "source": SOURCE_LABEL,
        } for r in rows[:int(limit)]]

    estimate_hits = defaultdict(deque)  # uid -> Groq calls in the last minute (per process)

    def take_slot(hits_by_uid, uid, limit):
        """Sliding one-minute window per user; 429 RATE_LIMITED when the user is over the limit."""
        now = clock()
        hits = hits_by_uid[uid]
        while hits and now - hits[0] >= 60:
            hits.popleft()
        if len(hits) >= limit:
            raise HTTPException(429, "RATE_LIMITED")
        hits.append(now)

    @router.post("/ai-estimate")
    def ai_estimate(data: EstimateInput, request: Request):
        uid = uid_of(request, write=True)
        label = STATE_LABEL.get(data.state)
        composed = data.name.strip() + (f"（{label}）" if label else "")
        try:
            key = f"{PROMPT_VERSION}:{estimate_model}:{normalize_name(composed)}"
        except EstimateRejected as exc:
            return _reject(exc.reason)
        row = get_estimate(key)
        if row is None:
            api_key = groq_api_key or os.environ.get("GROQ_API_KEY")
            if not api_key and estimate_transport is None:
                raise HTTPException(503, "ESTIMATE_UNAVAILABLE")
            take_slot(estimate_hits, uid, p["FOOD_ESTIMATE_RATE_PER_MIN"])
            try:
                est = estimate_per_100g(composed, api_key=api_key, model=estimate_model,
                                        transport=estimate_transport)
            except EstimateRejected as exc:
                if exc.reason.startswith("UPSTREAM_") or exc.reason == "NO_API_KEY":
                    raise HTTPException(503, "ESTIMATE_UNAVAILABLE") from None
                return _reject(exc.reason)
            row = rpc("food_ai_estimate_save", {
                "p_uid": uid, "p_cache_key": f"{est.prompt_version}:{est.model}:{est.name}",
                "p_name": est.name, "p_per": est.per_100g, "p_confidence": est.confidence,
                "p_model": est.model, "p_prompt_version": est.prompt_version,
                "p_sha256": est.response_sha256, "p_estimated_at": est.estimated_at})["estimate"]
        return estimate_view(row)

    photo_hits = defaultdict(deque)  # uid -> request times in the last minute (per process)

    @router.post("/photo-candidates")
    async def photo_candidates(request: Request):
        uid = uid_of(request, write=True)
        take_slot(photo_hits, uid, p["FOOD_PHOTO_RATE_PER_MIN"])
        mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if mime not in food_photo.MIME_SIGNATURES:
            raise HTTPException(415, "PHOTO_UNSUPPORTED")
        limit = p["FOOD_PHOTO_MAX_BYTES"]
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise HTTPException(413, "PHOTO_TOO_LARGE")
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "PHOTO_TOO_LARGE")
            chunks.append(chunk)
        image = b"".join(chunks)
        if not image or not food_photo.MIME_SIGNATURES[mime](image):
            raise HTTPException(415, "PHOTO_UNSUPPORTED")
        api_key = groq_api_key or os.environ.get("GROQ_API_KEY")
        if not api_key and photo_transport is None:
            raise HTTPException(503, "ESTIMATE_UNAVAILABLE")
        try:
            is_food, candidates = await run_in_threadpool(
                food_photo.identify, image, mime, api_key=api_key,
                model=p["FOOD_PHOTO_MODEL"], effort=p["FOOD_PHOTO_EFFORT"],
                prompt_version=p["FOOD_PHOTO_PROMPT_VERSION"], transport=photo_transport)
        except food_photo.PhotoRejected as exc:
            if exc.reason.startswith("UPSTREAM_"):
                raise HTTPException(503, "ESTIMATE_UNAVAILABLE") from None
            return JSONResponse({"detail": "PHOTO_REJECTED", "reason": exc.reason}, status_code=422)
        return {"is_food": is_food, "candidates": candidates,
                "model": p["FOOD_PHOTO_MODEL"], "prompt_version": p["FOOD_PHOTO_PROMPT_VERSION"]}

    @router.get("/container-types")
    def container_types(request: Request):
        uid_of(request)
        rows = db_request("GET", "food_container_types", {
            "select": "id,name,ref_weight_g,source", "order": "name.asc"}) or []
        return [{"id": r["id"], "name": r["name"], "ref_weight_g": _num(r["ref_weight_g"]),
                 "source": r["source"]} for r in rows]

    def tag_args(data):
        """food.md 4.3. Returns the p_* arguments for food_tag; the stored estimate, not the
        browser, is the source of AI values."""
        only = lambda *names: all((getattr(data, n) is not None) == (n in names)
                                  for n in ("food_id", "ai_estimate_id", "name", "per_100g"))
        blank = {"p_food_id": None, "p_ai_key": None, "p_name": None,
                 "p_kcal": None, "p_protein_g": None, "p_fat_g": None, "p_carb_g": None}
        if only("food_id"):
            return {**blank, "p_source": "database", "p_food_id": str(data.food_id)}
        if only("ai_estimate_id") or (data.ai_estimate_id and only("ai_estimate_id", "name", "per_100g")):
            est = get_estimate(data.ai_estimate_id)
            if est is None:
                raise HTTPException(422, "FOOD_NOT_FOUND")
            view = estimate_view(est)["per_100g"]
            if data.name is None:                       # use the estimate as it is
                if est["confidence"] != "high":
                    raise HTTPException(409, "ESTIMATE_NEEDS_REVIEW")
                name, per, source = est["name"], view, "ai_estimate"
            else:                                       # confirmed or edited by the user
                per = data.per_100g.model_dump()
                same = all(math.isclose(per[k], view[k], abs_tol=1e-9) for k in view)
                name, source = data.name, "ai_estimate" if same else "manual"
            key = data.ai_estimate_id
        elif only("name", "per_100g"):
            name, per, source, key = data.name, data.per_100g.model_dump(), "manual", None
        else:
            raise bad_request()
        return {**blank, "p_source": source, "p_ai_key": key, "p_name": name,
                "p_kcal": per["kcal"], "p_protein_g": per["protein_g"],
                "p_fat_g": per["fat_g"], "p_carb_g": per["carb_g"]}

    @router.put("/records/{record_id}/food")
    def record_tag(record_id: UUID, data: TagInput, request: Request):
        uid = uid_of(request, write=True)
        result = rpc("food_tag", {"p_uid": uid, "p_record_id": str(record_id), **tag_args(data)})
        return present(result["record"], tz)

    @router.delete("/records/{record_id}/food")
    def record_untag(record_id: UUID, request: Request):
        uid = uid_of(request, write=True)
        result = rpc("food_untag", {"p_uid": uid, "p_record_id": str(record_id)})
        return present(result["record"], tz)

    @router.post("/records/{record_id}/complete-manually")
    def record_complete(record_id: UUID, data: CompleteInput, request: Request):
        uid = uid_of(request, write=True)
        container, value = None, None
        if data.method == "container_type":
            try:
                container = str(UUID(str(data.value)))
            except ValueError:
                raise bad_request() from None
        elif data.method == "ignore_container":
            if data.value is not None:
                raise bad_request()
        else:
            v = data.value
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise bad_request()
            limit = p["FOOD_MAX_EATEN_G"] if data.method == "eaten_g" else 20000
            if not 0 <= v <= limit:
                raise bad_request()
            value = float(v)
        if (old := replayed("after_request_id", data.request_id, uid, record_id)):
            return old
        result = rpc("food_complete_manually", {
            "p_uid": uid, "p_record_id": str(record_id), "p_request_id": str(data.request_id),
            "p_method": data.method, "p_container_type_id": container, "p_value": value})
        return present(result["record"], tz)

    return router
