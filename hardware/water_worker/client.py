"""HTTP client for the five H4 sensor endpoints (docs/team/h4-decisions.md).

Standard library only. `transport` is injectable so tests can drive the
FastAPI TestClient or a fake. A request is a plain dict, so the same object
can be stored in the outbox and sent again later.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable, Optional, Tuple

WATER = "water_scale_01"
USER_AGENT = "SmartIntake-water-worker/1.0"

# (method, url, headers, body or None) -> (status, parsed JSON or None)
Transport = Callable[[str, str, dict, Optional[dict]], Tuple[int, Optional[dict]]]


class Unavailable(Exception):
    """Network error, timeout or 5xx: keep the request and send it again later."""


class ApiError(Exception):
    """The API answered and refused (4xx). Sending again will not help."""

    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code


def urllib_transport(method, url, headers, body, timeout=5.0):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        try:
            parsed = json.loads(exc.read(4096) or b"null")
        except ValueError:
            parsed = None
        return exc.code, parsed
    except (urllib.error.URLError, TimeoutError, OSError):
        raise Unavailable("network") from None


class H4Client:
    def __init__(self, base_url: str, sensor_key: str, device_id: str = WATER,
                 transport: Optional[Transport] = None):
        if not sensor_key:
            raise ValueError("sensor key is required")
        self.base_url = base_url.rstrip("/")
        self.device_id = device_id
        self._key = sensor_key
        self._transport = transport or urllib_transport

    # ------------------------------------------------------------ requests
    def binding_request(self) -> dict:
        return {"method": "GET", "path": f"/internal/sensor/devices/{self.device_id}/binding"}

    def start_request(self, event_id, version, session_id, weight_g, observed_at) -> dict:
        return {"method": "POST", "path": "/internal/sensor/events/start", "body": {
            "event_id": event_id, "device_id": self.device_id, "event_type": "drink_candidate",
            "expected_session_id": session_id, "expected_version": version,
            "weight_before_g": float(weight_g), "observed_at": observed_at}}

    def complete_request(self, event_id, weight_g, observed_at) -> dict:
        return {"method": "POST", "path": f"/internal/sensor/events/{event_id}/complete",
                "body": {"weight_after_g": float(weight_g), "observed_at": observed_at}}

    def baseline_request(self, request_id, version, weight_g, observed_at) -> dict:
        return {"method": "POST", "path": f"/internal/sensor/devices/{self.device_id}/baseline",
                "body": {"request_id": request_id, "expected_version": version,
                         "weight_g": float(weight_g), "observed_at": observed_at}}

    def event_request(self, event_id) -> dict:
        return {"method": "GET", "path": f"/internal/sensor/events/{event_id}"}

    # ------------------------------------------------------------ sending
    def send(self, request: dict) -> dict:
        headers = {"X-SmartIntake-Sensor-Key": self._key, "User-Agent": USER_AGENT,
                   "Accept": "application/json"}
        body = request.get("body")
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, data = self._transport(request["method"], self.base_url + request["path"],
                                       headers, body)
        if 200 <= status < 300:
            return data if isinstance(data, dict) else {}
        if status >= 500 or status == 429:
            raise Unavailable(str(status))
        detail = data.get("detail") if isinstance(data, dict) else None
        raise ApiError(status, detail if isinstance(detail, str) else "HTTP_%d" % status)

    def binding(self) -> dict:
        return self.send(self.binding_request())

    def event(self, event_id) -> dict:
        return self.send(self.event_request(event_id))
