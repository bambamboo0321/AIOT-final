# H4 Discord Receiver 通知派送、提醒按鈕與 `h4_tick` 排程

> 沿用 #29 排程與五個 Worker 感測端點。本次通知安全補強僅在本機驗證。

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
   - **僅在 Discord 回傳 2xx 和訊息 ID 後**呼叫 `public.h4_outbox_ack(notice_key)` 寫入 `delivered_at`。
   - 若網路失敗或 5xx／429，不呼叫 `ack`，留待下次排程重試。
   - `notice_key`（如 `switch:{request_id}`、`remind:{event_id}`）為主鍵，保證同事件不會重複入列；`h4_outbox_ack` 為冪等更新。

## 4. 排程與安全補強

- 沿用 #29 的 [timer](../deploy/h4/smartintake-h4-tick.timer) 與 [oneshot service](../deploy/h4/smartintake-h4-tick.service)。開機後 60 秒啟動，之後每 60 秒一輪，AccuracySec=5s，TimeoutStartSec=50。只使用這一組排程。
- 服務在 /home/pi/smartintake/discord-receiver 執行 h4_dispatch.py，沿用 secrets/api.env 與 secrets/discord.env。每輪先 POST /internal/h4/tick，再從 /internal/h4/outbox/pending 取得最多 50 則通知，成功後逐筆 POST /internal/h4/outbox/ack。--dry-run 仍會讀取 API。
- [增量 migration](../database/migrations/20261217_h4_notification_guards.sql) 接在 sessions、notifications 之後，只替換 pending 與 event_action 兩個函式。保留原有 event_cancel、event_continue 回執，僅 service_role 具應用端執行權。派送前過濾非成員及無效的 Discord ID。
- 10 分鐘從 observed_at 起算，只針對 collecting。正常負載下可能多等一個週期。水秤以 Asia/Taipei 04:00 為日界。跨午夜仍可恢復，下一個 04:00 起只將之前未恢復的 suspended 標為 incomplete。04:00 整才暫停的事件屬於新一天。停機後第一輪按資料庫時間補檢，不逐分鐘補跑。監控 service 失敗、未送通知積壓和最舊待送時間。停用 timer 後讓本輪結束，保留 outbox。
- 每次發送使用 notice_key 經 SHA-256 後前 24 個十六進位字元作為 nonce，啟用 enforce_nonce，禁止訊息提及。Discord [Create Message](https://docs.discord.com/developers/resources/message#create-message) 只在近期去重。送出後 ACK 失敗仍保留待送，超過去重時間窗可能重送。此版沒有跨程序互斥鎖，不能保證恰好一次。拒收私訊、權限不足或持續失敗需人工排查，未自動棄置。
- 按鈕採用已驗簽互動的本人 ID。檢查成員後，重送必須符合原本人、事件及動作。其他人回 403，不同內容重用互動 ID 回 409。新操作必須是已送達提醒、當前綁定及原 session 的 collecting 事件。尚未 ACK 或已換人時回 409。查詢後、送達前若發生切換，訊息可能晚到，按鈕仍會重新驗證。

## 5. 取消後放回杯子（Worker 8f6efaa）

按鈕請求包含已驗簽的 discord_user_id 與 request_id。「還在使用」只保留事件，不重複提醒。取消與放回共用綁定列鎖，由先完成的交易決定結果。

| 順序 | API 回應與後續處理 |
|---|---|
| 本人先取消 | cancel 回 200 `{"outcome":"cancelled","event_id":"<uuid>"}`。基準維持 start 清空後的 NULL，不回填拿起前的重量。 |
| 取消後才放回 | `POST /internal/sensor/events/{event_id}/complete` 帶有效 weight_after_g 與 observed_at，回 409 `{"detail":"EVENT_CONFLICT"}`。不建紀錄、不發確認私訊。相同內容重送回原結果，改內容重用事件 ID 回 409 IDEMPOTENCY_CONFLICT。 |
| Worker 收到拒絕 | 將被拒的 return 移至 dead/，不阻塞後續請求。進入 NEED_BASELINE，等下一組穩定重量送 baseline。基準建立前的 start 回 409 NO_BASELINE。建立後使用新 event_id。 |
| 放回先完成 | 新的取消操作回 409 EXPIRED，保留放回後的基準和已產生的紀錄。 |

範例：450 g 拿起後取消，放回 300 g 不計飲水。再次測到穩定的 300 g 才建立新基準。下一次拿起後放回 200 g，只產生一筆 100 mL pending 與一則給本人的確認私訊。

本機測試使用暫存資料庫、合成身分和假 Discord 傳輸。在 repo 根目錄設定 POSTGREST_BIN 指向本機執行檔，再執行以下指令。

```sh
.venv/bin/python -m pytest -v experiments/h4_v2/test_notifications.py experiments/h4_v2/test_notify_rpc.py
```
