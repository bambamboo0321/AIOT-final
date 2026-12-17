"""POST /app/api/food/photo-candidates (food.md 4.4b). No database, no network, no keys.

    .venv/bin/python -m pytest -v backend/api/tests/test_food_photo.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from backend.api import food_photo  # noqa: E402
from backend.api.food import create_food_router, load_params  # noqa: E402

ORIGIN = "https://app.example.test"
UID = "00000000-0000-4000-8000-000000000001"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 64


def answer(*cands, is_food=True):
    return json.dumps({"is_food": is_food, "candidates": [
        {"name": n, "state": s, "confidence": c} for n, s, c in cands]})


GOOD = answer(("油条", "熟", "high"), ("燒餅", "熟", "low"), ("蔥油餅", "熟", "low"))


class Env:
    def __init__(self, env=None, key="x", reply=GOOD):
        self.calls, self.reply, self.now = [], reply, 1000.0
        app = FastAPI()

        def current_user(request: Request):
            if not request.headers.get("x-test-uid"):
                raise HTTPException(401, "Not logged in")
            return {"uid": request.headers["x-test-uid"]}

        app.include_router(create_food_router(
            db_request=None, current_user=current_user, latest_reading=lambda d: None,
            webapp_origin=ORIGIN, tz=ZoneInfo("Asia/Taipei"), params=load_params(env or {}),
            clock=lambda: self.now, groq_api_key=key, photo_transport=self.transport))
        self.client = TestClient(app)

    def transport(self, payload, api_key):
        self.calls.append(payload)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def post(self, body=JPEG, mime="image/jpeg", uid=UID, origin=ORIGIN):
        headers = {"content-type": mime, "origin": origin}
        if uid:
            headers["x-test-uid"] = uid
        return self.client.post("/app/api/food/photo-candidates", content=body, headers=headers)


def test_candidates_are_traditional_with_states_and_no_confidence():
    env = Env()
    r = env.post()
    assert r.status_code == 200
    body = r.json()
    assert body["is_food"] is True
    assert body["candidates"] == [{"name": "油條", "state": "cooked"},
                                  {"name": "燒餅", "state": "cooked"},
                                  {"name": "蔥油餅", "state": "cooked"}]
    assert body["model"] == "qwen/qwen3.8-27b" and body["prompt_version"] == "photo-v2"
    assert "confidence" not in r.text


def test_request_uses_configured_model_prompt_and_effort():
    env = Env({"FOOD_PHOTO_MODEL": "other/model", "FOOD_PHOTO_EFFORT": "default"})
    env.post(PNG, "image/png")
    sent = env.calls[0]
    assert sent["model"] == "other/model" and sent["reasoning_effort"] == "default"
    assert sent["messages"][0]["content"] == food_photo.PROMPTS["photo-v2"]
    assert sent["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_effort_none_is_sent_as_none_string():
    env = Env()
    env.post()
    assert env.calls[0]["reasoning_effort"] == "none"


@pytest.mark.parametrize("body,mime", [(JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp")])
def test_accepted_formats(body, mime):
    assert Env().post(body, mime).status_code == 200


@pytest.mark.parametrize("body,mime", [
    (JPEG, "image/gif"), (JPEG, "text/plain"), (b"not an image", "image/jpeg"),
    (PNG, "image/jpeg"), (b"", "image/jpeg")])
def test_unsupported_photo(body, mime):
    env = Env()
    r = env.post(body, mime)
    assert r.status_code == 415 and r.json()["detail"] == "PHOTO_UNSUPPORTED"
    assert env.calls == []


def test_too_large_is_413_and_never_sent():
    env = Env({"FOOD_PHOTO_MAX_BYTES": "100"})
    r = env.post(JPEG + b"0" * 100)
    assert r.status_code == 413 and r.json()["detail"] == "PHOTO_TOO_LARGE"
    assert env.calls == []


def test_login_and_origin_required():
    env = Env()
    assert env.post(uid=None).status_code == 401
    r = env.post(origin="https://evil.example")
    assert r.status_code == 403 and r.json()["detail"] == "INVALID_ORIGIN"
    assert env.calls == []


def test_rate_limit_per_user_and_window():
    env = Env({"FOOD_PHOTO_RATE_PER_MIN": "2"})
    assert env.post().status_code == 200 and env.post().status_code == 200
    r = env.post()
    assert r.status_code == 429 and r.json()["detail"] == "RATE_LIMITED"
    assert env.post(uid="00000000-0000-4000-8000-000000000002").status_code == 200
    env.now += 61
    assert env.post().status_code == 200
    assert len(env.calls) == 4


def test_no_food_returns_empty_list():
    r = Env(reply=answer(is_food=False)).post()
    assert r.status_code == 200 and r.json()["is_food"] is False and r.json()["candidates"] == []


@pytest.mark.parametrize("reply,reason", [
    ("not json", "NOT_JSON"),
    (json.dumps({"is_food": True}), "WRONG_KEYS"),
    (answer(is_food=True), "BAD_CANDIDATES"),
    (answer(("a", "熟", "high"), ("b", "熟", "low"), ("c", "熟", "low"), ("d", "熟", "low")), "BAD_CANDIDATES"),
    (answer(("油條", "cooked", "high")), "BAD_STATE"),
    (answer(("油條", "熟", "sure")), "BAD_CONFIDENCE"),
    (answer(("", "熟", "high")), "BAD_NAME"),
    (answer(("x" * 31, "熟", "high")), "BAD_NAME"),
    (json.dumps({"is_food": True, "candidates": [{"name": "油條", "state": "熟"}]}), "WRONG_CANDIDATE_KEYS"),
])
def test_invalid_model_output_is_422_photo_rejected(reply, reason):
    r = Env(reply=reply).post()
    assert r.status_code == 422
    assert r.json() == {"detail": "PHOTO_REJECTED", "reason": reason}


def test_fenced_json_is_accepted():
    assert Env(reply=f"```json\n{GOOD}\n```").post().status_code == 200


def test_duplicate_names_after_conversion_are_dropped():
    reply = answer(("油条", "熟", "high"), ("油條", "熟", "low"), ("油條", "生", "low"))
    names = [(c["name"], c["state"]) for c in Env(reply=reply).post().json()["candidates"]]
    assert names == [("油條", "cooked"), ("油條", "raw")]


@pytest.mark.parametrize("error", [food_photo.PhotoRejected("UPSTREAM_HTTP_429"),
                                   food_photo.PhotoRejected("UPSTREAM_UNAVAILABLE")])
def test_upstream_failure_is_503(error):
    r = Env(reply=error).post()
    assert r.status_code == 503 and r.json()["detail"] == "ESTIMATE_UNAVAILABLE"


def test_missing_key_is_503_without_a_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    # no photo_transport injected: a real call would need a key
    app = FastAPI()
    app.include_router(create_food_router(
        db_request=None, current_user=lambda r: {"uid": UID}, latest_reading=lambda d: None,
        webapp_origin=ORIGIN, tz=ZoneInfo("Asia/Taipei"), params=load_params({})))
    r = TestClient(app).post("/app/api/food/photo-candidates", content=JPEG,
                             headers={"content-type": "image/jpeg", "origin": ORIGIN})
    assert r.status_code == 503 and r.json()["detail"] == "ESTIMATE_UNAVAILABLE"


def test_bad_prompt_version_rejected_at_startup():
    with pytest.raises(ValueError):
        load_params({"FOOD_PHOTO_PROMPT_VERSION": "photo-v9"})


def test_photo_is_not_written_anywhere(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Env().post()
    assert list(tmp_path.iterdir()) == []
