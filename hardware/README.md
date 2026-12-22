# Hardware — 成員 A

Raspberry Pi 4、兩組 Load Cell + HX711、校正、穩定重量偵測、飲水 FSM、事件緩衝與裝置傳輸。

- 依 [Sensor Event Contract](../contracts/sensor-event.md) 定義輸出。
- 優先實作一組 HX711 讀數，再擴至雙秤。
- 原始重量資料／真實身分資料不得直接提交至 Git。
- 實作前先建立測試方式與 E1/E2 Ground Truth。

**狀態（2026-12-16）**：H3 食物秤（硬體 B）的讀取、穩定判定、Tare 與淨重流程已實作，並有模擬測試。即時重量推送（`live.py`、`food_scale_live.py`）已完成，尚未常駐部署。食物紀錄、營養計算屬後端（[`contracts/food.md`](../contracts/food.md)）。

## 結構

```text
hardware/
├── smartintake_hw/
│   ├── hx711_driver.py   HX711 讀取（lgpio），腳位由參數傳入；拒絕 GPIO 5／6
│   ├── calibration.py    校正檔讀寫、counts → g、檢查校正檔腳位
│   ├── filters.py        中位數 + MAD 去除異常值，保留被剔除的樣本
│   ├── scale.py          穩定判定、等待穩定重量
│   ├── food_scale.py     食物秤流程：Tare → 放食物 → 穩定淨重
│   ├── live.py           即時重量推送：EMPTY／SETTLING／LOADED、查 H4 綁定版本、POST /internal/scales/live
│   ├── gpio_guard.py     執行前以 gpioinfo 確認腳位未被佔用
│   ├── accuracy.py       E1 精度測試：MAE、RMSE、最大誤差
│   └── simulated.py      模擬 HX711（測試與無硬體時使用）
├── scripts/food_scale_cli.py   互動式食物秤
├── scripts/food_scale_live.py  即時重量推送給 FastAPI（Web App 秤卡片）
├── scripts/food_scale_accuracy.py   E1 精度測試（互動式）
├── config/food_scale.example.json
└── tests/                      unittest，不需要硬體
```

## 測試（任何電腦，不需安裝套件）

```bash
cd hardware
python3 -m unittest discover -s tests -v
```

## 執行

無硬體（模擬，不使用 GPIO）：

```bash
python3 hardware/scripts/food_scale_cli.py --simulate
```

Pi 上的硬體 B（GPIO 17／27）。執行前請遵守 `docs/team/onboarding.md`（`team-docs` branch）的硬體規則：

```bash
python3 hardware/scripts/food_scale_cli.py \
  --calibration ~/h3-hardware-b/config/food_scale_calibration.json \
  --output-dir /srv/smartintake/shared/h3
```

- 程式啟動時會先執行 `gpioinfo`；GPIO 17／27 若已被佔用會直接停止，不會重試。
- 校正檔記錄的腳位與 `--dt`／`--sck` 不符時會拒絕執行。
- 測完按 Ctrl+C 或輸入 `q` 結束，GPIO 會釋放。不要讓它常駐執行。

## 即時重量推送（給 Web App）

格式見 [`contracts/scale-live.md`](../contracts/scale-live.md) 與 [`contracts/food.md`](../contracts/food.md) 第 2 節。只負責顯示：程式不判斷吃前／吃後，也不建立紀錄；使用者在 App 按「記錄」時，由後端取當下的穩定讀值。

- 每約 0.5 秒讀一次（5 個樣本取中位數）；最近 3 次讀值一致才算穩定，穩定後送濾波後的毛重，不穩定時 `weight_g` 送 `null`。
- 零點追蹤：空秤（穩定、|讀值| < `--empty-g`）持續 `--zero-track-s` 秒（預設 10，0 = 關閉）就歸零，累計上限 30 g；規則見 `contracts/food.md` 第 2 節。
- `state`：`EMPTY`（穩定且毛重 < `--empty-g`，預設 5 g）、`SETTLING`（不穩定）、`LOADED`（穩定且有東西）。
- 每 5 秒查一次 `GET /internal/sensor/devices/{device_id}/binding`，把 `session_version` 當 `binding_version` 一起送；查詢失敗或未綁定送 `null`，不沿用舊版本。
- 送出失敗就丟掉，不重送，單次最多等 1 秒，不影響讀值。值沒變時最多每 0.5 秒送一次。
- Sensor Key 從環境變數或 `--env-file` 的 `SMARTINTAKE_SENSOR_KEY` 讀取，不會印出。

```bash
# 不需要硬體也不需要 API：印出會送的 JSON（模擬一份便當：空秤 → 612 g → 拿走 → 227 g）
python3 hardware/scripts/food_scale_live.py --simulate --dry-run

# 真秤，只印不送（Pi，GPIO 17／27）
python3 hardware/scripts/food_scale_live.py \
  --calibration ~/h3-hardware-b/config/food_scale_calibration.json --dry-run --readings 20

# 真秤推送到 Pi 本機 API（預設 http://127.0.0.1:18081）
python3 hardware/scripts/food_scale_live.py \
  --calibration ~/h3-hardware-b/config/food_scale_calibration.json \
  --env-file ~/h3-hardware-b/config/live.env
```

測試紀錄（2026-12-16）：Mac（Python 3.9）與 Pi（Python 3.13）43 個 unittest 通過；模擬模式對本機假 API 實際送出 35 筆（46 次讀值，未變化的有節流），錯誤金鑰（403）與伺服器關閉都只計入 dropped、不中斷；Pi 真秤 `--dry-run` 12 次讀值正常，空秤穩定讀到約 −6.5 g（零點偏移，見下方）。

未完成／待確認：

- 常駐執行（systemd 等）由 `pi` 決定，目前只手動執行測試。
- 正式 API 的綁定查詢目前只接受 `water_scale_01`，查 `food_scale_01` 回 403，所以 `binding_version` 會是 `null`。兩台秤共用同一個綁定，可暫時加 `--binding-device-id water_scale_01`，或請 `pi-57` 開放 `food_scale_01`。
- 空秤讀到約 −6.5 g，表示校正後零點有偏移。吃前－吃後相減不受影響，但「秤上沒東西」的判斷與畫面顯示會受影響；需要重新量零點（只更新 offset）。

## E1 精度測試

每個參考物品重複量 N 次（預設 5）：每次先量空秤、再放物品，量得 = 放物品 − 空秤。結束時列出每個物品與全部的 MAE、RMSE、最大誤差、偏差。

```bash
python3 hardware/scripts/food_scale_accuracy.py \
  --calibration ~/h3-hardware-b/config/food_scale_calibration.json \
  --output-dir /srv/smartintake/shared/h3 \
  --item "物品A=123.4@另一台秤 0.1 g" --item "物品B=…@…"
```

- 參考重量必須來自可信的來源（另一台可信的秤、標準砝碼），用 `@來源` 記下來。用這台秤自己量的值當參考沒有意義。
- 不給 `--item` 時會逐一詢問。量完一次可以輸入 `r` 重做（例如碰到秤），重做的資料保留在原始檔，標 `accepted=false`，不計入結果。
- 每量完一次就寫檔，中途按 `q` 或 Ctrl+C 結束，已量的資料不會遺失。
- 輸出：`accuracy_<時間>.jsonl`（每次量測，含原始 counts 與被剔除的樣本）、`.csv`（表格）、`_summary.json`（結果＋校正檔路徑與 SHA-256）。
- `net` 是每次扣掉空秤後的誤差（與食物秤歸零流程相同）；`abs` 只用校正檔的 offset，包含零點漂移。
- 無硬體：`python3 hardware/scripts/food_scale_accuracy.py --simulate --item A=100 --item B=250`

## 參數（皆可設定，預設值未經硬體 B 驗證）

| 參數 | 預設 | 來源 |
|---|---|---|
| 每次讀值樣本數 | 5（間隔 0.12 s） | 沿用 `hx711_live.py` |
| 穩定容許範圍 `--tolerance-g` | 2.0 g | 沿用 `hx711_live.py` |
| 穩定視窗 | 連續 3 次讀值 | Illustrative，待 E1 實驗調整 |
| 異常值門檻 | `max(250, 8 × MAD)` counts | 沿用快照腳本 |
| 淨重接近 0 的警告 | ±2.0 g | Illustrative |
| 等待穩定逾時 `--timeout` | 15 s | Illustrative |

## 量測輸出（草案）

每次量測輸出一筆 JSON，`--output-dir` 時寫入 `food_measurements_<日期>.jsonl`：

```json
{"measurement_id": "meas_…", "device_id": "food_scale_01",
 "measured_at": "2026-12-14T22:00:00+08:00", "event_type": "food_weight_measured",
 "tare_g": 120.0, "gross_g": 265.0, "net_g": 145.0, "sensor_quality": "stable",
 "warnings": [], "rejected_samples": 0}
```

以上數值為示意。欄位是提議，**不是已定案的 API**；食物紀錄的 Contract 由後端盤點後提供，屆時再新增 API adapter。

## 已知結果

- 2026-12-14 raw 測試（硬體 B）：空載 8 筆範圍約 90 counts（約 ±0.25 g）；約 145 g 物品換算 145.7 g。剛開始量測時零點可能尚未穩定，因此 Tare 一律等待穩定後才取值。
