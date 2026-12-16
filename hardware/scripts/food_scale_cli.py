#!/usr/bin/env python3
"""Interactive food scale (hardware B): tare -> place food -> stable net weight.

On the Pi (hardware B, GPIO 17/27):
    python3 scripts/food_scale_cli.py --calibration ~/h3-hardware-b/config/food_scale_calibration.json

Without hardware (any computer):
    python3 scripts/food_scale_cli.py --simulate

Each measurement is printed as JSON. With --output-dir, it is also appended to
food_measurements_<date>.jsonl there (e.g. /srv/smartintake/shared/h3).
Stop with Ctrl+C or by answering "q". The program releases GPIO on exit.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smartintake_hw.calibration import Calibration  # noqa: E402
from smartintake_hw.food_scale import FoodScale  # noqa: E402
from smartintake_hw.gpio_guard import PinBusyError, ensure_pins_free  # noqa: E402
from smartintake_hw.hx711_driver import HX711, HX711Timeout  # noqa: E402
from smartintake_hw.scale import Scale, StabilityConfig, StabilityTimeout  # noqa: E402
from smartintake_hw.simulated import SimulatedHX711  # noqa: E402

EXIT_REPORT_TO_PI = 2


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--calibration", type=Path, help="calibration JSON for this scale")
    src.add_argument("--simulate", action="store_true", help="use a simulated HX711 (no GPIO)")
    p.add_argument("--dt", type=int, default=17, help="BCM DT pin (default 17, hardware B)")
    p.add_argument("--sck", type=int, default=27, help="BCM SCK pin (default 27, hardware B)")
    p.add_argument("--device-id", default="food_scale_01")
    p.add_argument("--timeout", type=float, default=15.0, help="seconds to wait for a stable weight")
    p.add_argument("--tolerance-g", type=float, default=2.0, help="stability tolerance in grams")
    p.add_argument("--output-dir", type=Path, help="append measurements as JSONL here")
    return p.parse_args(argv)


def prompt(text: str) -> str:
    return input(text).strip().lower()


def run(food: FoodScale, args, sim=None) -> None:
    out_path = None
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = args.output_dir / f"food_measurements_{datetime.now():%Y%m%d}.jsonl"

    while True:
        if sim is not None:
            sim.set_load_g(random.uniform(80, 200))  # simulated empty lunch box
        if prompt("\n放上空餐盒（或保持秤面空著），按 Enter 歸零；輸入 q 結束：") == "q":
            return
        print("等待重量穩定…")
        tare = food.tare(args.timeout)
        print(f"歸零完成：tare = {tare.tare_g:.2f} g")

        if sim is not None:
            sim.set_load_g(sim.load_g + random.uniform(30, 300))  # simulated food
        if prompt("放上食物，按 Enter 開始量測；輸入 q 結束：") == "q":
            return
        print("等待重量穩定…")
        m = food.measure(args.timeout)
        print(f"淨重：{m.net_g:.2f} g" + (f"（警告：{', '.join(m.warnings)}）" if m.warnings else ""))
        line = json.dumps(m.to_dict(), ensure_ascii=False)
        print(line)
        if out_path:
            with out_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            print(f"已寫入 {out_path}")


def main(argv=None) -> int:
    args = parse_args(argv)
    config = StabilityConfig(tolerance_g=args.tolerance_g)

    if args.simulate:
        sim = SimulatedHX711()
        cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
        food = FoodScale(Scale(sim, cal, config), device_id=args.device_id + "_sim")
        print("模擬模式：不會使用任何 GPIO。")
        try:
            run(food, args, sim=sim)
        except KeyboardInterrupt:
            print("\n已結束")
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
            food = FoodScale(Scale(adc, cal, config), device_id=args.device_id)
            print(f"硬體模式：DT=GPIO{args.dt}, SCK=GPIO{args.sck}, device_id={args.device_id}")
            run(food, args)
    except KeyboardInterrupt:
        print("\n已結束，GPIO 已釋放")
    except HX711Timeout as e:
        print(f"停止：{e}", file=sys.stderr)
        return 1
    except StabilityTimeout as e:
        print(f"停止：{e}。秤面可能在晃動，或讀值不穩定。", file=sys.stderr)
        return 1
    except Exception as e:  # lgpio.error (busy / permission) lands here
        if type(e).__module__.startswith("lgpio") or "busy" in str(e).lower():
            print(f"GPIO 錯誤：{e}\n請不要重試或強制釋放腳位，回報 pi。", file=sys.stderr)
            return EXIT_REPORT_TO_PI
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
