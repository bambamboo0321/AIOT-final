# Experiments — E1–E5

| ID | 測試 | 主要 Owner |
|---|---|---|
| E1 | HX711 重量精度、穩定性 | A |
| E2 | 飲水候選事件：Weight Delta／FSM／FSM+Confirmation（設計與腳本：[`E2.md`](E2.md)） | A + C |
| E3 | 三人與兩台秤的 Session 歸屬 | C + B |
| E4 | 手動紀錄 vs 半自動紀錄效率 | C + 全員 |
| E5 | ≥30 Agent 工具、數值、來源與安全測試 | B + C |

各實驗請提供資料來源／Ground Truth、測試步驟、可重現計算程式、比較方式與限制。**尚無正式實驗結果；不得填入虛構數據。**

## 資料排除

- [`excluded_sensor_events.txt`](excluded_sensor_events.txt)：模擬器（`backend/api/scripts/simulate_cup.py`）或測試產生的感測事件。分析時以 `sensor_event_id` 排除。
- P1-7 測試帳號（T1–T5，假 Discord ID `9000000000000000xx`）的資料不屬於真實使用者，E1–E4 一律排除。
