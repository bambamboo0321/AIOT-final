#!/usr/bin/env python3
"""模擬水秤（硬體 A）杯墊事件，用於沒有硬體時測試 Web App / Discord 的確認流程。

走的是正式的感測器入口 POST /internal/sensor/water-event（Sensor Key 驗證），
和真正的 Sensor Worker 相同：只會建立 status=pending 的紀錄，等使用者確認或拒絕。
事件會記到「水秤目前綁定的使用者」名下。

用法（在 backend/api，FastAPI 已用 ./dev.sh 啟動）：
  .venv/bin/python scripts/simulate_cup.py            # 列出情境
  .venv/bin/python scripts/simulate_cup.py drink      # 執行一個情境
  .venv/bin/python scripts/simulate_cup.py all        # 依序執行全部情境
  .venv/bin/python scripts/simulate_cup.py cleanup    # 把還沒處理的模擬事件標成 rejected

建立的事件 ID 會永久記在 scripts/.simulated_events（已被 git 忽略）。
後端金鑰沒有 DELETE 權限（刻意不開），所以不刪除紀錄；cleanup 只把仍為 pending 的
模擬事件改成 rejected（不計入飲水量）。整理 E1／E2 實驗資料時，請用這個檔案的
sensor_event_id 排除模擬事件。
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

API = os.environ.get("SMARTINTAKE_LOCAL_API", "http://127.0.0.1:8000")
LOG = Path(__file__).with_name(".simulated_events")

# name: (說明, before_g, after_g, 預期)
SCENARIOS = {
    "drink": ("正常喝一口：杯子 520 g → 340 g", 520, 340, "建立 180 ml 待確認事件"),
    "sip": ("小口：340 g → 315 g", 340, 315, "建立 25 ml 待確認事件"),
    "big": ("大口：500 g → 120 g", 500, 120, "建立 380 ml 待確認事件"),
    "noise": ("雜訊／輕碰：500 g → 495 g", 500, 495, "被拒絕（< 10 ml，422）"),
    "refill": ("倒水進杯子：300 g → 500 g", 300, 500, "被拒絕（重量增加，422）"),
    "pour_out": ("整杯倒掉：800 g → 200 g", 800, 200, "被拒絕（> 500 ml，422）"),
    "replay": ("同一事件重送兩次（網路重試）", 520, 340, "第二次回 created=false，不會重複建立"),
}


def load_env():
    env = {}
    path = Path(__file__).resolve().parent.parent / ".env"
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env()


def http(method, url, headers=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", "Accept": "application/json", **(headers or {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            raw = res.read()
            return res.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, raw.decode(errors="replace")


def supabase(method, table, params, prefer=None):
    url = f"{ENV['SUPABASE_URL'].rstrip('/')}/rest/v1/{table}?{urllib.parse.urlencode(params)}"
    headers = {"apikey": ENV["SUPABASE_SECRET_KEY"]}
    if prefer:
        headers["Prefer"] = prefer
    return http(method, url, headers)


def bound_user():
    _, devices = supabase("GET", "devices", {
        "select": "current_user_id", "device_name": "eq.water_scale_01", "limit": "1",
    })
    if not devices or not devices[0].get("current_user_id"):
        return None
    _, users = supabase("GET", "app_users", {
        "select": "display_name", "id": f"eq.{devices[0]['current_user_id']}", "limit": "1",
    })
    return users[0]["display_name"] if users else "(unknown)"


def send(before, after, event_id=None):
    event_id = event_id or str(uuid.uuid4())
    status, body = http(
        "POST", f"{API}/internal/sensor/water-event",
        headers={"X-SmartIntake-Sensor-Key": ENV["SMARTINTAKE_SENSOR_KEY"]},
        body={"event_id": event_id, "weight_before_g": before, "weight_after_g": after},
    )
    if status == 201:
        with LOG.open("a") as f:
            f.write(event_id + "\n")
    return event_id, status, body


def run(name):
    desc, before, after, expect = SCENARIOS[name]
    print(f"\n▶ {name}：{desc}\n  預期：{expect}")
    event_id, status, body = send(before, after)
    print(f"  結果：HTTP {status} {body}")
    if name == "replay":
        _, status, body = send(before, after, event_id)
        print(f"  重送：HTTP {status} {body}")


def cleanup():
    if not LOG.exists():
        print("沒有模擬紀錄")
        return
    ids = [x for x in LOG.read_text().split() if x]
    for i in range(0, len(ids), 50):
        chunk = ",".join(ids[i:i + 50])
        url = (f"{ENV['SUPABASE_URL'].rstrip('/')}/rest/v1/water_records?"
               + urllib.parse.urlencode({
                   "sensor_event_id": f"in.({chunk})",
                   "source": "eq.sensor",
                   "status": "eq.pending",
               }))
        status, _ = http("PATCH", url, {
            "apikey": ENV["SUPABASE_SECRET_KEY"], "Prefer": "return=minimal",
        }, {"status": "rejected"})
        print(f"將 pending 的模擬事件標為 rejected：HTTP {status}")
    print(f"模擬事件 ID 保留在 {LOG.name}（共 {len(ids)} 筆），整理實驗資料時用來排除。")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "cleanup":
        return cleanup()
    if arg not in SCENARIOS and arg != "all":
        print("情境：")
        for k, (desc, _, _, expect) in SCENARIOS.items():
            print(f"  {k:9} {desc}（{expect}）")
        print("  all       依序執行全部\n  cleanup   把未處理的模擬事件標成 rejected")
        return
    user = bound_user()
    if not user:
        print("水秤 water_scale_01 目前沒有綁定使用者，事件會被拒絕（409）")
    else:
        print(f"水秤目前綁定：{user}（事件會記到這個帳號）")
    for name in (SCENARIOS if arg == "all" else [arg]):
        run(name)
    print("\n到 Web App「今日」或 Discord /water 查看待確認事件（Web App 最多 15 秒刷新）。")


if __name__ == "__main__":
    main()
