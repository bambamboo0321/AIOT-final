"""Test doubles: a fake clock and a fake lgpio module."""

from __future__ import annotations

import os
import sys
from typing import List, Optional

# Make ``smartintake_hw`` importable when running ``python3 -m unittest`` from hardware/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class FakeLgpioError(Exception):
    pass


class FakeLgpio:
    """Mimics the lgpio calls HX711 uses, serving one 24-bit value per conversion."""

    def __init__(self, values: List[int], ready_after: int = 0, busy_pin: Optional[int] = None):
        self.values = [v & 0xFFFFFF for v in values]
        self.ready_after = ready_after
        self.busy_pin = busy_pin
        self.closed = []  # type: List[int]
        self.claimed = []  # type: List[tuple]
        self.dt = None
        self.sck = None
        self._pulses = 0
        self._ready_polls = 0
        self._sck_high = False

    def gpiochip_open(self, chip: int) -> int:
        return 42

    def gpiochip_close(self, handle: int) -> None:
        self.closed.append(handle)

    def gpio_claim_output(self, handle: int, pin: int, level: int) -> None:
        if pin == self.busy_pin:
            raise FakeLgpioError("GPIO busy")
        self.sck = pin
        self.claimed.append(("out", pin))

    def gpio_claim_input(self, handle: int, pin: int) -> None:
        if pin == self.busy_pin:
            raise FakeLgpioError("GPIO busy")
        self.dt = pin
        self.claimed.append(("in", pin))

    def gpio_write(self, handle: int, pin: int, level: int) -> None:
        if pin != self.sck:
            raise AssertionError("wrote to a pin that is not SCK")
        if level and not self._sck_high:
            self._pulses += 1
        self._sck_high = bool(level)
        if self._pulses == 25 and not level:
            self._pulses = 0
            self.values.pop(0)
            self._ready_polls = 0

    def gpio_read(self, handle: int, pin: int) -> int:
        if pin != self.dt:
            raise AssertionError("read from a pin that is not DT")
        if self._pulses == 0:
            # Ready check: HIGH while not ready.
            if not self.values or self._ready_polls < self.ready_after:
                self._ready_polls += 1
                return 1
            return 0
        bit_index = 23 - (self._pulses - 1)
        return (self.values[0] >> bit_index) & 1
