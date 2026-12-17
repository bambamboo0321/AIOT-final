#!/usr/bin/env python3
"""E1 accuracy test for the food scale (hardware B).

For each reference item, repeat N times: empty scale -> stable weight, place
the item -> stable weight. Then report MAE, RMSE and max error, overall and
per item. Reference weights must come from somewhere you trust (another scale,
a certified weight); write that down with @SOURCE.

On the Pi:
    python3 scripts/food_scale_accuracy.py \
        --calibration ~/h3-hardware-b/config/food_scale_calibration.json \
        --output-dir /srv/smartintake/shared/h3 \
        --item "砝碼=233.5@校正砝碼標示" --item "水瓶=503.2@廚房秤 0.1 g" ...

Without hardware:
    python3 scripts/food_scale_accuracy.py --simulate --item A=100 --item B=250

Output (with --output-dir): accuracy_<time>.jsonl (every trial, with raw
counts and rejected samples), accuracy_<time>.csv (trial table) and
accuracy_<time>_summary.json. Files are written after every trial, so a
stopped run keeps what it measured.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smartintake_hw.accuracy import ReferenceItem, Trial, parse_item, summarize  # noqa: E402
from smartintake_hw.calibration import Calibration  # noqa: E402
from smartintake_hw.gpio_guard import PinBusyError, ensure_pins_free  # noqa: E402
from smartintake_hw.hx711_driver import HX711, HX711Timeout  # noqa: E402
from smartintake_hw.scale import Scale, StabilityConfig, StabilityTimeout, StableWeight  # noqa: E402
from smartintake_hw.simulated import SimulatedHX711  # noqa: E402

EXIT_REPORT_TO_PI = 2
CSV_FIELDS = ["item", "ref_g", "trial", "attempt", "accepted", "empty_g", "loaded_g",
              "measured_g", "error_g", "abs_error_g", "empty_rejected", "loaded_rejected", "time"]


class Quit(Exception):
    pass


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--calibration", type=Path, help="calibration JSON for this scale")
    src.add_argument("--simulate", action="store_true", help="use a simulated HX711 (no GPIO)")
    p.add_argument("--item", action="append", default=[], metavar="NAME=GRAMS[@SOURCE]",
                   help="reference item; repeat for each item (asked interactively if omitted)")
    p.add_argument("--repeats", type=int, default=5, help="trials per item (default 5)")
    p.add_argument("--dt", type=int, default=17, help="BCM DT pin (default 17, hardware B)")
    p.add_argument("--sck", type=int, default=27, help="BCM SCK pin (default 27, hardware B)")
    p.add_argument("--timeout", type=float, default=15.0, help="seconds to wait for a stable weight")
    p.add_argument("--tolerance-g", type=float, default=2.0, help="stability tolerance in grams")
    p.add_argument("--output-dir", type=Path, help="write raw data and summary here")
    p.add_argument("--seed", type=int, help="random seed for --simulate")
    args = p.parse_args(argv)
    if args.repeats < 1:
        p.error("--repeats must be >= 1")
    return args


def ask(text: str) -> str:
    answer = input(text).strip()
    if answer.lower() == "q":
        raise Quit()
    return answer


def ask_items() -> List[ReferenceItem]:
    print("輸入參考物品，格式：名稱=重量g@重量來源（例：水瓶=503.2@廚房秤 0.1 g）。空白一行結束。")
    items: List[ReferenceItem] = []
    while True:
        text = ask(f"物品 {len(items) + 1}：")
        if not text:
            return items
        try:
            items.append(parse_item(text))
        except ValueError as e:
            print(f"  格式錯誤：{e}")


class Recorder:
    """Writes every trial right away, then rewrites the summary."""

    def __init__(self, out_dir: Optional[Path], meta: dict) -> None:
        self.meta = meta
        self.trials: List[Trial] = []
        self.paths = None
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = out_dir / f"accuracy_{datetime.now():%Y%m%d_%H%M%S}"
            self.paths = {k: Path(f"{stem}{suffix}") for k, suffix in
                          [("jsonl", ".jsonl"), ("csv", ".csv"), ("summary", "_summary.json")]}
            with self.paths["csv"].open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(CSV_FIELDS)

    def add(self, trial: Trial, empty: StableWeight, loaded: StableWeight) -> None:
        self.trials.append(trial)
        if not self.paths:
            return
        now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        row = dict(trial.to_dict(), time=now,
                   empty_raw=list(empty.raw), empty_rejected_raw=list(empty.rejected_raw),
                   loaded_raw=list(loaded.raw), loaded_rejected_raw=list(loaded.rejected_raw))
        with self.paths["jsonl"].open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        flat = {k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()}
        flat.update(empty_rejected=len(empty.rejected_raw), loaded_rejected=len(loaded.rejected_raw))
        with self.paths["csv"].open("a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, CSV_FIELDS, extrasaction="ignore").writerow(flat)
        self.write_summary()

    def write_summary(self) -> dict:
        summary = dict(self.meta, **summarize(self.trials))
        if self.paths:
            self.paths["summary"].write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary


def stable(scale: Scale, timeout: float) -> StableWeight:
    """Wait for a stable weight; on timeout, let the user retry instead of ending the run."""
    while True:
        try:
            return scale.wait_for_stable(timeout)
        except StabilityTimeout as e:
            ask(f"  {e}（秤面在晃動或讀值不穩）。按 Enter 再試一次，q 結束：")


def run(scale: Scale, items: List[ReferenceItem], args, rec: Recorder, sim=None) -> None:
    for i, item in enumerate(items, 1):
        src = f"，來源：{item.ref_source}" if item.ref_source else ""
        print(f"\n=== 物品 {i}/{len(items)}：{item.name}（參考 {item.ref_g:g} g{src}）===")
        for trial in range(1, args.repeats + 1):
            attempt = 1
            while True:
                tag = f"[{item.name} 第 {trial}/{args.repeats} 次" + (f"，重做 {attempt - 1}" if attempt > 1 else "") + "]"
                if sim is not None:
                    sim.set_load_g(random.gauss(0, 0.2))  # simulated zero drift
                ask(f"{tag} 清空秤面，按 Enter：")
                empty = stable(scale, args.timeout)
                if sim is not None:
                    sim.set_load_g(sim.load_g + item.ref_g * 1.002 + random.gauss(0, 0.3))
                ask(f"{tag} 放上「{item.name}」，放在秤面中央，手離開後按 Enter：")
                loaded = stable(scale, args.timeout)
                t = Trial(item.name, item.ref_g, trial, attempt, empty.weight_g, loaded.weight_g)
                rej = len(empty.rejected_raw) + len(loaded.rejected_raw)
                print(f"  空秤 {t.empty_g:+.2f} g，量得 {t.measured_g:.2f} g，誤差 {t.error_g:+.2f} g"
                      + (f"，剔除樣本 {rej}" if rej else ""))
                redo = ask("  按 Enter 接受；輸入 r 重做這次（例如碰到秤）：").lower() == "r"
                if redo:
                    rec.add(replace(t, accepted=False), empty, loaded)
                    attempt += 1
                    continue
                rec.add(t, empty, loaded)
                break


def print_summary(summary: dict) -> None:
    def fmt(m):
        if not m["n"]:
            return "（沒有資料）"
        return (f"n={m['n']}  MAE={m['mae_g']:.2f}  RMSE={m['rmse_g']:.2f}  "
                f"最大誤差={m['max_abs_error_g']:.2f}  偏差={m['bias_g']:+.2f} g")
    print("\n==== 結果（只計接受的量測；net = 每次先量空秤再相減）====")
    for name, s in summary["by_item"].items():
        print(f"{name}（參考 {s['ref_g']:g} g，平均量得 {s['mean_measured_g']:.2f} g）：{fmt(s['net'])}")
    print(f"全部 net：{fmt(summary['overall']['net'])}")
    print(f"全部 abs（不扣空秤，含零點漂移）：{fmt(summary['overall']['abs'])}")
    if summary["redone_trials"]:
        print(f"重做 {summary['redone_trials']} 次（保留在原始資料，不計入結果）")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> int:
    args = parse_args(argv)
    config = StabilityConfig(tolerance_g=args.tolerance_g)

    try:
        items = [parse_item(s) for s in args.item] or ask_items()
    except ValueError as e:
        print(f"參數錯誤：{e}", file=sys.stderr)
        return 1
    except Quit:
        return 0
    if not items:
        print("沒有參考物品，結束。")
        return 0
    if len(items) < 4:
        print(f"提醒：只有 {len(items)} 個物品，組長建議 4～5 個。")

    meta = {
        "test": "E1 food scale accuracy",
        "started_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "mode": "simulate" if args.simulate else "hardware",
        "dt_gpio": args.dt, "sck_gpio": args.sck,
        "repeats": args.repeats, "stability": config.__dict__,
        "items": [i.__dict__ for i in items],
    }

    if args.simulate:
        if args.seed is not None:
            random.seed(args.seed)
        sim = SimulatedHX711(seed=args.seed)
        cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
        meta["calibration"] = {"offset": cal.offset, "counts_per_gram": cal.counts_per_gram}
        rec = Recorder(args.output_dir, meta)
        print("模擬模式：不會使用任何 GPIO。")
        return finish(rec, lambda: run(Scale(sim, cal, config), items, args, rec, sim=sim))

    cal_path = args.calibration.expanduser()
    cal = Calibration.load(cal_path)
    cal.check_pins(args.dt, args.sck)
    meta["calibration"] = {"file": str(cal_path), "sha256": file_sha256(cal_path),
                           "offset": cal.offset, "counts_per_gram": cal.counts_per_gram,
                           "calibration_weight_g": cal.calibration_weight_g}
    try:
        ensure_pins_free([args.dt, args.sck])
    except (PinBusyError, FileNotFoundError, OSError) as e:
        print(f"停止：{e}\n請不要重試或強制釋放腳位，回報 pi。", file=sys.stderr)
        return EXIT_REPORT_TO_PI

    rec = Recorder(args.output_dir, meta)
    try:
        with HX711(dt=args.dt, sck=args.sck) as adc:
            print(f"硬體模式：DT=GPIO{args.dt}, SCK=GPIO{args.sck}")
            return finish(rec, lambda: run(Scale(adc, cal, config), items, args, rec))
    except HX711Timeout as e:
        print(f"停止：{e}", file=sys.stderr)
        finish(rec, None)
        return 1
    except Exception as e:  # lgpio.error (busy / permission) lands here
        if type(e).__module__.startswith("lgpio") or "busy" in str(e).lower():
            print(f"GPIO 錯誤：{e}\n請不要重試或強制釋放腳位，回報 pi。", file=sys.stderr)
            finish(rec, None)
            return EXIT_REPORT_TO_PI
        raise


def finish(rec: Recorder, body) -> int:
    try:
        if body:
            body()
    except (Quit, KeyboardInterrupt, EOFError):
        print("\n提前結束，已量測的資料都已保存。")
    summary = rec.write_summary()
    if rec.trials:
        print_summary(summary)
    if rec.paths:
        print("\n輸出檔案：")
        for p in rec.paths.values():
            print(f"  {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
