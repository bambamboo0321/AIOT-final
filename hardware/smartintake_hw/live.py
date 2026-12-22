"""Food scale live weight for the Web App (contracts/scale-live.md, contracts/food.md section 2).

Display only. The worker never decides "before" or "after" a meal and never
creates a record: the backend takes the current stable reading when the user
presses a button. This module:

* turns raw readings into (weight_g or None, stable, state) with the same
  stability rule as ``Scale.wait_for_stable`` (no blocking, one reading a step);
* follows slow zero drift while the scale is empty (zero tracking), so an empty
  scale keeps reading about 0 g without anyone recalibrating;
* polls the H4 binding every few seconds so each reading carries the
  ``binding_version`` it was taken under;
* posts to ``/internal/scales/live``, fire and forget: a failure is dropped,
  nothing is queued and no call takes longer than 1 s.

Standard library only.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Deque, Optional, Tuple

from .filters import robust_mean
from .scale import Reading, Scale

LIVE_PATH = "/internal/scales/live"
BINDING_PATH = "/internal/sensor/devices/{device_id}/binding"
USER_AGENT = "SmartIntake-food-worker/1.0"

# Illustrative, configurable (contracts/food.md section 9: FOOD_EMPTY_G).
DEFAULT_EMPTY_G = 5.0
# Zero tracking (contracts/food.md section 2). Illustrative, configurable.
DEFAULT_ZERO_TRACK_S = 10.0   # this long near zero before it becomes the new zero; 0 = off
DEFAULT_ZERO_LIMIT_G = 30.0   # never move further than this from the calibration offset

EMPTY = "EMPTY"        # stable, nothing (or almost nothing) on the scale
SETTLING = "SETTLING"  # not stable yet: weight is not sent
LOADED = "LOADED"      # stable, something on the scale


@dataclass(frozen=True)
class LiveSample:
    weight_g: Optional[float]  # None unless stable
    stable: bool
    state: str
    rejected_samples: int = 0


def classify(weight_g: Optional[float], stable: bool, empty_g: float = DEFAULT_EMPTY_G) -> str:
    if not stable or weight_g is None:
        return SETTLING
    # Negative drift also counts as empty: the backend rejects gross < FOOD_EMPTY_G anyway.
    return EMPTY if weight_g < empty_g else LOADED


class LiveMonitor:
    """One ``step()`` = one ``Scale.read()``; stable once the last ``window`` readings agree."""

    def __init__(self, scale: Scale, empty_g: float = DEFAULT_EMPTY_G, *,
                 zero_track_s: float = DEFAULT_ZERO_TRACK_S, zero_limit_g: float = DEFAULT_ZERO_LIMIT_G,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.scale = scale
        self.empty_g = empty_g
        self.zero_track_s = zero_track_s
        self.zero_limit_g = zero_limit_g
        self.zero_g = 0.0  # drift since calibration; lives in memory only, a restart starts at 0
        self._clock = clock
        self._near_zero_since: Optional[float] = None
        self._window: Deque[Reading] = deque(maxlen=scale.config.window)

    def step(self) -> LiveSample:
        self._window.append(self.scale.read())
        if not self.scale.is_stable(self._window):
            return LiveSample(None, False, SETTLING)
        raw = tuple(v for r in self._window for v in r.raw)
        filtered = robust_mean(raw)
        gross = self.scale.calibration.to_grams(filtered.value)
        weight = self._track_zero(gross)
        return LiveSample(weight, True, classify(weight, True, self.empty_g), len(filtered.rejected))

    def _track_zero(self, gross: float) -> float:
        """Weight relative to the current zero, moving the zero if the scale has been empty.

        Only readings closer to zero than ``empty_g`` (already treated as "nothing on the
        scale") can move it, so a real load is never zeroed away. Unstable readings do not
        restart the timer (an idle scale flickers); a stable load does.
        """
        weight = gross - self.zero_g
        if self.zero_track_s <= 0 or abs(weight) >= self.empty_g:
            self._near_zero_since = None
            return weight
        now = self._clock()
        if self._near_zero_since is None:
            self._near_zero_since = now
        if now - self._near_zero_since < self.zero_track_s or abs(gross) > self.zero_limit_g:
            return weight
        self.zero_g = gross
        self._near_zero_since = now
        return 0.0


# ---------------------------------------------------------------- HTTP
# (method, url, headers, body or None, timeout) -> (status, parsed JSON or None); raises OSError on network errors
Transport = Callable[[str, str, dict, Optional[dict], float], Tuple[int, Optional[dict]]]


def urllib_transport(method, url, headers, body, timeout):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        return exc.code, None


def _headers(sensor_key: str) -> dict:
    return {"X-SmartIntake-Sensor-Key": sensor_key, "Content-Type": "application/json",
            "User-Agent": USER_AGENT}


class BindingPoller:
    """Current H4 ``session_version``, refreshed every ``every_s`` seconds.

    Any failure (network, 403 for a device the API does not accept yet, odd
    answer) gives ``None`` rather than a stale version, so a reading is never
    labelled with a binding it may not belong to.
    """

    def __init__(self, base_url: str, sensor_key: str, device_id: str, *, every_s: float = 5.0,
                 timeout: float = 1.0, transport: Transport = urllib_transport,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.url = base_url.rstrip("/") + BINDING_PATH.format(device_id=device_id)
        self.headers = _headers(sensor_key)
        self.every_s = every_s
        self.timeout = min(timeout, 1.0)
        self._transport = transport
        self._clock = clock
        self._checked_at: Optional[float] = None
        self.version: Optional[int] = None
        self.last_status: Optional[int] = None  # HTTP status, or None after a network error

    def current(self) -> Optional[int]:
        now = self._clock()
        if self._checked_at is not None and now - self._checked_at < self.every_s:
            return self.version
        self._checked_at = now
        try:
            status, answer = self._transport("GET", self.url, self.headers, None, self.timeout)
        except Exception:
            self.last_status, self.version = None, None
            return None
        self.last_status = status
        version = answer.get("session_version") if status == 200 and isinstance(answer, dict) else None
        active = isinstance(answer, dict) and answer.get("state") == "active"
        self.version = version if active and isinstance(version, int) and not isinstance(version, bool) else None
        return self.version


class LivePublisher:
    """POST a sample when it changed or ``every_s`` passed. ``publish`` never raises."""

    def __init__(self, base_url: str, sensor_key: str, device_id: str, *, every_s: float = 0.5,
                 timeout: float = 0.8, transport: Transport = urllib_transport,
                 clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.url = base_url.rstrip("/") + LIVE_PATH
        self.headers = _headers(sensor_key)
        self.device_id = device_id
        self.every_s = every_s
        self.timeout = min(timeout, 1.0)
        self._transport = transport
        self._clock = clock
        self._now = now
        self._last_key = None
        self._last_at: Optional[float] = None
        self.sent = 0
        self.dropped = 0
        self.last_status: Optional[int] = None

    def body(self, sample: LiveSample, binding_version: Optional[int]) -> dict:
        return {
            "device_id": self.device_id,
            "kind": "food",
            "weight_g": round(sample.weight_g, 1) + 0.0 if sample.stable and sample.weight_g is not None else None,  # + 0.0: no "-0.0"
            "stable": sample.stable,
            "state": sample.state,
            "binding_version": binding_version,
            "observed_at": self._now().isoformat(timespec="milliseconds"),
        }

    def publish(self, sample: LiveSample, binding_version: Optional[int]) -> bool:
        weight = None if sample.weight_g is None else round(sample.weight_g, 1)
        key = (weight, sample.stable, sample.state, binding_version)
        now = self._clock()
        if key == self._last_key and self._last_at is not None and now - self._last_at < self.every_s:
            return False
        self._last_key, self._last_at = key, now
        try:
            status, _ = self._transport("POST", self.url, self.headers, self.body(sample, binding_version),
                                        self.timeout)
        except Exception:
            self.last_status = None
            self.dropped += 1
            return False
        self.last_status = status
        if 200 <= status < 300:
            self.sent += 1
            return True
        self.dropped += 1
        return False
