"""Adapter to the HX711 reading code already running on the Pi (not rewritten here).

Loads the production `hx711_auto.py` by path and calls its stable-reading
function. That function already filters abnormal ADC samples; when a read is
rejected or unstable it must give None, and None is what the FSM and the live
push receive, so filtered samples are never sent.

    WATER_HX711_FILE   default /home/pi/smartintake/hardware/scripts/hx711_auto.py
    WATER_HX711_FUNC   default read_stable_weight

STATUS: the exact signature of the Pi function has not been checked yet
(the file is not in Git). `read()` below is finished once that is confirmed.
"""

from __future__ import annotations

import importlib.util
import os

_FILE = os.environ.get("WATER_HX711_FILE", "/home/pi/smartintake/hardware/scripts/hx711_auto.py")
_FUNC = os.environ.get("WATER_HX711_FUNC", "read_stable_weight")
_read = None


def _load():
    spec = importlib.util.spec_from_file_location("smartintake_hx711_prod", _FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)   # must not start a loop at import (checked before deploy)
    return getattr(module, _FUNC)


def read():
    """One stable reading in grams, or None if rejected/unstable."""
    global _read
    if _read is None:
        _read = _load()
    value = _read()
    if value is None:
        return None
    value = float(value)
    return value if value == value else None   # NaN -> None
