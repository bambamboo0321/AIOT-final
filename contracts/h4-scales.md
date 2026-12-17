# H4 v0.2 共用綁定與換人 API

2026-12-16，供 Web App、Discord Receiver、Worker 對接審查。補充 [情境與交易規格](https://github.com/bambamboo0321/AIOT-final/blob/f377e928c730456eb4bff05c488df0437dc330a8/contracts/h4-session.md)。以下四個入口已在 [本機實驗](../experiments/h4_v2/README.md) 驗證，尚未部署。舊版 /h4 只供測試。

## 身分與請求

| 方法與路徑 | 身分來源 | JSON 欄位 |
| --- | --- | --- |
| GET /app/api/scales/status | Web Session | 可選 query 參數 device_id |
| POST /app/api/scales/switch | Web Session | request_id、expected_version |
| POST /internal/discord/h4/scales/status | 已驗簽的 Receiver | discord_user_id、可選 device_id |
| POST /internal/discord/h4/scales/switch | 已驗簽的 Receiver | discord_user_id、request_id、expected_version |

- Web 換人必須帶唯一的 Origin，與設定 WEBAPP_ORIGIN（例如 `https://smartintake.bambamboo.xyz`，不含路徑或結尾斜線）完全一致。缺少、重複或不符均回 403 INVALID_ORIGIN。不得取用後端 HTTP 網址或代理標頭推測來源。狀態查詢與 Discord 不需 Origin。
- Web 驗證 si_session 簽章與期限，以 uid 對應 app_users.id。實驗以合成 UUID 對應成員。沒有 uid 時不回退到 did。瀏覽器不提供 actor、owner、目標 ID 或內部金鑰。
- Receiver 驗證 Discord 簽章後從互動本人取 17–20 位數字字串 discord_user_id，以 X-SmartIntake-Internal-Key 呼叫內部入口。服務端映射至同一成員。不得使用指令參數指定身分。內部入口不對瀏覽器開放，正式 Receiver 驗簽仍需整合測試。
- 兩端都檢查場域成員。只能切換為本人。request_id 是單次操作的 UUID，expected_version 是畫面上看到的非負整數版本。Discord 重送同一互動須沿用同一 UUID。未列出的 JSON 欄位拒絕。

Web 換人範例，若由 Receiver 呼叫，另加其驗證後的 discord_user_id。

```json
{"request_id":"aa25810b-20f7-4272-817d-15ff2de3b4dc","expected_version":1}
```

兩個 status 入口都可以省略 device_id，或指定 water_scale_01、food_scale_01。兩台秤查詢同一場域，回傳同一個 session；其他裝置回 422。此處只查綁定，不授予食物秤事件寫入權。state 表示 session 狀態（unbound 或 active）。ready、water_state、my_water_state 只描述水秤。

## 共用 200 回應

T1 拿杯，T2 接手後由 T1 查詢的範例。

```json
{
  "outcome":"status", "state":"active", "owner":{"id":"00000000-0000-4000-8000-000000000002","name":"測試使用者 2"}, "version":2,
  "session_id":"323ec727-2864-4838-9518-4b874b2fbf9f",
  "is_mine":false, "ready":false,
  "water_state":"idle", "my_water_state":"suspended"
}
```

- outcome 為 status（查詢）、changed（實際換人）或 unchanged（本人重選）。實際換人立即生效，雙秤共用新 session_id（UUID）與遞增一次的 version。原事件保留 owner 與前重，通知同交易入列。同人重選保留基準及版本。
- 四個入口的 owner 均為 {id, name} 或 null。id 取 app_users.id（UUID），name 取 app_users.display_name，沿用即時重量卡片的欄位。身分比對以 UUID 為準，顯示名稱可以重複。is_mine 表示是否為查詢者。初始 owner、session_id 為 null，version 為 0，is_mine、ready 為 false。
- water_state 表示目前綁定者，my_water_state 表示本人，取值為 idle（閒置）、lifted（拿起中）、suspended（暫停中）。已綁定且 idle、ready=false 時等待水秤基準。原主人換回仍暫停，收到穩定 baseline 才恢復。待確認紀錄不算進行中事件。回應不揭露重量、事件 ID 或 Discord ID。
- 查詢用唯讀交易的單一 SELECT，不鎖資料列、不執行日結；Asia/Taipei 04:00 起，前一水秤日的暫停事件不再顯示，即使排程尚未執行。切換仍在場域鎖內產生快照。換人重送回原快照（含當時的顯示名稱），之後應查詢最新狀態。不得快取個人結果。

| HTTP | detail 或原因 | 用戶端處理 |
| --- | --- | --- |
| 401 | LOGIN_REQUIRED、INVALID_RECEIVER | 檢查登入或內部認證 |
| 403 | NOT_A_MEMBER、INVALID_ORIGIN | 停止請求，核對成員或來源 |
| 409 | VERSION_CONFLICT | 重讀狀態，讓本人重新決定，使用新 UUID |
| 409 | IDEMPOTENCY_CONFLICT | 同 UUID 的人或內容不一致，檢查請求 |
| 422 | FastAPI 欄位驗證錯誤 | 修正輸入 |
| 503 | TEMPORARILY_UNAVAILABLE | 同斷線情境，原 UUID、原內容重試 |

## Sensor 修訂

五個 /internal/sensor 端點的 X-SmartIntake-Sensor-Key 缺漏、空值或錯誤統一回 403，detail 為 Forbidden。裝置白名單仍限 water_scale_01。食物秤只共用綁定，不走水秤事件端點。

complete 與恢復用的 baseline 都用「拿起前重量 − 放回重量」原始差值判定。差值 ≥ 10 g 才建立 pending，無 500 mL 上限。單次感測值仍須在 (0, 10000] g。差值 ≤ 0 時 complete 回 no_record/refill，0 至 10 g 之間回 no_record/out_of_range。兩者在恢復時均回 resumed=null 並更新基準。FakeServer f186359 先取兩位小數，9.999 g 等臨界值可能與本機 API 不同。

## PostgREST 接法（待審，未部署）

四個入口及回應格式維持不變。可選入口 [h4_entry:app](../backend/api/h4_entry.py) 透過既有 db_request 呼叫 h4_status、h4_switch、h4_sensor_read、h4_sensor_write。資料庫錯誤統一轉為 503 TEMPORARILY_UNAVAILABLE。h4_tick 由受信任排程呼叫，只對拿起滿十分鐘且仍為 collecting 的事件建立提醒。換人通知與提醒只入列，尚未接上派送。

詳見 [欄位與授權](../database/h4-fields.md)、[migration](../database/migrations/20261216_h4_sessions.sql) 和 [本機測試](../experiments/h4_v2/postgrest-results.txt)。實驗庫的 schema.sql 與重設工具不得用於正式庫。
