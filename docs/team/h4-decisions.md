# H4 雙秤換人決議（回覆 pi-57 Draft v0.1 D1–D7）

> 決議：`pi`｜2026-12-15｜對應 PR #5（`contracts/h4-session.md` Draft v0.1）
> 原本存在 Claude 專案文件 `SmartIntake-H4-Decisions.md`，2026-12-16 複製到 repo，讓所有人與所有 AI 對話都讀得到。**以本檔為準。**
> 期末前上線（選擇 A）；實機 E3 前若仍不穩定 → 改走 B：以 pi-57 的 Mock＋模擬 E3 展示，正式系統維持單一使用者。

## 同意預設

- **D1**：一個場域、兩台秤；成員為 `pi`、`pi-an`、`pi-57` 與 T1–T5 測試帳號，由 `pi` 以 SQL 維護。
- **D5**：秤重紀錄以 `source_event_id` 唯一對應事件；手動紀錄依登入者。
- **D6**：寫入以 PostgreSQL function（RPC）在單一交易完成。裝置認證採「可信 gateway」：兩台秤由同一台 Pi 的 Sensor Worker 管理，一把 Worker 金鑰＋`device_id` 白名單。
- **D7**：MVP 先做 Discord `/switch-user`、`/scale-status`，Web App 按鈕之後再加。

## 修改：D2 換人政策

- 量測中**可以**換人（不再回 409 `MEASUREMENT_IN_PROGRESS`）。
- 換人只能「換成自己」，由本人在 App／Discord 操作，立即生效。
- 被換下的人的進行中水秤事件改為 **暫停（suspended）**：保留 owner 與拿起前重量，不使用換人後的任何讀值。
- 每次換人都通知被換下的人（Discord）：誰、什麼時間換人、哪一次量測被暫停。
- 新使用者等秤上重量穩定，以該讀值作為自己的新基準，之後的事件才歸屬新使用者。

## 修改：D4 水秤期限

- 偵測到拿起時開始事件並固定 owner；**不設自動作廢**。
- 拿起超過 10 分鐘未放回 → Discord 提醒本人「還在用嗎？」（還在用／取消這次）。
- **暫停事件的恢復**：原主人之後「換成自己」並放回杯子 → 第一個穩定讀值作為放回重量 → 拿起前重量 − 放回重量 → 建立 pending 紀錄送 Discord 確認／拒絕；該讀值同時作為原主人的新基準。
- 差值 < 10 g（含 ≤ 0，例如中間補過水）→ 不建立飲水紀錄，直接作為新基準。**不設上限**（原 500 上限取消）。
- 當天結束仍未恢復的暫停事件 → 標記「未完成」，不建立飲水紀錄；暫停事件不阻擋任何人換人。
- 所有感測紀錄仍需本人確認（重量下降 ≠ 喝水）。

### 範例

1. 14:02 A 拿起杯子（拿起前 450 g）。
2. 14:05 B 換成自己 → A 的事件暫停（保留 450 g）→ 通知 A。B 放上自己的杯子，穩定後為 B 的新基準。
3. 15:10 A 換成自己 → 通知 B → A 放回杯子，穩定讀值 300 g → 450 − 300 = 150 ml → 送 A 確認。300 g 為 A 的新基準。

## 補充：水秤 Worker 與 API 的介面（pi，2026-12-16）

### 換人後重新取基準

- 換人時杯子在秤上 → 換人後的第一次拿起不算喝水（視為拿走舊杯子），之後第一個穩定放上的重量 = 新使用者的基準。
- 換人時杯子已被拿起 → 下一個穩定放上的重量 = 新使用者的基準。
- 送出基準時，如果新使用者有暫停中的事件，用這個重量完成那個事件（D4 恢復規則）。

### Worker 需要的 API

| 端點 | 內容 |
|---|---|
| `GET /internal/sensor/devices/{device_id}/binding` | → `{state, session_id, session_version}`；Worker 每 5 秒查一次，版本變了就重新取基準 |
| `POST /internal/sensor/events/start` | `{event_id, device_id, event_type:"drink_candidate", expected_session_id, expected_version, weight_before_g, observed_at}` → 201 事件快照；409 `UNBOUND`／`VERSION_CONFLICT`／`NO_BASELINE` |
| `POST /internal/sensor/events/{event_id}/complete` | `{weight_after_g, observed_at}` → `{outcome:"pending", record_id, amount_ml, recipient_discord_id}` 或 `{outcome:"suspended"}` 或 `{outcome:"no_record", reason}` |
| `POST /internal/sensor/devices/{device_id}/baseline` | `{request_id, expected_version, weight_g, observed_at}` → `{resumed:null}` 或 `{resumed:{event_id, record_id, amount_ml, recipient_discord_id}}` |
| `GET /internal/sensor/events/{event_id}` | 事件狀態與 `recipient_discord_id`（拿起超過 10 分鐘時 Worker 查詢後發提醒） |

- 認證：沿用 `X-SmartIntake-Sensor-Key`，加上 `device_id` 白名單；Key 錯誤回 **403**。
- 冪等：start／complete／baseline 用同一個 `event_id`／`request_id` 重送要回原結果。
- Discord 確認私訊由 Worker 用回傳的 `recipient_discord_id` 發送；換人通知、10 分鐘提醒的按鈕由 Discord Receiver 處理。
- 新流程上線後，現有 `/internal/sensor/water-event-for-discord` 停用（由 `pi` 決定時間點，在那之前不要動）。
- 驗收矩陣需新增：「換人後第一次拿起不計」、「暫停→恢復計算」、「差值 < 10 g」、「當天未恢復」；並依 D2／D4 更新 H4-06、H4-07、H4-14、H4-22。
- 水秤狀態機：`feat/h4-water-worker` 的 `hardware/water_worker/`（`fake_server.py` 為假設的伺服器行為）。

## 待 pi-an 決定

- **D3**：食物秤期限與流程（pi-57 建議歸零後 5 分鐘未完成即失敗）。
- 食物秤量測中被換人：同樣「暫停→換回後繼續」，或直接取消並要求重新 Tare。
