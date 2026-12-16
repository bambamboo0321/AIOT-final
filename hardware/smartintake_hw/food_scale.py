"""Food scale flow (H3): tare -> place food -> stable net weight.

This module only measures. It does not pick the food item, compute nutrition
or call any API: those belong to the backend and their contract is not final
yet (see contracts/interactions.md). ``FoodMeasurement.to_dict()`` is a draft
payload for discussion, not an agreed event schema.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Callable, Dict, List, Optional, Tuple

from .scale import Scale, StableWeight

# Illustrative default: net weights within this band of zero are flagged, not trusted.
DEFAULT_MIN_NET_G = 2.0


class FoodScaleState(str, Enum):
    IDLE = "idle"  # not tared yet
    TARED = "tared"  # zero set, waiting for food
    MEASURED = "measured"  # last measurement done; tare still valid


class FoodScaleError(RuntimeError):
    pass


@dataclass(frozen=True)
class TareResult:
    tare_g: float
    tared_at: str
    rejected_samples: int


@dataclass(frozen=True)
class FoodMeasurement:
    measurement_id: str
    device_id: str
    measured_at: str  # ISO 8601 with time zone
    tare_g: float
    gross_g: float
    net_g: float
    sensor_quality: str  # "stable" (unstable readings raise instead of returning)
    warnings: Tuple[str, ...] = ()
    rejected_raw: Tuple[int, ...] = field(default=(), repr=False)

    def to_dict(self) -> Dict[str, object]:
        """Draft payload. Field names are a proposal until the food API contract exists."""
        return {
            "measurement_id": self.measurement_id,
            "device_id": self.device_id,
            "measured_at": self.measured_at,
            "event_type": "food_weight_measured",
            "tare_g": round(self.tare_g, 2),
            "gross_g": round(self.gross_g, 2),
            "net_g": round(self.net_g, 2),
            "sensor_quality": self.sensor_quality,
            "warnings": list(self.warnings),
            "rejected_samples": len(self.rejected_raw),
        }


def _now() -> datetime:
    return datetime.now().astimezone()


class FoodScale:
    def __init__(
        self,
        scale: Scale,
        device_id: str = "food_scale_01",
        min_net_g: float = DEFAULT_MIN_NET_G,
        now: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = lambda: f"meas_{uuid.uuid4().hex}",
    ) -> None:
        self.scale = scale
        self.device_id = device_id
        self.min_net_g = min_net_g
        self._now = now
        self._new_id = new_id
        self.state = FoodScaleState.IDLE
        self.tare_g: Optional[float] = None

    def _timestamp(self) -> str:
        ts = self._now()
        if ts.tzinfo is None:
            raise FoodScaleError("Clock must return a time-zone-aware datetime")
        return ts.isoformat()

    def tare(self, timeout_s: float = 15.0) -> TareResult:
        """Wait for a stable reading (empty plate or container) and use it as zero."""
        stable = self.scale.wait_for_stable(timeout_s)
        self.tare_g = stable.weight_g
        self.state = FoodScaleState.TARED
        return TareResult(
            tare_g=stable.weight_g,
            tared_at=self._timestamp(),
            rejected_samples=len(stable.rejected_raw),
        )

    def measure(self, timeout_s: float = 15.0) -> FoodMeasurement:
        """Wait for a stable reading and return net weight relative to the tare."""
        if self.tare_g is None:
            raise FoodScaleError("Tare first: call tare() before measure()")
        stable: StableWeight = self.scale.wait_for_stable(timeout_s)
        net = stable.weight_g - self.tare_g
        warnings: List[str] = []
        if net < -self.min_net_g:
            warnings.append("negative_net")  # something was removed after tare
        elif net < self.min_net_g:
            warnings.append("near_zero")  # nothing (or too little) placed
        self.state = FoodScaleState.MEASURED
        return FoodMeasurement(
            measurement_id=self._new_id(),
            device_id=self.device_id,
            measured_at=self._timestamp(),
            tare_g=self.tare_g,
            gross_g=stable.weight_g,
            net_g=net,
            sensor_quality="stable",
            warnings=tuple(warnings),
            rejected_raw=stable.rejected_raw,
        )

    def reset(self) -> None:
        self.tare_g = None
        self.state = FoodScaleState.IDLE
