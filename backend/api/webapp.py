"""SmartIntake Web App routes (/app/api/*).

Step W-1: Discord OAuth login + signed session cookie.

Identity rule (same as P1-7): every /app/api/* request gets the user from the
signed session cookie. The browser can never choose discord_user_id itself.

The router is only mounted when all WEBAPP_* / DISCORD_CLIENT_* variables are
set, so the production container keeps working unchanged until they are added.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pathlib import Path

REQUIRED_ENV = (
    "DISCORD_CLIENT_ID",
    "DISCORD_CLIENT_SECRET",
    "WEBAPP_SESSION_SECRET",
    "WEBAPP_BASE_URL",
)

DISCORD_API = "https://discord.com/api/v10"
DISCORD_AUTHORIZE = "https://discord.com/oauth2/authorize"
USER_AGENT = "SmartIntakeWebApp (https://github.com/bambamboo0321/AIOT-final, 1.0)"

SESSION_COOKIE = "si_session"
STATE_COOKIE = "si_oauth_state"
SESSION_MAX_AGE = 7 * 24 * 3600
STATE_MAX_AGE = 10 * 60
AUTH_PATH = "/app/api/auth"


def webapp_enabled():
    return all(os.environ.get(name) for name in REQUIRED_ENV)


# ---------------------------------------------------------------- session ---

def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_session(payload: dict, secret: str) -> str:
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64e(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_session(token: str | None, secret: str) -> dict | None:
    if not token or token.count(".") != 1:
        return None
    body, sig = token.split(".")
    expected = _b64e(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64d(body))
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < time.time():
        return None
    return payload


# ---------------------------------------------------------------- discord ---

def _discord_request(url, data=None, token=None):
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        # Never log codes, tokens or response bodies.
        print(f"Discord OAuth HTTP error: {exc.code}", flush=True)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"Discord OAuth error: {type(exc).__name__}", flush=True)
    return None


def _avatar_url(user):
    avatar = user.get("avatar")
    if not avatar:
        return None
    return f"https://cdn.discordapp.com/avatars/{user['id']}/{avatar}.png?size=128"


# ----------------------------------------------------------------- router ---

# Water goal suggestion: body weight (kg) x 30-35 ml, a common general estimate.
# Shown to users as a general estimate only; users can set their own goal.
GOAL_ML_PER_KG = (30, 35)
GOAL_MIN_ML, GOAL_MAX_ML = 500, 5000


def _round50(value):
    return int(round(value / 50.0) * 50)


def goal_suggestion(weight_kg):
    if not weight_kg:
        return None
    w = float(weight_kg)
    return {
        "min_ml": _round50(w * GOAL_ML_PER_KG[0]),
        "max_ml": _round50(w * GOAL_ML_PER_KG[1]),
        "basis": "體重(kg) × 30～35 ml（一般估算）",
    }


class AskInput(BaseModel):
    question: str = Field(min_length=1, max_length=300)


# AI ask rate limit (per user, in memory): protects the shared Groq quota.
AI_MIN_INTERVAL_S = 5
AI_WINDOW_S, AI_WINDOW_MAX = 600, 20
AI_TIMEOUT_S = 75
AI_FALLBACK = "目前無法取得 AI 飲水分析，請稍後再試。既有飲水紀錄不受影響。"


class ResolveInput(BaseModel):
    action: Literal["confirm", "reject"]


class ProfileInput(BaseModel):
    height_cm: Decimal | None = Field(default=None, gt=50, le=250)
    weight_kg: Decimal | None = Field(default=None, gt=20, le=300)
    water_goal_ml: int = Field(ge=GOAL_MIN_ML, le=GOAL_MAX_ML)


def create_router(
    *,
    get_or_create_discord_user,
    db_request,
    get_current_water_goal,
    water_pending,
    water_resolve,
    DiscordUserInput,
    WaterDecisionInput,
    tz,
):
    client_id = os.environ["DISCORD_CLIENT_ID"]
    client_secret = os.environ["DISCORD_CLIENT_SECRET"]
    session_secret = os.environ["WEBAPP_SESSION_SECRET"]
    base_url = os.environ["WEBAPP_BASE_URL"].rstrip("/")
    cookie_secure = os.environ.get("WEBAPP_COOKIE_SECURE", "true").lower() != "false"
    redirect_uri = f"{base_url}{AUTH_PATH}/callback"
    app_home = f"{base_url}/app/"

    if len(session_secret) < 32:
        raise RuntimeError("WEBAPP_SESSION_SECRET must be at least 32 characters")

    router = APIRouter(prefix="/app/api")

    def current_user(request: Request) -> dict:
        session = verify_session(request.cookies.get(SESSION_COOKIE), session_secret)
        if not session:
            raise HTTPException(status_code=401, detail="Not logged in")
        return session

    @router.get("/auth/login")
    def login():
        state = secrets.token_urlsafe(24)
        query = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "scope": "identify",
            "redirect_uri": redirect_uri,
            "state": state,
            "prompt": "none",
        })
        response = RedirectResponse(f"{DISCORD_AUTHORIZE}?{query}", status_code=302)
        response.set_cookie(
            STATE_COOKIE, state, max_age=STATE_MAX_AGE, path=AUTH_PATH,
            httponly=True, secure=cookie_secure, samesite="lax",
        )
        return response

    @router.get("/auth/callback")
    def callback(request: Request, code: str | None = None, state: str | None = None):
        failed = RedirectResponse(f"{app_home}?login_error=1", status_code=302)
        failed.delete_cookie(STATE_COOKIE, path=AUTH_PATH)

        expected = request.cookies.get(STATE_COOKIE)
        if not code or not state or not expected or not hmac.compare_digest(state, expected):
            return failed

        token = _discord_request(f"{DISCORD_API}/oauth2/token", data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        })
        access_token = (token or {}).get("access_token")
        if not access_token:
            return failed

        user = _discord_request(f"{DISCORD_API}/users/@me", token=access_token)
        discord_id = str((user or {}).get("id", ""))
        if not discord_id.isdigit() or not 17 <= len(discord_id) <= 20:
            return failed

        display_name = (user.get("global_name") or user.get("username") or "user")[:100]
        try:
            app_user_id = get_or_create_discord_user(discord_id, display_name)
        except HTTPException as exc:
            print(f"Web App login: user lookup failed ({exc.status_code})", flush=True)
            return failed

        session = sign_session({
            "uid": str(app_user_id),
            "did": discord_id,
            "name": display_name,
            "avatar": _avatar_url(user),
            "exp": int(time.time()) + SESSION_MAX_AGE,
        }, session_secret)

        response = RedirectResponse(app_home, status_code=302)
        response.delete_cookie(STATE_COOKIE, path=AUTH_PATH)
        response.set_cookie(
            SESSION_COOKIE, session, max_age=SESSION_MAX_AGE, path="/app",
            httponly=True, secure=cookie_secure, samesite="lax",
        )
        return response

    @router.post("/auth/logout")
    def logout():
        response = JSONResponse({"status": "ok"})
        response.delete_cookie(SESSION_COOKIE, path="/app")
        return response

    @router.get("/me")
    def me(request: Request):
        user = current_user(request)
        return {
            "discord_user_id": user["did"],
            "display_name": user["name"],
            "avatar_url": user.get("avatar"),
        }

    # ------------------------------------------------------------ water ---
    # Every route below takes the user from the session (current_user),
    # never from the request body or query string.

    @router.get("/water/today")
    def water_today(request: Request):
        user = current_user(request)
        today = datetime.now(tz).date()
        start = datetime.combine(today, datetime.min.time(), tz)
        end = start + timedelta(days=1)

        records = db_request("GET", "water_records", {
            "select": "id,amount_ml,source,recorded_at",
            "user_id": f"eq.{user['uid']}",
            "status": "eq.confirmed",
            "recorded_at": [f"gte.{start.isoformat()}", f"lt.{end.isoformat()}"],
            "order": "recorded_at.desc",
        }) or []

        consumed = sum((Decimal(str(r["amount_ml"])) for r in records), Decimal("0"))
        goal = get_current_water_goal(user["uid"], today)
        return {
            "date": today.isoformat(),
            "timezone": "Asia/Taipei",
            "consumed_ml": float(consumed),
            "goal_ml": goal,
            "remaining_ml": float(max(Decimal(goal) - consumed, Decimal("0"))),
            "records": [
                {
                    "id": r["id"],
                    "amount_ml": float(r["amount_ml"]),
                    "source": r["source"],
                    "recorded_at": r["recorded_at"],
                }
                for r in records
            ],
        }

    @router.get("/water/pending")
    def water_pending_route(request: Request):
        user = current_user(request)
        result = water_pending(DiscordUserInput(
            discord_user_id=user["did"], display_name=user["name"] or "user",
        ))
        records = result.get("records") or []
        return {
            "records": [
                {
                    "id": r["id"],
                    "amount_ml": float(r["amount_ml"]),
                    "created_at": r["created_at"],
                }
                for r in records
            ],
        }

    @router.post("/water/pending/{record_id}")
    def water_resolve_route(record_id: UUID, data: ResolveInput, request: Request):
        user = current_user(request)
        return water_resolve(WaterDecisionInput(
            discord_user_id=user["did"], record_id=record_id, action=data.action,
        ))

    # ---------------------------------------------------------- profile ---

    def load_profile(user):
        rows = db_request("GET", "app_users", {
            "select": "display_name,height_cm,weight_kg",
            "id": f"eq.{user['uid']}",
            "limit": "1",
        }) or []
        row = rows[0] if rows else {}
        today = datetime.now(tz).date()
        explicit = db_request("GET", "daily_goals", {
            "select": "goal_date",
            "user_id": f"eq.{user['uid']}",
            "goal_date": f"lte.{today.isoformat()}",
            "limit": "1",
        }) or []
        weight = row.get("weight_kg")
        return {
            "display_name": row.get("display_name") or user["name"],
            "height_cm": float(row["height_cm"]) if row.get("height_cm") is not None else None,
            "weight_kg": float(weight) if weight is not None else None,
            "water_goal_ml": get_current_water_goal(user["uid"], today),
            "goal_is_default": not explicit,
            "suggestion": goal_suggestion(weight),
        }

    @router.get("/profile")
    def profile(request: Request):
        return load_profile(current_user(request))

    @router.put("/profile")
    def update_profile(data: ProfileInput, request: Request):
        user = current_user(request)
        db_request(
            "PATCH", "app_users", {"id": f"eq.{user['uid']}"},
            payload={
                "height_cm": float(data.height_cm) if data.height_cm is not None else None,
                "weight_kg": float(data.weight_kg) if data.weight_kg is not None else None,
            },
            prefer="return=minimal",
        )
        # Goal takes effect from today and carries forward until changed.
        today = datetime.now(tz).date()
        db_request(
            "POST", "daily_goals", {"on_conflict": "user_id,goal_date"},
            payload={
                "user_id": user["uid"],
                "goal_date": today.isoformat(),
                "water_goal_ml": data.water_goal_ml,
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )
        return load_profile(user)

    # --------------------------------------------------------------- AI ---
    # Same P1-6 n8n Agent as Discord. discord_user_id comes from the session;
    # the Agent's tool uses it as a fixed parameter (never chosen by the LLM).
    ai_url = os.environ.get("N8N_AGENT_WEBHOOK_URL", "")
    ai_key = os.environ.get("SMARTINTAKE_AGENT_WEBHOOK_KEY", "")
    ai_history = {}

    def check_rate(uid):
        now = time.time()
        recent = [t for t in ai_history.get(uid, []) if now - t < AI_WINDOW_S]
        if recent and now - recent[-1] < AI_MIN_INTERVAL_S:
            raise HTTPException(429, "問得太快了，請等幾秒再問")
        if len(recent) >= AI_WINDOW_MAX:
            raise HTTPException(429, "短時間內問太多次了，請 10 分鐘後再試")
        recent.append(now)
        ai_history[uid] = recent

    @router.post("/ai/ask")
    def ai_ask(data: AskInput, request: Request):
        user = current_user(request)
        if not (ai_url and ai_key):
            raise HTTPException(503, "AI 功能尚未設定")
        question = data.question.strip()
        if not question:
            raise HTTPException(422, "請輸入問題")
        check_rate(user["uid"])

        payload = json.dumps({
            "discord_user_id": user["did"],
            "display_name": user["name"] or "user",
            "question": question,
        }).encode()
        req = urllib.request.Request(ai_url, data=payload, method="POST", headers={
            "Content-Type": "application/json",
            "X-SmartIntake-Agent-Key": ai_key,
        })
        try:
            with urllib.request.urlopen(req, timeout=AI_TIMEOUT_S) as response:
                result = json.load(response)
            answer = result.get("output") if isinstance(result, dict) else None
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("Missing AI output")
            return {"answer": answer.strip()[:1900], "ok": True}
        except urllib.error.HTTPError as exc:
            print(f"Web App AI request failed: HTTP {exc.code}", flush=True)
        except Exception as exc:  # timeout, network, bad JSON
            print(f"Web App AI request failed: {type(exc).__name__}", flush=True)
        return {"answer": AI_FALLBACK, "ok": False}

    router.current_user = current_user
    return router


# ------------------------------------------------------------ static SPA ---

def mount_static(app, static_dir):
    """Serve the built Web App (frontend/web/dist) under /app/.

    Must be called after the /app/api router is included, so API routes win.
    Unknown paths fall back to index.html; nothing outside static_dir is served.
    """
    root = Path(static_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        print(f"Web App static files not found in {root}", flush=True)
        return

    @app.get("/app", include_in_schema=False)
    def app_root():
        return RedirectResponse("/app/", status_code=302)

    @app.get("/app/{path:path}", include_in_schema=False)
    def app_static(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        target = (root / path).resolve()
        if path and target.is_file() and root in target.parents:
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    print(f"Web App static files served from {root}", flush=True)
