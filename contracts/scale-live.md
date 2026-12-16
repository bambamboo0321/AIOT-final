# Contract — 秤的即時讀值（Scale Live）

> Draft v0.1｜2026-12-16｜`pi`（與 Claude）｜實作：`backend/api/live.py`、`frontend/web/src/LiveScales.jsx`
> 用途：Web App 顯示兩台秤的即時重量與狀態。**只顯示，不建立、不修改、不確認任何紀錄。**

## 1. Worker → API

`POST /internal/scales/live`（只在 Docker 內網／Pi 本機；Nginx 不轉送 `/internal/*`）

- Header：`X-SmartIntake-Sensor-Key`（與現有感測器入口相同）
- 頻率：約每 0.5 秒一次；也可只在讀值或狀態改變時送
- **失敗就丟掉，不重送、不進 outbox，不得影響讀值迴圈與事件偵測**（timeout 建議 ≤ 1 秒）

```json
{
  "device_id": "water_scale_01",
  "kind": "water",
  "weight_g": 512.3,
  "stable": true,
  "state": "CUP_PRESENT",
  "binding_version": 3,
  "observed_at": "2026-12-16T11:20:00+08:00"
}
```

| 欄位 | 規則 |
|---|---|
| `device_id` | 必填，`[A-Za-z0-9_.:-]{1,64}`；目前用 `devices.device_name`（`water_scale_01`） |
| `kind` | 必填，`water` 或 `food` |
| `weight_g` | 濾波後重量；**被濾掉的異常樣本或不穩定時送 `null`**，不送原始 ADC 值 |
| `stable` | 是否為穩定讀值 |
| `state` | 選填，大寫英數與底線。水秤沿用 `hardware/water_worker/fsm.py` 的狀態；食物秤由 H3 定義 |
| `binding_version` | 選填，H4 綁定版本（除錯用，前端不顯示） |
| `observed_at` | 選填 |

回應：`200 {"status":"ok"}`；Key 錯誤 403；欄位錯誤 422。

## 2. API → 瀏覽器

需登入（Session Cookie）。所有已登入使用者都看得到兩台秤（Web App 決策 W6）。

- `GET /app/api/scales`：快照
- `GET /app/api/scales/live`：Server-Sent Events，內容有變化才送；每 15 秒送 `: ping`；連線最長 10 分鐘後由瀏覽器自動重連（重新檢查登入）

```json
{"scales": [{
  "device_id": "water_scale_01", "kind": "water", "label": "水杯杯墊",
  "online": true, "weight_g": 512.3, "stable": true,
  "state": "CUP_PRESENT", "state_label": "杯子在秤上",
  "owner_name": "bambamboo", "owner_is_me": true, "age_s": 0.4
}]}
```

- `online`：10 秒內有讀值。
- `owner_*`：**由伺服器依裝置綁定查詢**（目前 `devices.current_user_id`，H4 上線後改查 session），不接受 Worker 傳入。

## 3. 狀態顯示

| state | 顯示 |
|---|---|
| `NO_OWNER` | 未綁定使用者 |
| `NEED_BASELINE` | 等待放上杯子 |
| `IGNORE_NEXT_LIFT` | 等待拿走前一位的杯子 |
| `CUP_PRESENT` | 杯子在秤上 |
| `LIFTED` | 拿起中 |
| `SUSPENDED` | 量測暫停中 |
| `EMPTY` | 空秤（食物秤） |
| `SETTLING` | 等待穩定（食物秤） |
| `LOADED` | 秤上有東西（食物秤） |
| 其他 | 原樣顯示 |

## 4. Worker 端建議寫法（水秤）

在每次取得穩定讀值、餵給 `WaterFSM.on_weight()` 之後：

```python
def publish_live(weight, stable, fsm):
    try:
        post("/internal/scales/live", {
            "device_id": DEVICE_ID, "kind": "water",
            "weight_g": weight if stable else None, "stable": stable,
            "state": fsm.state, "binding_version": fsm.version,
        }, timeout=0.8)
    except Exception:
        pass  # display only
```

本機測試：`backend/api/scripts/simulate_live.py`。
