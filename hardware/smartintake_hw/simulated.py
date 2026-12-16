"""Simulated HX711 for tests and for running the flow without hardware.

Default numbers are illustrative, chosen near hardware B's 2026-12-14 raw test
(offset about 478 930 counts, about 397.5 counts/g, about 90 counts of spread).
"""

from __future__ import annotations

import random
from typing import Iterable, Iterator, Optional


class SimulatedHX711:
    def __init__(
        self,
        offset: float = 478_930.0,
        counts_per_gram: float = 397.49,
        noise_counts: float = 20.0,
        seed: Optional[int] = None,
    ) -> None:
        self.offset = offset
        self.counts_per_gram = counts_per_gram
        self.noise_counts = noise_counts
        self.load_g = 0.0
        self._rng = random.Random(seed)
        self._script: Optional[Iterator[float]] = None

    def set_load_g(self, grams: float) -> None:
        self.load_g = grams

    def script_loads(self, loads_g: Iterable[float]) -> None:
        """Make each read_raw() take the next load from ``loads_g`` (then hold the last)."""
        self._script = iter(loads_g)

    def read_raw(self) -> int:
        if self._script is not None:
            try:
                self.load_g = next(self._script)
            except StopIteration:
                self._script = None
        noise = self._rng.gauss(0.0, self.noise_counts) if self.noise_counts else 0.0
        return int(round(self.offset + self.load_g * self.counts_per_gram + noise))

    # Context-manager no-ops so it can stand in for HX711.
    def __enter__(self) -> "SimulatedHX711":
        return self

    def __exit__(self, *exc: object) -> None:
        return None
