# H4 Discord Receiver 通知派送、提醒按鈕與 `h4_tick` 排程提案

> 狀態：本機開發與隔離 PostgreSQL 驗證完成；未修改正式部署、Pi 或五支 Worker `/internal/sensor/*` API。

## 1. 職責分離

| 通知類型 | 產生來源 | 派送者 | 按鈕 `custom_id` |
|---|---|---|---|
| 換人／事件暫停通知（`kind="switch"`） | `h4_switch` 寫入 `h4.outbox` | H4 Outbox Dispatcher | 無按鈕（純通知） |
| 拿起滿 10 分鐘提醒（`kind="remind"`） | `h4_tick` 寫入 `h4.outbox` | H4 Outbox Dispatcher | `si:h4:continue:{event_id}`、`si:h4:cancel:{event_id}` |
| 飲水待確認私訊（150 mL 等） | Worker `complete`/`baseline` 回傳 | 水秤 Worker（沿用既有流程） | `si:confirm:{record_id}`、`si:reject:{record_id}` |

## 2. 按鈕 `custom_id` 格式與取消／繼續 API

- 延續既有 `water_ui.py` 的 `si:` 前綴慣例：
  - **還在使用**：`si:h4:continue:{event_id}`
  - **取消這次**：`si:h4:cancel:{event_id}`
- 身分驗證與冪等性：
  - Discord Receiver 先驗證 `X-Signature-Ed25519` 與 `X-Signature-Timestamp`，再從 `interaction` 取出 `discord_user_id`（絕不從 `custom_id` 讀取使用者 ID）。
  - `request_id = uuid5(NAMESPACE_URL, f"discord:interaction:{interaction_id}")`，確保 Discord 重送同一互動時結果一致。
- 新增內部 API（認證沿用 `X-SmartIntake-Internal-Key`）：
  - `POST /internal/discord/h4/events/{event_id}/continue` → 呼叫 `public.h4_event_action(did, request_id, event_id, 'continue')`
  - `POST /internal/discord/h4/events/{event_id}/cancel` → 呼叫 `public.h4_event_action(did, request_id, event_id, 'cancel')`
  - 狀態碼：`200`（`continued` / `cancelled`）、`403`（`FORBIDDEN`，非本人或非成員）、`404`（`NOT_FOUND`）、`409`（`EXPIRED`，事件已暫停／已完成／已取消）。

## 3. Outbox 通知派送、重試與防重複機制

1. 透過 `public.h4_outbox_pending(p_limit)` 讀取 `delivered_at IS NULL` 的通知。
2. 過期防護：`kind='remind'` 僅在對應 `h4.water_events.state = 'collecting'` 時回傳；已暫停或已結束的事件不會補發提醒。
3. 派送流程：
   - 依 `recipient_discord_id` 開啟 DM channel 並送出訊息（`remind` 附帶兩個按鈕）。
   - **僅在 Discord 回傳 2xx 後**呼叫 `public.h4_outbox_ack(notice_key)` 寫入 `delivered_at`。
   - 若網路失敗或 5xx／429，不呼叫 `ack`，留待下次排程重試。
   - `notice_key`（如 `switch:{version}`、`remind:{event_id}`）為主鍵，保證同事件不會重複入列；`h4_outbox_ack` 為冪等更新。

## 4. `h4_tick` 排程方案

推薦採用 **方案 A（Raspberry Pi `systemd` timer）**，與既有 `smartintake-water-worker.service` 一致且不需額外資料庫擴充：

- **頻率**：每 60 秒執行一次（`OnUnitActiveSec=60s`、`AccuracySec=5s`）。
- **單次執行步驟**：
  1. 呼叫 `POST http://127.0.0.1:18081/internal/h4/tick`（帶 `X-SmartIntake-Internal-Key`，timeout 5s），內部呼叫 `public.h4_tick()` 完成跨日 `expire_paused` 與滿 10 分鐘 `remind` 入列。
  2. 呼叫 `h4_outbox_pending` 並派送待發通知，成功後逐筆 `h4_outbox_ack`。
- **備選方案 B（Supabase `pg_cron`）**：每分鐘執行 `SELECT public.h4_tick();`，Outbox 派送仍由 Pi 端輕量 timer 執行。
- **回滾**：`systemctl disable --now smartintake-h4-tick.timer` 即可安全停用，不影響 Worker 或既有飲水流程。
