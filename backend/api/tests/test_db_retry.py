"""db_request retries once on connect/send failure (URLError) and never on read timeout."""
import io
import os
import urllib.error

import pytest
from fastapi import HTTPException

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-key")
os.environ.setdefault("SMARTINTAKE_SENSOR_KEY", "test-sensor")
os.environ.setdefault("SMARTINTAKE_API_KEY", "test-internal")

import importlib  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402


def _load_app_isolated():
    """app.py imports siblings as top-level modules (``from webapp import ...``), so it cannot be
    imported as ``backend.api.app``. Load it with backend/api on sys.path, then undo both the path
    and every module it pulled in, so other tests keep a single ``backend.api.*`` copy of each
    module (otherwise their monkeypatches hit a duplicate ``nutrition_estimate``)."""
    saved_path, saved_modules = list(sys.path), set(sys.modules)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        return importlib.import_module("app")
    finally:
        sys.path[:] = saved_path
        for name in set(sys.modules) - saved_modules:
            del sys.modules[name]


api = _load_app_isolated()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run(monkeypatch, outcomes):
    calls = []

    def fake(req, timeout):
        calls.append(req.get_method())
        out = outcomes[len(calls) - 1]
        if isinstance(out, BaseException):
            raise out
        return Resp(out)

    monkeypatch.setattr(api.urllib.request, "urlopen", fake)
    monkeypatch.setattr(api.time, "sleep", lambda s: None)
    return calls


def test_connect_error_then_success(monkeypatch):
    calls = run(monkeypatch, [urllib.error.URLError(TimeoutError()), b'[{"id": 1}]'])
    assert api.db_request("POST", "rpc/x", payload={}) == [{"id": 1}]
    assert calls == ["POST", "POST"]


def test_connect_error_twice_is_503(monkeypatch):
    calls = run(monkeypatch, [urllib.error.URLError("a"), urllib.error.URLError("b")])
    with pytest.raises(HTTPException) as e:
        api.db_request("GET", "t")
    assert e.value.status_code == 503 and len(calls) == 2


def test_read_timeout_not_retried(monkeypatch):
    calls = run(monkeypatch, [TimeoutError(), b"[]"])
    with pytest.raises(HTTPException):
        api.db_request("POST", "rpc/x", payload={})
    assert len(calls) == 1


def test_http_error_not_retried(monkeypatch):
    err = urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(b""))
    calls = run(monkeypatch, [err, b"[]"])
    with pytest.raises(HTTPException):
        api.db_request("GET", "t")
    assert len(calls) == 1
