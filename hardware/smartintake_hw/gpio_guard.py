"""Pre-flight check required by the Pi hardware rules.

Runs ``gpioinfo`` (read-only: it claims nothing) and refuses to continue when a
pin we want already has a consumer. On a busy pin the rule is: do not retry,
do not force-release, stop and report to the Pi owner.
"""

from __future__ import annotations

import re
import subprocess
from typing import Callable, Dict, Iterable, Optional

_LINE_RE = re.compile(r'^\s*line\s+\d+:\s+"(?P<name>[^"]*)"(?P<rest>.*)$')
_CONSUMER_RE = re.compile(r'consumer="(?P<consumer>[^"]*)"')


class PinBusyError(RuntimeError):
    pass


def parse_gpioinfo(text: str) -> Dict[int, Optional[str]]:
    """Map BCM pin number -> consumer (None if free), for lines named ``GPIO<n>``."""
    result: Dict[int, Optional[str]] = {}
    for line in text.splitlines():
        m = _LINE_RE.match(line)
        if not m:
            continue
        name = m.group("name")
        if not re.fullmatch(r"GPIO\d+", name):
            continue
        c = _CONSUMER_RE.search(m.group("rest"))
        result[int(name[4:])] = c.group("consumer") if c else None
    return result


def _run_gpioinfo() -> str:
    return subprocess.run(
        ["gpioinfo"], check=True, capture_output=True, text=True
    ).stdout


def ensure_pins_free(
    pins: Iterable[int], run: Callable[[], str] = _run_gpioinfo
) -> Dict[int, Optional[str]]:
    status = parse_gpioinfo(run())
    missing = [p for p in pins if p not in status]
    if missing:
        raise PinBusyError(f"gpioinfo did not list GPIO {missing}; stop and report to pi")
    busy = {p: status[p] for p in pins if status[p] is not None}
    if busy:
        detail = ", ".join(f"GPIO{p} consumer={c!r}" for p, c in sorted(busy.items()))
        raise PinBusyError(f"Pins in use ({detail}); do not retry, report to pi")
    return status
