# H4 水秤 Worker（開發中，尚未部署）

依 `contracts/h4-session.md` v0.2 與 `pi` 的 H4 決議，把水秤從「放回時才送、API 以接收當下的使用者決定歸屬」改成「拿起時就登記、歸屬在拿起當下固定」。

**狀態（2026-12-16 晚）**：狀態機、API client、outbox 重送、Discord 確認私訊已完成。單元測試 23 項通過；以 pi-57 的 H4 實驗 API（`feat/h4-water-resume` `7b95da8`，FastAPI＋暫存 PostgreSQL）端對端跑 7 個情境全部通過。**尚未接 HX711、尚未部署**；Pi 上正在運作的 `hardware/scripts/hx711_auto.py`、`sensor_bridge.py` 不受影響。

## 檔案

| 檔案 | 內容 |
|---|---|
| `fsm.py` | 純邏輯狀態機：吃穩定重量與綁定版本號，輸出要送給 API 的動作 |
| `client.py` | 五個 `/internal/sensor` 端點；5xx／429／斷線 → `Unavailable`（稍後重送），4xx → `ApiError`（不再重送） |
| `outbox.py` | 磁碟上的先進先出佇列（目錄 700、檔案 600）：依序送，遇到斷線就停，確保 `complete` 不會比 `start` 先到；被拒的移到 `dead/` 保留分析；重開機後繼續 |
| `discord_dm.py` | 確認私訊（按鈕 `si:confirm:{record_id}`／`si:reject:{record_id}`，沿用現行 Receiver）；同一 `record_id` 只送一次（重開機後也記得） |
| `runner.py` | 主迴圈：每 5 秒查綁定、每 10 秒重送；讀值來源 `--replay 檔案` 或 `--reader 模組:函式` |
| `fake_server.py` | 測試用的記憶體伺服器 |
| `tests/test_fsm.py`、`tests/test_runtime.py` | 單元測試（不需安裝套件） |
| `tests/lab_check.py` | 端對端：對 pi-57 的實驗 API（需 psycopg、fastapi、httpx、PostgreSQL） |

## 資料流程

1. 穩定讀值 → `WaterFSM` → 動作（baseline／start／return）。
2. 動作轉成 API 請求放進 `data/api/pending/`，立刻嘗試送出。
3. `complete` 回 `pending`、或 `baseline` 回 `resumed` → 確認私訊放進 `data/discord/pending/`，送給 API 回傳的 `recipient_discord_id`。
4. `start` 被拒（`UNBOUND`／`VERSION_CONFLICT`／`NO_BASELINE`）→ 這次拿起隔離；之後的 `complete` 也會被拒，兩筆都留在 `dead/`。
5. 換人通知、10 分鐘「還在用嗎」提醒：伺服器排入通知佇列，由 Discord Receiver 端發送（決定 d），**不在 Worker**。

## 端對端情境（lab_check.py，7/7 通過）

| 情境 | 結果 |
|---|---|
| 正常喝水 450 → 300 g | T1 一筆 150 ml pending，一則私訊 |
| T1 拿起中 T2 換人、T2 放 620 g、T1 換回、拿走 T2 杯、放回 300 g | 暫停 → 恢復：T1 150 ml；T2 的杯子不算喝水 |
| API 中斷時拿起、放回 | 兩筆排隊；恢復後依序送出，建立 130 ml |
| 排隊中 Worker 重開 | 新程序送出舊佇列，建立紀錄 |
| 離線時拿起，送達前有人換人 | start 回 `VERSION_CONFLICT`、complete 被拒，不建立紀錄、不送私訊 |
| 400 → 390.001 g（9.999 g） | 不建紀錄；再降到 380.001 g → 10 ml |
| 未綁定 | 不送任何請求 |

## 測試

```bash
# 單元測試（任何電腦，不需安裝套件）
cd hardware && python3 -m unittest discover -s water_worker/tests -t . -v

# 端對端（在 pi-57 的 H4 分支 checkout 根目錄；依 experiments/h4_v2/README.md 安裝套件）
PYTHONPATH=<本 repo>/hardware python3 -m pytest -q <本 repo>/hardware/water_worker/tests/lab_check.py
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

1. 接 HX711：確認 Pi 上 `hx711_auto.py` 的 `read_stable_weight` 參數與回傳（不穩定時回 None），用 `--reader` 接上；先在 Pi 上以 `--replay` 跑一次。
2. 正式 API：pi-57 的 RPC 版（`7b95da8`）合併並部署後，把 `SMARTINTAKE_API_BASE` 指向正式 API；在那之前只能對實驗 API 測。
3. 部署（由 pi 決定時間）：systemd 服務＋EnvironmentFile（`SMARTINTAKE_SENSOR_KEY`、`DISCORD_BOT_TOKEN`）；停用舊服務前先處理舊 outbox（隔離，不補標新 owner）。舊端點停用條件見 `docs/team/h4-decisions.md`。
4. 換人通知與 10 分鐘提醒的發送與按鈕：待指派（Receiver 端）。
