#!/usr/bin/env python3
"""推送模擬的即時重量到 FastAPI，用來在沒有硬體時看 Web App「秤的即時狀態」。

只顯示，不建立任何紀錄。格式見 contracts/scale-live.md。

用法（backend/api，FastAPI 以 ./dev.sh 啟動中）：
  .venv/bin/python scripts/simulate_live.py           # 水杯：放著 → 拿起 → 放回（約 20 秒）
  .venv/bin/python scripts/simulate_live.py --loop    # 重複播放，Ctrl+C 結束
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

API = os.environ.get("SMARTINTAKE_LOCAL_API", "http://127.0.0.1:8000")


def sensor_key():
    for line in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines():
        if line.startswith("SMARTINTAKE_SENSOR_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("backend/api/.env 缺少 SMARTINTAKE_SENSOR_KEY")


KEY = sensor_key()

# (秒數, 重量 g 或 None, 穩定, 狀態)
SCRIPT = [
    (3, 520.0, True, "CUP_PRESENT"),
    (1, 260.0, False, "CUP_PRESENT"),
    (6, 2.0, True, "LIFTED"),
    (1, 300.0, False, "LIFTED"),
    (4, 340.0, True, "CUP_PRESENT"),
    (5, None, False, "CUP_PRESENT"),  # 不穩定的讀值不顯示數字
]


def push(weight, stable, state, kind="water", device_id="water_scale_01"):
    body = {"device_id": device_id, "kind": kind, "weight_g": weight, "stable": stable, "state": state}
    req = urllib.request.Request(
        f"{API}/internal/scales/live", data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "X-SmartIntake-Sensor-Key": KEY},
    )
    urllib.request.urlopen(req, timeout=5).read()


def play():
    for seconds, weight, stable, state in SCRIPT:
        shown = "—" if weight is None else f"{weight:.0f} g"
        print(f"{state:12} {shown:>7} {'穩定' if stable else ''}")
        end = time.time() + seconds
        while time.time() < end:
            jitter = 0 if weight is None or not stable else (time.time() * 7 % 1 - 0.5)
            push(None if weight is None else weight + jitter, stable, state)
            time.sleep(0.5)


if __name__ == "__main__":
    try:
        while True:
            play()
            if "--loop" not in sys.argv:
                break
    except KeyboardInterrupt:
        pass
    print("結束；10 秒沒有新讀值後，Web App 會顯示「離線」。")
