"""HX711 bit-banged driver over lgpio.

The read algorithm matches the lead's snapshot scripts (24 data pulses plus one
pulse that selects channel A, gain 128). Pins are passed in, so the water scale
and the food scale can share this driver as separate instances.
"""

from __future__ import annotations

import importlib
import time
from typing import Any, Callable, Optional

# Hardware A (production water scale) uses BCM GPIO 5 / 6. Never claim them.
RESERVED_GPIO = frozenset({5, 6})


class ReservedPinError(ValueError):
    """A requested pin belongs to the production water scale."""


class HX711Timeout(TimeoutError):
    """DOUT stayed HIGH: the HX711 never reported data ready."""


def check_pins(dt: int, sck: int, reserved: frozenset = RESERVED_GPIO) -> None:
    if dt == sck:
        raise ValueError("DT and SCK must be different pins")
    clash = {dt, sck} & set(reserved)
    if clash:
        raise ReservedPinError(
            f"Refusing GPIO {sorted(clash)}: reserved for Hardware A (production water scale)"
        )


class HX711:
    """One HX711 on one pair of pins.

    Use as a context manager so the GPIO chip is always released::

        with HX711(dt=17, sck=27) as adc:
            raw = adc.read_raw()

    ``gpio`` lets tests inject an lgpio-like fake; by default ``lgpio`` is
    imported when the device is opened.
    """

    def __init__(
        self,
        dt: int,
        sck: int,
        chip: int = 0,
        ready_timeout_s: float = 3.0,
        gpio: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        check_pins(dt, sck)
        self.dt = dt
        self.sck = sck
        self.chip = chip
        self.ready_timeout_s = ready_timeout_s
        self._gpio = gpio
        self._sleep = sleep
        self._clock = clock
        self._handle: Optional[int] = None

    # -- lifecycle -------------------------------------------------------
    def open(self) -> "HX711":
        if self._handle is not None:
            return self
        lg = self._gpio if self._gpio is not None else importlib.import_module("lgpio")
        self._gpio = lg
        handle = lg.gpiochip_open(self.chip)
        try:
            # Drive the clock LOW before reading, as the reference scripts do.
            lg.gpio_claim_output(handle, self.sck, 0)
            lg.gpio_claim_input(handle, self.dt)
        except Exception:
            # Never keep a half-claimed chip. Busy pins are reported, not retried.
            lg.gpiochip_close(handle)
            raise
        self._handle = handle
        return self

    def close(self) -> None:
        if self._handle is None:
            return
        lg = self._gpio
        try:
            lg.gpio_write(self._handle, self.sck, 0)
        finally:
            lg.gpiochip_close(self._handle)
            self._handle = None

    def __enter__(self) -> "HX711":
        return self.open()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- reading ---------------------------------------------------------
    def _require_open(self) -> Any:
        if self._handle is None:
            raise RuntimeError("HX711 is not open")
        return self._gpio

    def wait_ready(self) -> None:
        lg = self._require_open()
        deadline = self._clock() + self.ready_timeout_s
        while lg.gpio_read(self._handle, self.dt) == 1:
            if self._clock() > deadline:
                raise HX711Timeout("HX711 DOUT stayed HIGH; check power, DT, SCK and wiring")
            self._sleep(0.005)

    def read_raw(self) -> int:
        """Return one signed 24-bit reading (channel A, gain 128)."""
        lg = self._require_open()
        self.wait_ready()
        value = 0
        for _ in range(24):
            lg.gpio_write(self._handle, self.sck, 1)
            bit = lg.gpio_read(self._handle, self.dt)
            lg.gpio_write(self._handle, self.sck, 0)
            value = (value << 1) | bit
        # 25th pulse: next conversion uses channel A, gain 128.
        lg.gpio_write(self._handle, self.sck, 1)
        lg.gpio_write(self._handle, self.sck, 0)
        if value & 0x800000:
            value -= 1 << 24
        return value
