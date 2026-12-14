# Hardware — 成員 A

Raspberry Pi 4、兩組 Load Cell + HX711、校正、穩定重量偵測、飲水 FSM、事件緩衝與裝置傳輸。

- 依 [Sensor Event Contract](../contracts/sensor-event.md) 定義輸出。
- 優先實作一組 HX711 讀數，再擴至雙秤。
- 原始重量資料／真實身分資料不得直接提交至 Git。
- 實作前先建立測試方式與 E1/E2 Ground Truth。

**狀態（2026-12-14）**：H3 食物秤（硬體 B）的讀取、穩定判定、Tare 與淨重流程已實作，並有模擬測試。尚未實作：API 傳送、食物品項與營養（屬後端）、飲水 FSM（H2）、雙秤整合（H4）。

## 結構

```text
hardware/
├── smartintake_hw/
│   ├── hx711_driver.py   HX711 讀取（lgpio），腳位由參數傳入；拒絕 GPIO 5／6
│   ├── calibration.py    校正檔讀寫、counts → g、檢查校正檔腳位
│   ├── filters.py        中位數 + MAD 去除異常值，保留被剔除的樣本
│   ├── scale.py          穩定判定、等待穩定重量
│   ├── food_scale.py     食物秤流程：Tare → 放食物 → 穩定淨重
│   ├── gpio_guard.py     執行前以 gpioinfo 確認腳位未被佔用
│   └── simulated.py      模擬 HX711（測試與無硬體時使用）
├── scripts/food_scale_cli.py   互動式食物秤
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
