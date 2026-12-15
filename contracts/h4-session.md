# H4 — 共用 Session、使用者切換與事件歸屬

更新：2026-12-15｜負責：`pi-57`｜版本：Draft v0.1

**狀態：供 H3（`pi-an`）及 Web App／P1-7（`pi`）review 的提案，尚未實作或部署。** 本文件不授權修改正式資料庫、容器或硬體。以下路由、資料表名稱及逾時數值均為草案；確認後另做 migration、Mock 實作與測試 PR。

## 1. 範圍與目前落差

H4 負責同一場域兩台秤的共用使用者、原子切換、事件固定歸屬與查詢；不負責 GPIO、去皮演算法、食物營養計算或 AI 問答實作。

本次依據：

- `main` 的 `997ad08`：水秤 `WaterSensorEvent` 只有事件 ID 與前後重量；`ingest_water_sensor_event()` 在接收時讀取 `devices.current_user_id`，尚未具有事件開始時的 session 快照。
- `origin/feat/web-app` 的 `3782357`：`backend/api/webapp.py` 使用 `si_session` 簽章 Cookie，包含 `uid`、`did`、`exp`；個人資料 API 從登入身分取得使用者。
- `origin/feat/h3-second-scale` 的 `2e9a654`：提供食物秤讀值／去皮與模擬工具，尚未提供 H4 session API。
- [Sensor Event](sensor-event.md)、[Interactions](interactions.md)、[H3 交付](../docs/team/H3-pi-an.md)、[Web App 規劃](../docs/plans/web-app.md)。其他分支僅讀取，未合併或修改。

**風險：**事件先發生、使用者後切換、事件最後上傳時，接收當下的使用者不一定是事件主人。不能只新增兩次 `devices.current_user_id` 更新就宣稱完成 H4。

## 2. 必須成立的不變條件

1. 同一 `station_id` 只有一份權威綁定；水秤與食物秤不得各自寫入 active user。
2. session 變更與版本遞增必須在同一資料庫交易完成。事件開始與切換必須競爭同一場域鎖。
3. 已接受的事件，`owner_user_id`、`session_id`、`session_version`、`device_id` 永遠固定；重送、確認、切換均不得重新指定主人。
4. 身分由可信驗證取得；使用者輸入、LLM、Sensor 的 `user_id` 都不是授權來源。
5. 無法確定歸屬時不產生個人健康紀錄；保留異常事件，不能補套「目前使用者」。
6. 秤的 active user 不等於查詢者。個人飲水／飲食／Agent 查詢一律依查詢者授權。
7. 切換成功表示資料庫權威狀態已提交，不表示離線硬體已收到通知；硬體未取得有效版本時不得開始可記錄的事件。

## 3. 名稱與身分

| 名稱 | 意義／來源 |
|---|---|
| `station_id` | 兩台秤所在場域的 UUID；由伺服器配置，MVP 一個場域 |
| `device_id` | `devices.id` UUID；顯示名稱 `water_scale_01`、提議 `food_scale_01`，不能拿名稱代替 UUID |
| `user_id` | `app_users.id` UUID；不是 Pi 帳號，也不是 Discord ID |
| `discord_user_id` | Discord snowflake 字串；從已驗證的 Discord interaction 或 OAuth 身分取得 |
| 登入 session | Web 的 `si_session`，決定「誰正在操作／查詢」；登出不自動切換或釋放秤 |
| 量測 session | 本文件 `session_id`，決定「此段時間兩台秤綁定誰」；更換使用者時產生新 UUID |
| `session_version` | 場域單調遞增的整數，跨 session 不歸零；防止過期操作及 U1→U2→U1 的 ABA 問題 |
| `event_id`／`request_id` | 客戶端產生 UUID，重試須沿用原 ID；伺服器保存冪等結果 |

兩台秤皆由 `device.station_id` 取得相同綁定。`devices.current_user_id` 若因舊 API 必須保留，只能是同一交易維護的相容投影；不得成為另一個權威來源。

## 4. MVP 操作政策（待 review）

| 情境 | 建議行為 |
|---|---|
| 首次使用／未綁定 | 場域 `unbound`、version 0，不接受可歸屬事件 |
| 切換使用者 | 場域成員只能「切換為我自己」；不提供代選他人的功能 |
| 是否可接手他人的閒置 session | 可以，但需明確確認；確認請求攜帶看到的 `expected_version` |
| 已綁定自己 | 回傳 `unchanged`，不新增 session、不遞增版本 |
| 任一秤正在量測 | 回傳 `409 MEASUREMENT_IN_PROGRESS`，保持舊綁定；不提供強制搶占 |
| 只有待確認紀錄 | 允許切換；待確認紀錄仍由原主人處理 |
| 釋放秤 | 僅目前主人可操作，兩秤無進行中事件才能釋放；清空 session，版本加一 |
| 斷線／逾時 | UI 顯示未知或離線，不宣稱切換失敗或成功；先查 request 結果 |

MVP 不自動因網頁登出或 inactivity 切換使用者。閒置逾時與管理員強制操作留待後續，避免未協調的自動切換。使用者仍須在物理操作前確認秤目前綁定自己；本協定不能從重量辨識實際操作者。

## 5. 狀態與資料模型草案

| 實體 | 必要欄位／約束 |
|---|---|
| `station_bindings` | `station_id` PK、nullable `active_session_id`、`session_version`、`updated_at`；主人的唯一來源為所指 session |
| `scale_sessions` | `id` PK、`station_id`、`user_id`、`session_version`、`started_at`、nullable `ended_at`；unique(station_id, session_version)，每場域至多一個未結束 session |
| `station_members` | (station_id, user_id) 唯一；決定誰可查看場域與接手使用，不因 OAuth 成功就自動加入 |
| `switch_requests` | `request_id` PK、station、actor、operation、expected_version、canonical payload hash、終態 HTTP code／回應、created_at；與成功切換同交易保存 |
| `measurement_events` | `event_id` PK、device、station、不可變 owner/session/version、type、started_at、expires_at、completed_at、state、payload hash、失敗原因 |
| 飲水／食物紀錄 | `source_event_id` 唯一 FK、owner/session/version 快照、source、record status；營養及重量欄位由原模組維護 |

綁定狀態只有 `unbound` 或 `active`，不持久化一個可能卡住的 `switching`。量測狀態為 `collecting → completed | cancelled | expired`；無可信起點的輸入另記 `quarantined`，不附個人 owner、不進個人統計。

`completed` 表示已取得量測結果；健康紀錄另用 `pending → confirmed | rejected`。兩者不可混用。MVP 感測紀錄先 `pending`，不因重量變化直接認定已飲用／食用；既有正式行為的變動需另外驗收。

每台秤至多一個 `collecting` 事件，但水秤與食物秤可同時量測，必須綁到同一有效 session。事件逾時不等於量測完成，不能形成紀錄。具體 SQL、FK、唯一索引及 RLS 另附 migration 審查。

## 6. 原子切換與並發順序

所有會變更場域、開始／完成／取消量測的交易固定先鎖 `station_bindings`，再鎖事件，避免鎖順序反轉。

1. 驗證操作者及場域成員資格；由可信身分決定切換目標，拒絕 body 的 `user_id`／`target_user_id`。
2. 在資料庫交易中鎖定場域，查 `request_id`。同 actor、場域、操作、payload 的已完成請求回傳原結果，**優先於版本檢查**；不同內容重用 ID 回 409。
3. 檢查 `expected_version == session_version`。不符回 409，要求重新讀取並重新確認，不自動覆蓋新狀態。
4. 切換為同一人直接回 no-op，不更動事件。其他切換／釋放依資料庫時間終止已逾時事件；如果仍有有效 `collecting` 事件，拒絕切換。
5. 關閉舊 session、建立新 session（或釋放為 null）、版本加一，保存結果與稽核，整筆提交。
6. 回傳已提交版本；通知與 UI 更新在提交後進行。通知失敗不回滾權威綁定，客戶端可重新查詢。

只用 Python process lock 不足以處理多個 worker；多次 Supabase REST PATCH 也不是交易。正式版建議由 PostgreSQL function／RPC 封裝，僅允許後端服務角色呼叫，檢查傳入的可信 actor、場域及版本；禁止瀏覽器、匿名角色直接寫表或呼叫寫入 RPC。Mock 必須保留相同交易語意。

並發時，由共同的資料庫鎖建立順序：事件先開始，切換就被 busy 擋下；切換先提交，攜帶舊 version 的事件開始請求就被拒。絕不在重試時把同一次物理量測套成新使用者。

## 7. 事件生命週期與 H3 對接

### 開始、完成與逾時

1. Worker 讀取權威綁定，取得 session/version；快取只能顯示，不能授權新事件。
2. 水秤在偵測到候選拿起時、食物秤在啟動一次 Tare／秤重流程時，先呼叫 `start`，攜帶 event ID 與預期 session/version。伺服器在場域鎖內固定 owner、版本及起點時間。
3. Worker 只有取得成功回應才可繼續該次可記錄的量測。若開始已在實體世界發生但 start 失敗，該次量測隔離；等待回到穩定基準／重新 Tare 後開始新的事件，不能更新版本後重試同一次量測。
4. H3 必須保存 event ID 與開始快照，後續品項選擇、營養計算與確認均引用該事件。其他使用者不能接續舊流程。
5. `complete` 在交易內檢查事件、綁定裝置、狀態、期限與資料。建立紀錄時使用事件保存的 owner，禁止再讀 current user 決定歸屬；完成事件與建立 pending 紀錄須一起提交。
6. 完成後允許切換；原主人之後仍可確認自己的 pending 紀錄。確認只改紀錄狀態，不改 owner。

建議起始 deadline：水秤 120 秒、食物秤 300 秒，以資料庫時間判斷，`now >= expires_at` 即逾時，先不做無限續租。值需由 H3／`pi` 依流程驗證。逾時或取消後，Worker 必須觀察穩定基準／重新 Tare 才能開始新的物理事件；舊 event ID 不可復活。即使清理工作尚未跑，start／complete／switch 都須惰性判斷逾時。

### 斷線、重送與無法確定歸屬

- 沒拿到 start 回應：以同 event ID 查詢／重送。伺服器已接受者回原快照；若查無且版本已變，隔離該量測。不能憑客戶端時間戳重建可信起點。
- 已 start、後斷線：可暫存量測樣本與 event ID；在 deadline 內恢復才能完成。過期資料保留為異常樣本，不建立個人紀錄。
- complete 已提交但回應遺失：相同 payload 重送回原 record ID，即使當下期限已過或使用者已切換也不重建紀錄；同 ID 不同 payload 回 409。
- 開始與完成重送皆先驗證裝置及 ID 所有權，再檢查已保存結果。跨裝置不能取走事件；初期共用 Sensor Key 並不足以辨識實體裝置，正式對接須決定每裝置憑證或可信 gateway 的 allowlist。
- 客戶端 `observed_at` 只供分析，不能覆蓋伺服器排序或 owner。未註冊 start 的舊格式事件不得直接進 H4 個人紀錄。
- 隔離資料與正式紀錄分開保存，保留 reason、原始 event ID、device、接收時間與品質資訊；不得自動猜 owner 或刪掉異常樣本。

## 8. API 草案

所有寫入 JSON 模型拒絕未知欄位；時間使用 ISO 8601／UTC，ID 使用 UUID。對外 actor／target 不從 JSON 取得。

| Method／路徑（尚未存在） | 身分與用途 |
|---|---|
| GET `/app/api/stations/{station_id}/binding` | Web 登入＋場域成員，查權威綁定與版本 |
| POST `/app/api/stations/{station_id}/switch` | 切換為登入者；body `{request_id, expected_version}` |
| POST `/app/api/stations/{station_id}/release` | 原主人釋放；相同 body |
| GET `/app/api/stations/{station_id}/switch-requests/{request_id}` | 僅原操作者查終態結果；查無回 404，不代表未來不能提交，需同 ID 重試確認 |
| GET `/internal/sensor/devices/{device_id}/binding` | 驗證過的裝置查自己場域，不提供個人紀錄 |
| POST `/internal/sensor/events/start` | `{event_id, device_id, event_type, expected_session_id, expected_version, observed_at}`；owner 由後端決定 |
| GET `/internal/sensor/events/{event_id}` | 僅事件所屬裝置查快照／狀態／record ID |
| POST `/internal/sensor/events/{event_id}/complete` | 裝置提交 `{measurement, observed_at}`；water／food measurement schema 另由對接方確認 |
| POST `/internal/sensor/events/{event_id}/cancel` | 所屬裝置提交固定列舉 reason，取消不能刪除紀錄或復活事件 |

Discord `/switch-user` 與 `/scale-status` 為提議指令。Receiver 驗簽後只採用 interaction 中的身分，呼叫同一後端 service；內部 route 名稱待 `pi` 確認。確認按鈕綁 actor、station、version 與 request ID，期限建議 60 秒；過期重新讀取，不可沿用舊確認。

Web 的 Cookie 身分驗證沿用 Web App；新增寫入 endpoint 必須驗證 CSRF token 與受信任 Origin，拒絕不符／缺失者，不能只依賴 UI 或 SameSite。H4 不開放給 LLM Agent 寫入工具。內部憑證與 Supabase key 不下發瀏覽器。

權威 binding 回應範例（全部是假資料；未綁定時 session 與 active_user 為 null）：

```json
{
  "station_id": "00000000-0000-4000-8000-000000000001",
  "state": "active",
  "session_id": "00000000-0000-4000-8000-000000000002",
  "session_version": 8,
  "active_user": {"display_name": "測試者一", "is_self": true},
  "device_ids": [
    "00000000-0000-4000-8000-000000000003",
    "00000000-0000-4000-8000-000000000004"
  ],
  "measurement_in_progress": false,
  "server_time": "2026-12-15T04:00:00Z"
}
```

場域成員可見 active user 顯示名稱與兩秤共用狀態，但不可因此看到其他人的健康紀錄或完整 Discord ID。裝置端另回 session/version，不需 user ID。裝置各自在線／離線狀態應獨立標示，不能以共用 binding 宣稱兩台都在線。

切換回應包含 `request_id`、`outcome: changed|unchanged|released`、`committed_version` 與提交當下的 binding。重播回應是歷史結果；UI 隨後重新 GET binding，避免覆蓋更新版本。不得以網路回應順序判斷版本新舊。

start 首次成功回 201＋事件快照／期限，重送回 200＋同一快照；complete 首次成功回 201＋record ID，重送回 200＋同一 ID；已取消的相同 cancel 回 200，complete／cancel 對既有不同終態回 409。查詢與切換成功回 200。

| HTTP／code | 意義與客戶端行為 |
|---|---|
| 401 `UNAUTHENTICATED` | 登入／裝置驗證失敗；重新驗證 |
| 403 `FORBIDDEN` | 無場域資格、非主人釋放、CSRF 失敗；不能換 ID 繞過 |
| 404 `NOT_FOUND` | 不存在或不屬於查詢者的私有事件／請求／紀錄 |
| 409 `VERSION_CONFLICT` | 舊版本，重新讀取並由人確認新操作 |
| 409 `MEASUREMENT_IN_PROGRESS` | 有進行中量測，保留舊綁定 |
| 409 `UNBOUND` | 尚未綁定，不開始事件 |
| 409 `IDEMPOTENCY_CONFLICT` | 同 ID 不同 actor／內容；不覆寫原結果 |
| 409 `EVENT_STATE_CONFLICT` | 事件過期、已取消、錯誤終態或未經 start |
| 422 `INVALID_PAYLOAD` | 欄位、重量、型別或未知參數錯誤 |
| 503 `TEMPORARILY_UNAVAILABLE` | DB／服務不可用；結果可能未知，同 ID 查詢或重試 |

錯誤 envelope 為 `{error: {code, message, retryable}, request_id}`；僅對已授權成員可附目前版本，不回傳 SQL、憑證或他人紀錄。成功結果及確定性的切換 409 保存在冪等表；暫時性 503 不保存為永久失敗。要在 busy／版本衝突後發起新的操作，需重新確認並使用新 request ID。MVP 不自動清除冪等鍵／事件 ID；後續若訂保留期，仍需保留防重 tombstone。

## 9. 整合與上線邊界

1. 先確認本草案與 schema，再實作 Mac 上的 Mock service，使用合成 U1／U2／U3、兩台模擬秤與可控時鐘；不載入正式 secrets。
2. H3 對接 start／complete／cancel、deadline 與 Tare reset；`pi` 負責水秤 Worker、Discord／Web 身分 adapter、DB 權限與正式部署審查。
3. 舊水秤端點仍在使用「接收時 owner」時，**不得啟用正式使用者切換**。相容欄位雙寫仍無法修補延遲事件歸屬。
4. 由 `pi` 規劃停止新量測、處理既有待送事件、備份、migration、裝置註冊與初始綁定，再協調 Worker／API 切換。未具可信 start 的舊佇列資料隔離，不補標新 owner。
5. 保留原紀錄及已建立的 owner，歷史資料不得批次重歸屬。H4 隔離資料、測試資料與正式紀錄需可區分。
6. 回復時先停用切換及新的 H4 感測寫入，保留 session／事件／冪等與稽核資料；不能退回會把新事件記給錯誤 owner 的舊流程。具體操作由 `pi` 審查，這份草案不執行部署。

## 10. 驗收矩陣（待實作，非已通過結果）

共用合成 U1、U2、U3 與 water／food 兩裝置。並發案例需使用 barrier／可控交易排序，不以 sleep 當作成功證據。

| ID | 情境 | 必須觀察的結果 |
|---|---|---|
| H4-01 | 三人逐一切換，每人各產生兩秤事件 | 3×2 共 6 筆 owner 正確，兩秤 binding/version 一致 |
| H4-02 | U1→U2→U1 | session ID 每次不同，version 單調遞增 |
| H4-03 | 初始 unbound／主人 release | 兩秤均不能開始；release 版本加一 |
| H4-04 | 同人重複切換 | no-op，版本不增加 |
| H4-05 | 兩人以相同版本並發切換 | 一人成功、另一人 409，無部分更新 |
| H4-06 | 任一秤 collecting 時切換 | 409 busy，原 owner 不變 |
| H4-07 | start 與 switch 並發，交換先後順序 | 符合第 6 節兩種結果，無跨 user 量測 |
| H4-08 | 水／食物同時量測 | 同 session，任一未完成就阻止切換 |
| H4-09 | U1 完成 pending 後換 U2，U1 再確認 | 紀錄仍屬 U1；U2 讀取／確認被拒 |
| H4-10 | 重複切換請求及提交後斷線 | 同 request 回原結果，版本只增一次；UI GET 最新狀態 |
| H4-11 | 同 request/event ID 換內容或 actor/device | 拒絕，不覆寫原資料，不洩漏他人結果 |
| H4-12 | start 回應遺失後重試 | 同快照、同期限，不能延長租期 |
| H4-13 | complete 並發／重送／切換後重送 | 同 record ID，只建一筆，owner 固定 |
| H4-14 | deadline 前、相等、之後及清理延遲 | 僅前者可首次完成；過期不形成紀錄，不永久卡住切換 |
| H4-15 | 舊 Worker 過期後續報／未取得 start | 隔離或 409，不能建立新 owner 的紀錄 |
| H4-16 | cancel 與 complete 並發 | 一個終態勝出，不能既取消又建立紀錄 |
| H4-17 | 交易每個寫入階段失敗／程序重啟 | 全部回滾或完整提交，無半份 binding／record |
| H4-18 | DB 不可用／裝置離線／通知失敗 | 不假成功，權威狀態可恢復查詢；讀值可繼續但不亂建紀錄 |
| H4-19 | body 偽造 user ID、OAuth 非場域成員、未驗簽 Discord、CSRF | 均拒絕，綁定及紀錄不變 |
| H4-20 | 切換後三人的 Web／Discord／Agent 查詢 | 始終按查詢者隔離，不按 active user 查資料 |
| H4-21 | 舊版確認按鈕、重送、較舊回應晚到 | 過期拒絕，重送冪等，UI 不倒退版本 |
| H4-22 | Tare 中換人、取消後舊量測繼續、延遲 start | 阻止切換或隔離；新事件須重新建立物理基準 |

每項保存：測試 ID、合成 actor/device、操作序列、輸入／回應、前後版本、事件 owner、紀錄數、預期／實際、pass/fail；不記錄 Cookie、Token 或真實健康資料。Mock 通過後仍需 DB 並發與受控雙秤整合驗收。

## 11. 需要對接方確認的決策

| 決策 | 建議預設 | 確認人 |
|---|---|---|
| D1 場域、兩裝置 ID 與成員清單 | 一場域兩秤，成員資格由後端維護 | `pi` |
| D2 切換權限及 busy 政策 | 只能切換為自己；collecting 拒絕，pending 不阻擋 | `pi`、`pi-an` |
| D3 食物事件起點／期限／reset | Tare 流程開始即固定 owner，300 秒，逾時重新 Tare | `pi-an` |
| D4 水秤起點／期限與舊事件過渡 | 候選拿起時 start，120 秒；舊佇列隔離 | `pi` |
| D5 食物 record 與事件關聯 | source_event_id 唯一、session 快照；秤重 owner 由事件決定，手動食物紀錄依登入者 | `pi-an`、`pi` |
| D6 RPC、裝置認證、Cookie CSRF 與內部路由 | DB 交易；可信裝置範圍；共用 service 與身份 adapter | `pi` |
| D7 Discord／Web 互動文案及待確認期限 | 明確顯示目前使用者／busy；切換確認 60 秒；紀錄確認期限另議，不自動改 owner | `pi`、`pi-an` |

本草案可先供 H4 Mock 與測試設計使用；正式 Contract／migration 合併需受影響成員 review。未收到 review 前，這些預設不可標記為團隊已確認。
