#!/usr/bin/env python3
"""Food scale live weight -> FastAPI (contracts/scale-live.md, contracts/food.md section 2).

Reads hardware B (GPIO 17/27) about twice a second and posts
{weight_g, stable, state, binding_version} to /internal/scales/live. Display
only: it never creates a record. When the user presses "記錄" in the Web App,
the backend takes the latest stable reading itself.

Without hardware or API (prints what it would send):
    python3 hardware/scripts/food_scale_live.py --simulate --dry-run

Simulated scale against a local API:
    SMARTINTAKE_SENSOR_KEY=... python3 hardware/scripts/food_scale_live.py --simulate --api http://127.0.0.1:8000

On the Pi (test runs only; running it as a service is pi's decision):
    python3 hardware/scripts/food_scale_live.py \\
        --calibration ~/h3-hardware-b/config/food_scale_calibration.json \\
        --env-file ~/h3-hardware-b/config/live.env

The sensor key comes from SMARTINTAKE_SENSOR_KEY in the environment or in
--env-file. It is never printed. Stop with Ctrl+C; GPIO is released on exit.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smartintake_hw.calibration import Calibration  # noqa: E402
from smartintake_hw.gpio_guard import PinBusyError, ensure_pins_free  # noqa: E402
from smartintake_hw.hx711_driver import HX711, HX711Timeout  # noqa: E402
from smartintake_hw.live import (  # noqa: E402
    DEFAULT_EMPTY_G, DEFAULT_ZERO_TRACK_S, BindingPoller, LiveMonitor, LivePublisher, LiveSample,
)
from smartintake_hw.scale import Scale, StabilityConfig  # noqa: E402
from smartintake_hw.simulated import SimulatedHX711  # noqa: E402

EXIT_REPORT_TO_PI = 2
KEY_NAME = "SMARTINTAKE_SENSOR_KEY"

# Simulated meal (readings, load in g): empty -> lunch box 612 g -> lifted -> leftovers 227 g.
# Numbers are illustrative, matching the example in contracts/food.md.
SIM_MEAL = [(6, 0.0), (2, 300.0), (12, 612.0), (6, 0.0), (2, 150.0), (12, 227.0), (6, 0.0)]


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--calibration", type=Path, help="calibration JSON for hardware B")
    src.add_argument("--simulate", action="store_true", help="simulated HX711 playing a meal (no GPIO)")
    p.add_argument("--api", default="http://127.0.0.1:18081", help="FastAPI base URL (default: Pi local API)")
    p.add_argument("--env-file", type=Path, help=f"file with {KEY_NAME}=... (otherwise read from the environment)")
    p.add_argument("--dry-run", action="store_true", help="print the JSON instead of sending it")
    p.add_argument("--device-id", default="food_scale_01")
    p.add_argument("--binding-device-id", help="device to ask for the H4 binding (default: --device-id)")
    p.add_argument("--dt", type=int, default=17, help="BCM DT pin (default 17, hardware B)")
    p.add_argument("--sck", type=int, default=27, help="BCM SCK pin (default 27, hardware B)")
    p.add_argument("--empty-g", type=float, default=DEFAULT_EMPTY_G, help="below this gross weight = EMPTY")
    p.add_argument("--zero-track-s", type=float, default=DEFAULT_ZERO_TRACK_S,
                   help="re-zero after this long within --empty-g of zero (0 = off)")
    p.add_argument("--tolerance-g", type=float, default=2.0, help="stability tolerance in grams")
    p.add_argument("--sample-interval-s", type=float, default=0.12, help=argparse.SUPPRESS)
    p.add_argument("--readings", type=int, help="stop after this many readings (default: run until Ctrl+C)")
    p.add_argument("--quiet", action="store_true", help="no status line")
    return p.parse_args(argv)


def read_key(env_file):
    if env_file:
        for line in env_file.expanduser().read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() == KEY_NAME:
                return value.strip().strip('"').strip("'")
        return ""
    return os.environ.get(KEY_NAME, "")


def status_line(sample: LiveSample, version, pub) -> str:
    weight = "—" if sample.weight_g is None else f"{round(sample.weight_g, 1) + 0.0:7.1f} g"
    binding = "—" if version is None else str(version)
    if pub is None:
        return f"{sample.state:8} {weight:>9}  binding={binding}"
    last = "—" if pub.last_status is None else str(pub.last_status)
    return f"{sample.state:8} {weight:>9}  binding={binding}  sent={pub.sent} dropped={pub.dropped} last={last}"


def loop(monitor: LiveMonitor, args, poller, publisher, sim=None) -> None:
    loads = None
    if sim is not None:
        loads = itertools.cycle([g for n, g in SIM_MEAL for _ in range(n)])
    count = 0
    while args.readings is None or count < args.readings:
        if loads is not None:
            sim.set_load_g(next(loads))
        sample = monitor.step()
        count += 1
        version = poller.current() if poller else None
        if args.dry_run:
            print(json.dumps(LivePublisher("", "", args.device_id).body(sample, version), ensure_ascii=False))
            continue
        publisher.publish(sample, version)
        if not args.quiet:
            print("\r" + status_line(sample, version, publisher), end="", flush=True)


def main(argv=None) -> int:
    args = parse_args(argv)
    config = StabilityConfig(tolerance_g=args.tolerance_g, sample_interval_s=args.sample_interval_s)

    poller = publisher = None
    if not args.dry_run:
        key = read_key(args.env_file)
        if not key:
            print(f"缺少 {KEY_NAME}（環境變數或 --env-file）。只想看輸出請加 --dry-run。", file=sys.stderr)
            return 1
        poller = BindingPoller(args.api, key, args.binding_device_id or args.device_id)
        publisher = LivePublisher(args.api, key, args.device_id)
        print(f"推送到 {args.api}，device_id={args.device_id}（金鑰不顯示）")

    if args.simulate:
        sim = SimulatedHX711()
        cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
        monitor = LiveMonitor(Scale(sim, cal, config, sleep=time.sleep), empty_g=args.empty_g, zero_track_s=args.zero_track_s)
        print("模擬模式：不會使用任何 GPIO。", file=sys.stderr)
        try:
            loop(monitor, args, poller, publisher, sim=sim)
        except KeyboardInterrupt:
            pass
        print("\n已結束", file=sys.stderr)
        return 0

    cal = Calibration.load(args.calibration.expanduser())
    cal.check_pins(args.dt, args.sck)
    try:
        ensure_pins_free([args.dt, args.sck])
    except (PinBusyError, FileNotFoundError, OSError) as e:
        print(f"停止：{e}\n請不要重試或強制釋放腳位，回報 pi。", file=sys.stderr)
        return EXIT_REPORT_TO_PI

    try:
        with HX711(dt=args.dt, sck=args.sck) as adc:
            monitor = LiveMonitor(Scale(adc, cal, config), empty_g=args.empty_g, zero_track_s=args.zero_track_s)
            print(f"硬體模式：DT=GPIO{args.dt}, SCK=GPIO{args.sck}", file=sys.stderr)
            loop(monitor, args, poller, publisher)
    except KeyboardInterrupt:
        print("\n已結束，GPIO 已釋放", file=sys.stderr)
    except HX711Timeout as e:
        print(f"\n停止：{e}", file=sys.stderr)
        return 1
    except Exception as e:  # lgpio.error (busy / permission) lands here
        if type(e).__module__.startswith("lgpio") or "busy" in str(e).lower():
            print(f"\nGPIO 錯誤：{e}\n請不要重試或強制釋放腳位，回報 pi。", file=sys.stderr)
            return EXIT_REPORT_TO_PI
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
