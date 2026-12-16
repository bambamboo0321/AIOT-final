# H4 水秤 Worker（開發中，尚未部署）

依 `contracts/h4-session.md` v0.2 與 `pi` 的 H4 決議，把水秤從「放回時才送、API 以接收當下的使用者決定歸屬」改成「拿起時就登記、歸屬在拿起當下固定」。

**狀態（2026-12-16）**：狀態機與模擬伺服器測試完成（13 項）。pi-57 已用同一套情境對 FakeServer 與 FastAPI＋PostgreSQL 各跑 12/12 通過（`experiments/h4_v2/worker-results.txt`）。API client、outbox、與 HX711 讀值的串接，等 pi-57 的 API 定案後再做。Pi 上正在運作的 `hardware/scripts/hx711_auto.py`、`sensor_bridge.py` 不受影響。

## 檔案

| 檔案 | 內容 |
|---|---|
| `fsm.py` | 純邏輯狀態機：吃穩定重量與綁定版本號，輸出要送給 API 的動作 |
| `fake_server.py` | 測試用的記憶體伺服器，實作決議中的伺服器規則（換人暫停、基準恢復、差值計算） |
| `tests/test_fsm.py` | 正常喝水、補水、雜訊、換人、暫停→恢復、當天未恢復、三人輪替等情境 |

## 測試（任何電腦，不需安裝套件）

```bash
cd hardware
python3 -m unittest discover -s water_worker/tests -t . -v
```

## 狀態

| 狀態 | 意義 | 離開條件 |
|---|---|---|
| `NO_OWNER` | 場域未綁定，不記錄 | 綁定 → `NEED_BASELINE` |
| `NEED_BASELINE` | 等新主人的第一個穩定放杯 | 連續 3 次 > 80 g → 送 `baseline` → `CUP_PRESENT` |
| `IGNORE_NEXT_LIFT` | 換人時秤上是前一個人的杯子 | 連續 2 次 < 20 g（拿走舊杯，不算喝水）→ `NEED_BASELINE` |
| `CUP_PRESENT` | 杯子在秤上，持續更新拿起前重量 | 連續 2 次 < 20 g → 送 `start` → `LIFTED` |
| `LIFTED` | 已拿起，事件已登記、歸屬已固定 | 連續 3 次 > 80 g → 送 `return` → `CUP_PRESENT` |

- 版本號改變（有人換人）：`CUP_PRESENT` → `IGNORE_NEXT_LIFT`；`LIFTED` 或其他 → `NEED_BASELINE`。原本的事件由伺服器暫停，Worker 不再送它的任何讀值。
- `start` 被拒（未綁定、版本衝突、沒有基準）→ 這次拿起隔離，放回時不送 `return`。
- 門檻沿用現行 `hx711_auto.py`：放上 80 g、拿起 20 g、放上連續 3 次、拿起連續 2 次。

## 對伺服器的假設（需與 pi-57 的 API 對齊）

- `baseline`：新主人的起點；若該主人有暫停中的事件，以此重量完成它。
- `start`：固定 owner、session 版本、拿起前重量；以 `event_id` 冪等。
- `return`：事件仍在收集中才計算；已暫停則忽略此讀值。
- 原始差值 ≥ 10 g 才建立紀錄、不設上限，與 pi-57 的 H4 v0.2 API（`feat/h4-water-resume` `7a85e0a`）一致。

## 待做

1. API client（對應 `experiments/h4_v2/sensor.py` 的 binding／start／complete／baseline／event 五個端點）與 outbox 重送。
2. 讀值迴圈：沿用 Pi 上的 `read_stable_weight`、`hx711_raw`，每 5 秒輪詢綁定版本。
3. Discord 確認私訊沿用 `sensor_bridge.py` 的做法，收件人取自 API 回傳。
4. 部署：停用舊服務前，先處理 outbox 內的舊事件（隔離，不補標新 owner）。
