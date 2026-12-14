"""A scale = one raw reader + one calibration, with stability detection.

Stability rule (configurable; defaults are illustrative, taken from the lead's
``hx711_live.py`` 2.0 g threshold and not yet validated for hardware B):

* each reading is the median of ``samples_per_reading`` raw samples, and its
  spread (max - min) must be within ``tolerance_g``;
* the last ``window`` readings must also agree within ``tolerance_g``.

The final stable weight is a robust mean over every raw sample in the window.
"""

from __future__ import annotations

import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, List, Protocol, Sequence, Tuple

from .calibration import Calibration
from .filters import robust_mean


class RawReader(Protocol):
    def read_raw(self) -> int: ...


@dataclass(frozen=True)
class StabilityConfig:
    samples_per_reading: int = 5
    sample_interval_s: float = 0.12
    window: int = 3
    tolerance_g: float = 2.0

    def __post_init__(self) -> None:
        if self.samples_per_reading < 1 or self.window < 1:
            raise ValueError("samples_per_reading and window must be >= 1")
        if self.tolerance_g <= 0:
            raise ValueError("tolerance_g must be > 0")


@dataclass(frozen=True)
class Reading:
    weight_g: float
    spread_g: float
    raw: Tuple[int, ...]


@dataclass(frozen=True)
class StableWeight:
    weight_g: float
    raw: Tuple[int, ...]
    rejected_raw: Tuple[int, ...]
    readings: int  # how many readings it took, including the stable window


class StabilityTimeout(TimeoutError):
    def __init__(self, message: str, last_readings: Sequence[Reading]) -> None:
        super().__init__(message)
        self.last_readings = tuple(last_readings)


class Scale:
    def __init__(
        self,
        reader: RawReader,
        calibration: Calibration,
        config: StabilityConfig = StabilityConfig(),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.reader = reader
        self.calibration = calibration
        self.config = config
        self._sleep = sleep
        self._clock = clock

    def read(self) -> Reading:
        raw: List[int] = []
        for i in range(self.config.samples_per_reading):
            if i:
                self._sleep(self.config.sample_interval_s)
            raw.append(self.reader.read_raw())
        return Reading(
            weight_g=self.calibration.to_grams(statistics.median(raw)),
            spread_g=self.calibration.counts_to_grams(max(raw) - min(raw)),
            raw=tuple(raw),
        )

    def is_stable(self, readings: Sequence[Reading]) -> bool:
        if len(readings) < self.config.window:
            return False
        tol = self.config.tolerance_g
        weights = [r.weight_g for r in readings]
        return all(r.spread_g <= tol for r in readings) and max(weights) - min(weights) <= tol

    def wait_for_stable(self, timeout_s: float = 15.0) -> StableWeight:
        deadline = self._clock() + timeout_s
        window: Deque[Reading] = deque(maxlen=self.config.window)
        count = 0
        while True:
            window.append(self.read())
            count += 1
            if self.is_stable(window):
                raw = tuple(v for r in window for v in r.raw)
                filtered = robust_mean(raw)
                return StableWeight(
                    weight_g=self.calibration.to_grams(filtered.value),
                    raw=raw,
                    rejected_raw=filtered.rejected,
                    readings=count,
                )
            if self._clock() >= deadline:
                raise StabilityTimeout(
                    f"Weight not stable within {timeout_s:.1f} s", list(window)
                )
            self._sleep(self.config.sample_interval_s)
