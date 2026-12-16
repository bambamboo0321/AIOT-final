"""Live weight for the Web App (contracts/scale-live.md section 4).

Display only. Fire and forget: any failure is dropped, nothing is queued, and
the call never takes longer than `timeout` (<= 1 s), so the reading loop and
event detection are never held up.
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Optional

PATH = "/internal/scales/live"


def _post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status


class LivePublisher:
    def __init__(self, base_url: str, sensor_key: str, device_id: str, *, every_s: float = 0.5,
                 timeout: float = 0.8, post: Callable = _post, clock: Callable[[], float] = time.monotonic):
        self.url = base_url.rstrip("/") + PATH
        self.headers = {"X-SmartIntake-Sensor-Key": sensor_key, "Content-Type": "application/json",
                        "User-Agent": "SmartIntake-water-worker/1.0"}
        self.device_id = device_id
        self.every_s = every_s
        self.timeout = min(timeout, 1.0)
        self._post = post
        self._clock = clock
        self._last_at = None
        self._last_key = None
        self.sent = 0
        self.dropped = 0

    def publish(self, weight: Optional[float], state: str, version: Optional[int]) -> bool:
        """Send when the value or state changed, or `every_s` passed. Never raises."""
        stable = weight is not None
        key = (None if weight is None else round(weight, 1), state, version)
        now = self._clock()
        if key == self._last_key and self._last_at is not None and now - self._last_at < self.every_s:
            return False
        self._last_key, self._last_at = key, now
        body = {
            "device_id": self.device_id, "kind": "water",
            # Rejected or unstable samples are never sent: weight is null then.
            "weight_g": round(weight, 1) if stable else None, "stable": stable,
            "state": state, "binding_version": version,
            "observed_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }
        try:
            self._post(self.url, self.headers, body, self.timeout)
            self.sent += 1
            return True
        except Exception:
            self.dropped += 1
            return False
