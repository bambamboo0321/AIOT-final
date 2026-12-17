import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="SmartIntake API", version="0.2.0")

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SECRET_KEY"]
INTERNAL_KEY = os.environ["SMARTINTAKE_API_KEY"]

TZ = ZoneInfo("Asia/Taipei")
TEST_DISCORD_ID = "smartintake-n4-test"


def verify_internal_key(
    x_smartintake_internal_key: str | None = Header(default=None),
):
    if not x_smartintake_internal_key or not secrets.compare_digest(
        x_smartintake_internal_key, INTERNAL_KEY
    ):
        raise HTTPException(status_code=403, detail="Forbidden")


DB_CONNECT_ATTEMPTS = 2   # 1 retry, only when the request never reached Supabase
DB_RETRY_DELAY_S = 0.5
DB_TIMEOUT_S = 6          # per attempt; Supabase answers in <1 s normally. 2 IPs x 6 s + retry ~ old 20 s worst case


def db_request(method, table, params=None, payload=None, prefer=None):
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)

    headers = {
        "apikey": SUPABASE_KEY,
        "Accept": "application/json",
    }

    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"

    if prefer:
        headers["Prefer"] = prefer

    request = urllib.request.Request(
        url, data=body, headers=headers, method=method
    )

    # URLError (not HTTPError) means connect/send failed, so Supabase never saw the request:
    # safe to retry once even for writes. A read timeout (raw TimeoutError) is not retried,
    # because the write may already have happened. 12-17 22:58 outage: brief connect timeouts.
    for attempt in range(DB_CONNECT_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=DB_TIMEOUT_S) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            # Never log credentials, user data, or raw database errors.
            print(f"Database HTTP error: {exc.code}", flush=True)
            raise HTTPException(
                status_code=503, detail="Database operation failed"
            ) from None
        except urllib.error.URLError as exc:
            if attempt + 1 < DB_CONNECT_ATTEMPTS:
                print(f"Database connection error: URLError (retry {attempt + 1})", flush=True)
                time.sleep(DB_RETRY_DELAY_S)
                continue
            print(f"Database connection error: {type(exc).__name__}", flush=True)
            raise HTTPException(
                status_code=503, detail="Database unavailable"
            ) from None
        except (TimeoutError, ValueError) as exc:
            print(f"Database connection error: {type(exc).__name__}", flush=True)
            raise HTTPException(
                status_code=503, detail="Database unavailable"
            ) from None


def get_test_user():
    users = db_request(
        "GET",
        "app_users",
        {
            "select": "id",
            "discord_user_id": f"eq.{TEST_DISCORD_ID}",
            "limit": "1",
        },
    )
    if not users:
        raise HTTPException(
            status_code=404,
            detail="Test user not initialized",
        )
    return users[0]["id"]


class WaterInput(BaseModel):
    amount_ml: Decimal = Field(gt=0, le=3000)
    source: str = Field(pattern="^(manual|sensor)$")


@app.get("/health")
def health():
    return {"status": "ok", "service": "smartintake-api"}


@app.get("/internal/db-check", dependencies=[Depends(verify_internal_key)])
def database_check():
    db_request("GET", "app_users", {"select": "id", "limit": "1"})
    return {"status": "ok", "database": "supabase", "table": "app_users"}


@app.post("/internal/test-user/setup",
          dependencies=[Depends(verify_internal_key)])
def setup_test_user():
    existing = db_request(
        "GET",
        "app_users",
        {
            "select": "id",
            "discord_user_id": f"eq.{TEST_DISCORD_ID}",
            "limit": "1",
        },
    )
    if existing:
        return {"status": "ok", "created": False}

    rows = db_request(
        "POST",
        "app_users",
        payload={
            "discord_user_id": TEST_DISCORD_ID,
            "display_name": "SmartIntake N4 Test",
        },
        prefer="return=representation",
    )
    if not isinstance(rows, list) or len(rows) != 1:
        raise HTTPException(status_code=503, detail="Invalid database response")

    return {"status": "ok", "created": True}


@app.post("/internal/water-records",
          dependencies=[Depends(verify_internal_key)],
          status_code=201)
def create_water_record(data: WaterInput):
    user_id = get_test_user()

    # Manual input is immediately confirmed.
    # Sensor events require a separate confirmation.
    status = "confirmed" if data.source == "manual" else "pending"

    rows = db_request(
        "POST",
        "water_records",
        payload={
            "user_id": user_id,
            "amount_ml": str(data.amount_ml),
            "source": data.source,
            "status": status,
        },
        prefer="return=representation",
    )
    if not isinstance(rows, list) or len(rows) != 1:
        raise HTTPException(status_code=503, detail="Invalid database response")

    record = rows[0]
    return {
        "id": record["id"],
        "amount_ml": record["amount_ml"],
        "source": record["source"],
        "status": record["status"],
    }


@app.patch("/internal/water-records/{record_id}/confirm",
           dependencies=[Depends(verify_internal_key)])
def confirm_water_record(record_id: UUID):
    user_id = get_test_user()

    rows = db_request(
        "PATCH",
        "water_records",
        params={
            "id": f"eq.{record_id}",
            "user_id": f"eq.{user_id}",
            "status": "eq.pending",
            "select": "id,amount_ml,status",
        },
        payload={"status": "confirmed"},
        prefer="return=representation",
    )

    if not rows:
        raise HTTPException(
            status_code=404,
            detail="Pending record not found",
        )
    return rows[0]


@app.get("/internal/water/today",
         dependencies=[Depends(verify_internal_key)])
def get_water_today():
    user_id = get_test_user()

    today = datetime.now(TZ).date()
    start = datetime.combine(today, datetime.min.time(), TZ)
    end = start + timedelta(days=1)

    records = db_request(
        "GET",
        "water_records",
        {
            "select": "amount_ml",
            "user_id": f"eq.{user_id}",
            "status": "eq.confirmed",
            "recorded_at": [
                f"gte.{start.isoformat()}",
                f"lt.{end.isoformat()}",
            ],
        },
    )

    goals = db_request(
        "GET",
        "daily_goals",
        {
            "select": "water_goal_ml",
            "user_id": f"eq.{user_id}",
            "goal_date": f"eq.{today.isoformat()}",
            "limit": "1",
        },
    )

    consumed = sum(
        (Decimal(str(r["amount_ml"])) for r in records),
        Decimal("0"),
    )
    goal = goals[0]["water_goal_ml"] if goals else 1500
    remaining = max(Decimal(goal) - consumed, Decimal("0"))

    return {
        "date": today.isoformat(),
        "timezone": "Asia/Taipei",
        "consumed_ml": float(consumed),
        "goal_ml": goal,
        "remaining_ml": float(remaining),
        "confirmed_records": len(records),
    }


# ==========================================================
# N5-1: Discord user-specific water APIs
# Only trusted internal services may call these endpoints.
# ==========================================================

class DiscordWaterInput(BaseModel):
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")
    display_name: str = Field(min_length=1, max_length=100)
    amount_ml: int = Field(ge=1, le=3000)


class DiscordUserInput(BaseModel):
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")
    display_name: str = Field(min_length=1, max_length=100)


def get_or_create_discord_user(discord_id, display_name):
    params = {
        "select": "id",
        "discord_user_id": f"eq.{discord_id}",
        "limit": "1",
    }

    users = db_request("GET", "app_users", params)
    if users:
        return users[0]["id"]

    rows = db_request(
        "POST",
        "app_users",
        payload={
            "discord_user_id": discord_id,
            "display_name": display_name,
        },
        prefer="return=representation",
    )

    if not isinstance(rows, list) or len(rows) != 1:
        raise HTTPException(
            status_code=503,
            detail="Unable to initialize user",
        )

    return rows[0]["id"]


def get_current_water_goal(user_id, today):
    """Most recent goal set on or before `today` (goals carry forward)."""
    goals = db_request(
        "GET",
        "daily_goals",
        {
            "select": "water_goal_ml,goal_date",
            "user_id": f"eq.{user_id}",
            "goal_date": f"lte.{today.isoformat()}",
            "order": "goal_date.desc",
            "limit": "1",
        },
    )
    return goals[0]["water_goal_ml"] if goals else 1500


def water_goal_info(user_id, today):
    """Goal for the Agent: value, and whether the user set it or it is the default."""
    goals = db_request(
        "GET",
        "daily_goals",
        {
            "select": "water_goal_ml,goal_date",
            "user_id": f"eq.{user_id}",
            "goal_date": f"lte.{today.isoformat()}",
            "order": "goal_date.desc",
            "limit": "1",
        },
    )
    if goals:
        return {
            "water_goal_ml": goals[0]["water_goal_ml"],
            "set_by_user": True,
            "since": goals[0]["goal_date"],
        }
    return {"water_goal_ml": 1500, "set_by_user": False, "since": None}


@app.post(
    "/internal/discord/water/add",
    dependencies=[Depends(verify_internal_key)],
    status_code=201,
)
def discord_water_add(data: DiscordWaterInput):
    user_id = get_or_create_discord_user(
        data.discord_user_id,
        data.display_name,
    )

    rows = db_request(
        "POST",
        "water_records",
        payload={
            "user_id": user_id,
            "amount_ml": data.amount_ml,
            "source": "manual",
            "status": "confirmed",
        },
        prefer="return=representation",
    )

    if not isinstance(rows, list) or len(rows) != 1:
        raise HTTPException(
            status_code=503,
            detail="Unable to save water record",
        )

    return {
        "status": "ok",
        "amount_ml": data.amount_ml,
        "record_id": rows[0]["id"],
    }


@app.post(
    "/internal/discord/water/today",
    dependencies=[Depends(verify_internal_key)],
)
def discord_water_today(data: DiscordUserInput):
    user_id = get_or_create_discord_user(
        data.discord_user_id,
        data.display_name,
    )

    today = datetime.now(TZ).date()
    start = datetime.combine(today, datetime.min.time(), TZ)
    end = start + timedelta(days=1)

    records = db_request(
        "GET",
        "water_records",
        {
            "select": "amount_ml",
            "user_id": f"eq.{user_id}",
            "status": "eq.confirmed",
            "recorded_at": [
                f"gte.{start.isoformat()}",
                f"lt.{end.isoformat()}",
            ],
        },
    )

    consumed = sum(
        (Decimal(str(r["amount_ml"])) for r in records),
        Decimal("0"),
    )
    goal = get_current_water_goal(user_id, today)

    return {
        "status": "ok",
        "date": today.isoformat(),
        "consumed_ml": float(consumed),
        "goal_ml": goal,
        "remaining_ml": float(
            max(Decimal(goal) - consumed, Decimal("0"))
        ),
    }


# ==========================================================
# H2-4: Authenticated water sensor ingestion (prototype)
# Fixed device: water_scale_01
# ==========================================================

SENSOR_KEY = os.environ["SMARTINTAKE_SENSOR_KEY"]


class WaterSensorEvent(BaseModel):
    event_id: UUID
    weight_before_g: Decimal = Field(ge=0, le=10000)
    weight_after_g: Decimal = Field(ge=0, le=10000)


def verify_sensor_key(
    x_smartintake_sensor_key: str | None = Header(default=None),
):
    if (
        not x_smartintake_sensor_key
        or not secrets.compare_digest(
            x_smartintake_sensor_key, SENSOR_KEY
        )
    ):
        raise HTTPException(status_code=403, detail="Forbidden")


@app.post(
    "/internal/sensor/water-event",
    dependencies=[Depends(verify_sensor_key)],
    status_code=201,
)
def ingest_water_sensor_event(data: WaterSensorEvent):
    amount = (
        data.weight_before_g - data.weight_after_g
    ).quantize(Decimal("0.01"))

    if amount < Decimal("10") or amount > Decimal("500"):
        raise HTTPException(
            status_code=422,
            detail="Water change outside allowed range",
        )

    devices = db_request(
        "GET",
        "devices",
        {
            "select": "id,current_user_id",
            "device_name": "eq.water_scale_01",
            "device_type": "eq.water_scale",
            "limit": "1",
        },
    )

    if not devices or not devices[0]["current_user_id"]:
        raise HTTPException(
            status_code=409,
            detail="Water scale has no bound user",
        )

    device = devices[0]

    def find_existing():
        rows = db_request(
            "GET",
            "water_records",
            {
                "select": (
                    "id,device_id,amount_ml,status,"
                    "weight_before_g,weight_after_g"
                ),
                "sensor_event_id": f"eq.{data.event_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def replay_result(record):
        if (
            record["device_id"] != device["id"]
            or Decimal(str(record["amount_ml"])) != amount
            or Decimal(str(record["weight_before_g"]))
                != data.weight_before_g
            or Decimal(str(record["weight_after_g"]))
                != data.weight_after_g
        ):
            raise HTTPException(
                status_code=409,
                detail="Event ID reused with different data",
            )

        return {
            "event_id": str(data.event_id),
            "record_id": record["id"],
            "status": record["status"],
            "amount_ml": float(amount),
            "created": False,
        }

    existing = find_existing()
    if existing:
        return replay_result(existing)

    try:
        rows = db_request(
            "POST",
            "water_records",
            payload={
                "user_id": device["current_user_id"],
                "device_id": device["id"],
                "sensor_event_id": str(data.event_id),
                "source": "sensor",
                "status": "pending",
                "amount_ml": str(amount),
                "weight_before_g": str(data.weight_before_g),
                "weight_after_g": str(data.weight_after_g),
            },
            prefer="return=representation",
        )
    except HTTPException:
        # A simultaneous retry may have won the unique-index race.
        existing = find_existing()
        if existing:
            return replay_result(existing)
        raise

    if not isinstance(rows, list) or len(rows) != 1:
        raise HTTPException(
            status_code=503,
            detail="Invalid database response",
        )

    return {
        "event_id": str(data.event_id),
        "record_id": rows[0]["id"],
        "status": "pending",
        "amount_ml": float(amount),
        "created": True,
    }


# ==========================================================
# H2-5: Discord sensor pending / confirm / reject
# ==========================================================

from typing import Literal


class WaterDecisionInput(BaseModel):
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")
    record_id: UUID
    action: Literal["confirm", "reject"]


def find_discord_user_id(discord_id):
    rows = db_request(
        "GET",
        "app_users",
        {
            "select": "id",
            "discord_user_id": f"eq.{discord_id}",
            "limit": "1",
        },
    )
    return rows[0]["id"] if rows else None


@app.post(
    "/internal/discord/water/pending",
    dependencies=[Depends(verify_internal_key)],
)
def discord_water_pending(data: DiscordUserInput):
    user_id = find_discord_user_id(data.discord_user_id)

    if user_id is None:
        return {"status": "ok", "records": []}

    records = db_request(
        "GET",
        "water_records",
        {
            "select": "id,amount_ml,created_at",
            "user_id": f"eq.{user_id}",
            "source": "eq.sensor",
            "status": "eq.pending",
            "order": "created_at.asc",
            "limit": "1",
        },
    )

    return {"status": "ok", "records": records}


@app.post(
    "/internal/discord/water/resolve",
    dependencies=[Depends(verify_internal_key)],
)
def discord_water_resolve(data: WaterDecisionInput):
    user_id = find_discord_user_id(data.discord_user_id)

    if user_id is None:
        raise HTTPException(404, "User not found")

    def find_owned_record():
        rows = db_request(
            "GET",
            "water_records",
            {
                "select": "id,amount_ml,status",
                "id": f"eq.{data.record_id}",
                "user_id": f"eq.{user_id}",
                "source": "eq.sensor",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    record = find_owned_record()

    if record is None:
        raise HTTPException(404, "Record not found")

    target_status = (
        "confirmed"
        if data.action == "confirm"
        else "rejected"
    )

    if record["status"] == target_status:
        return {
            "status": target_status,
            "amount_ml": record["amount_ml"],
            "already_processed": True,
        }

    if record["status"] != "pending":
        raise HTTPException(
            409, "Record was already resolved differently"
        )

    rows = db_request(
        "PATCH",
        "water_records",
        {
            "id": f"eq.{data.record_id}",
            "user_id": f"eq.{user_id}",
            "source": "eq.sensor",
            "status": "eq.pending",
            "select": "id,amount_ml,status",
        },
        payload={"status": target_status},
        prefer="return=representation",
    )

    if rows:
        return {
            "status": rows[0]["status"],
            "amount_ml": rows[0]["amount_ml"],
            "already_processed": False,
        }

    # Another request may have changed the status first.
    latest = find_owned_record()

    if latest and latest["status"] == target_status:
        return {
            "status": target_status,
            "amount_ml": latest["amount_ml"],
            "already_processed": True,
        }

    raise HTTPException(
        409, "Record was already resolved differently"
    )


# ==========================================================
# H2-6: Sensor event plus verified notification recipient
# ==========================================================

@app.post(
    "/internal/sensor/water-event-for-discord",
    dependencies=[Depends(verify_sensor_key)],
    status_code=201,
)
def ingest_water_event_for_discord(data: WaterSensorEvent):
    result = ingest_water_sensor_event(data)

    records = db_request(
        "GET",
        "water_records",
        {
            "select": "user_id",
            "id": f"eq.{result['record_id']}",
            "limit": "1",
        },
    )

    if not records:
        raise HTTPException(503, "Sensor record unavailable")

    users = db_request(
        "GET",
        "app_users",
        {
            "select": "discord_user_id",
            "id": f"eq.{records[0]['user_id']}",
            "limit": "1",
        },
    )

    discord_id = (
        users[0].get("discord_user_id")
        if users else None
    )

    if not (
        isinstance(discord_id, str)
        and discord_id.isdigit()
        and 17 <= len(discord_id) <= 20
    ):
        raise HTTPException(
            409, "Device user has no Discord binding"
        )

    return {
        **result,
        "recipient_discord_id": discord_id,
    }


# ==========================================================
# P1-3: Read-only water statistics for Discord / n8n
# ==========================================================

from datetime import datetime as _DT
from datetime import timedelta as _TD
from datetime import time as _Time
from datetime import timezone as _TZ
from decimal import Decimal as _Decimal
from zoneinfo import ZoneInfo as _ZoneInfo

@app.post(
    "/internal/discord/water/statistics",
    dependencies=[Depends(verify_internal_key)],
)
def discord_water_statistics(data: DiscordUserInput):
    user_id = find_discord_user_id(data.discord_user_id)

    if not user_id:
        raise HTTPException(404, "User not found")

    tz = _ZoneInfo("Asia/Taipei")
    today = _DT.now(tz).date()

    start = _DT.combine(
        today - _TD(days=29), _Time.min, tzinfo=tz
    )
    end = _DT.combine(
        today + _TD(days=1), _Time.min, tzinfo=tz
    )

    def utc_text(value):
        return value.astimezone(_TZ.utc).isoformat()

    rows = db_request(
        "GET",
        "water_records",
        {
            "select": "amount_ml,created_at,source",
            "user_id": f"eq.{user_id}",
            "status": "eq.confirmed",
            "created_at": (
                f"gte.{utc_text(start)}"
            ),
            "and": (
                f"(created_at.lt.{utc_text(end)})"
            ),
            "order": "created_at.asc",
            "limit": "501",
        },
    )

    if len(rows) >= 501:
        raise HTTPException(
            503,
            "Too many records for prototype statistics",
        )

    daily = {}
    sources = {}

    total = _Decimal("0")

    for row in rows:
        timestamp = _DT.fromisoformat(
            row["created_at"].replace("Z", "+00:00")
        ).astimezone(tz)

        day = timestamp.date().isoformat()
        source = row.get("source") or "unknown"
        amount = _Decimal(str(row["amount_ml"]))

        total += amount

        if day not in daily:
            daily[day] = {
                "date": day,
                "events": 0,
                "total_ml": _Decimal("0"),
            }

        daily[day]["events"] += 1
        daily[day]["total_ml"] += amount

        if source not in sources:
            sources[source] = {
                "events": 0,
                "total_ml": _Decimal("0"),
            }

        sources[source]["events"] += 1
        sources[source]["total_ml"] += amount

    def as_number(value):
        return float(round(value, 2))

    days = [
        {
            "date": item["date"],
            "events": item["events"],
            "total_ml": as_number(item["total_ml"]),
        }
        for item in daily.values()
    ]

    days.sort(key=lambda x: x["date"], reverse=True)

    return {
        "status": "ok",
        "period_days": 30,
        "timezone": "Asia/Taipei",
        "summary": {
            "confirmed_events": len(rows),
            "days_with_records": len(days),
            "total_ml": as_number(total),
        },
        "by_source": {
            source: {
                "events": item["events"],
                "total_ml": as_number(item["total_ml"]),
            }
            for source, item in sources.items()
        },
        "daily": days,
        # Personal goal for "did I drink enough" questions (Web App 2026-12-15).
        "goal": water_goal_info(user_id, today),
    }


# --- Web App (/app/api/*) --------------------------------------------------
# Mounted only when the WEBAPP_* / DISCORD_CLIENT_* variables are set, so the
# existing internal routes keep working unchanged without them.
from webapp import create_router, mount_static, webapp_enabled

if webapp_enabled():
    _webapp_router = create_router(
        get_or_create_discord_user=get_or_create_discord_user,
        db_request=db_request,
        get_current_water_goal=get_current_water_goal,
        water_pending=discord_water_pending,
        water_resolve=discord_water_resolve,
        DiscordUserInput=DiscordUserInput,
        WaterDecisionInput=WaterDecisionInput,
        tz=TZ,
    )
    app.include_router(_webapp_router)
    print("Web App routes enabled: /app/api/*", flush=True)

    # H4 shared scale binding (contracts/h4-scales.md). Opt-in: only after the
    # 20261216_h4_sessions migration has been applied (deploy/h4/README.md B2).
    _h4_status = None
    if os.environ.get("H4_ENABLED", "").lower() == "true":
        from uuid import UUID as _UUID
        from h4_rpc import create_router as create_h4_router
        from h4_notify import notify_routes as create_h4_notify_router
        app.include_router(create_h4_router(
            db_request,
            session_secret=os.environ["WEBAPP_SESSION_SECRET"],
            receiver_key=INTERNAL_KEY,
            sensor_key=SENSOR_KEY,
            webapp_origin=os.environ["WEBAPP_ORIGIN"],
        ))
        app.include_router(create_h4_notify_router(
            lambda fn, payload: db_request("POST", f"rpc/{fn}", payload=payload),
            receiver_key=INTERNAL_KEY,
        ))

        def _h4_status(uid, device_id):
            result = db_request("POST", "rpc/h4_status", payload={
                "p_uid": str(_UUID(uid)), "p_did": None, "p_device_id": device_id,
            })
            if not isinstance(result, dict) or result.get("error"):
                raise ValueError("h4_status unavailable")
            return result

        print("H4 scale routes enabled: /app/api/scales/{status,switch}, /internal/sensor/*", flush=True)
    else:
        print("H4 scale routes disabled (H4_ENABLED not true)", flush=True)

    # Live scale readings (display only), contracts/scale-live.md
    from live import create_live_routers
    _live_internal, _live_public = create_live_routers(
        verify_sensor_key=verify_sensor_key,
        current_user=_webapp_router.current_user,
        db_request=db_request,
        h4_status=_h4_status,
    )
    app.include_router(_live_internal)
    app.include_router(_live_public)

    # Food records (contracts/food.md). Opt-in: needs H4 and the 20261217_food_* migrations.
    if _h4_status and os.environ.get("FOOD_ENABLED", "").lower() == "true":
        from food import create_food_router
        app.include_router(create_food_router(
            db_request=db_request,
            current_user=_webapp_router.current_user,
            latest_reading=_live_internal.latest,
            webapp_origin=os.environ["WEBAPP_ORIGIN"],
            tz=TZ,
        ))
        print("Food routes enabled: /app/api/food/*", flush=True)
    else:
        print("Food routes disabled (needs H4_ENABLED and FOOD_ENABLED)", flush=True)
    if os.environ.get("WEBAPP_STATIC_DIR"):
        mount_static(app, os.environ["WEBAPP_STATIC_DIR"])
else:
    print("Web App routes disabled (WEBAPP_* env not set)", flush=True)
