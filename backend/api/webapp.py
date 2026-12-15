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

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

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

def create_router(get_or_create_discord_user):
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

    router.current_user = current_user  # reused by later /app/api/* routes
    return router
