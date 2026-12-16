"""Adapter to the HX711 reading code already running on the Pi (not rewritten here).

Uses the production `hx711_auto.read_stable_weight(handle)` exactly as its own
main() does: open the chip, claim SCK as output and DT as input, then for each
read call `read_stable_weight`, which takes 7 samples, drops isolated corrupted
ADC samples and returns `(weight or None, rejected)`. Every window is logged
with the existing `log_window` and `SummaryLogger`, so abnormal samples stay
available for analysis. Only `weight` is returned to the worker; it is None
when the window was rejected or unstable, so filtered samples are never sent.

    WATER_HX711_DIR   default /home/pi/smartintake/hardware/scripts

Importing `hx711_auto` reads the calibration file and imports its sibling
modules; its loop only runs under `if __name__ == "__main__"`.
"""

from __future__ import annotations

import atexit
import os
import sys
from typing import Callable, Optional

_DIR = os.environ.get("WATER_HX711_DIR", "/home/pi/smartintake/hardware/scripts")

_state_fn: Callable[[], str] = lambda: "UNKNOWN"
_ctx = None


def bind_state(fn: Callable[[], str]) -> None:
    """The runner passes the FSM state so each logged window shows it."""
    global _state_fn
    _state_fn = fn


class _Context:
    def __init__(self, scripts_dir: str):
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import hx711_auto                      # production module, by name
        from hx711_quality import log_window
        from hx711_runtime_log import SummaryLogger
        import lgpio

        self.auto = hx711_auto
        self.lgpio = lgpio
        self.log_window = log_window
        self.runtime_log = SummaryLogger(interval_s=60)
        self.handle = lgpio.gpiochip_open(hx711_auto.CHIP)
        try:
            lgpio.gpio_claim_output(self.handle, hx711_auto.SCK, 0)
            lgpio.gpio_claim_input(self.handle, hx711_auto.DT)
        except Exception:
            self.close()
            raise
        atexit.register(self.close)

    def close(self) -> None:
        if self.handle is not None:
            try:
                self.lgpio.gpiochip_close(self.handle)
            finally:
                self.handle = None


def read() -> Optional[float]:
    """One stable window in grams, or None if rejected/unstable."""
    global _ctx
    if _ctx is None:
        _ctx = _Context(_DIR)
    weight, rejected = _ctx.auto.read_stable_weight(_ctx.handle)
    state = _state_fn()
    _ctx.log_window(state, weight, rejected)
    _ctx.runtime_log.record(state, weight, rejected)
    if weight is None:
        return None
    weight = float(weight)
    return weight if weight == weight else None   # NaN -> None
