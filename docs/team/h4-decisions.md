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
  - **停用條件（pi，2026-12-16）**：新流程部署到 Pi，H4 驗收矩陣在實機通過，且以 T1–T5 跑完一輪 E3 換人流程無錯誤歸屬後才停用；停用前舊端點保留為備援。停用時舊路徑回 410，不刪程式，期末後再清理。
- 驗收矩陣需新增：「換人後第一次拿起不計」、「暫停→恢復計算」、「差值 < 10 g」、「當天未恢復」；並依 D2／D4 更新 H4-06、H4-07、H4-14、H4-22。
- 水秤狀態機：`feat/h4-water-worker` 的 `hardware/water_worker/`（`fake_server.py` 為假設的伺服器行為）。

## 待 pi-an 決定

- **D3**：食物秤期限與流程（pi-57 建議歸零後 5 分鐘未完成即失敗）。
- 食物秤量測中被換人：同樣「暫停→換回後繼續」，或直接取消並要求重新 Tare。

## 食物秤流程（pi，2026-12-16；取代上方「待 pi-an 決定」的 D3）

食物秤和水秤共用同一個綁定（「換成我」兩台秤同時生效），但**沒有自動事件、沒有暫停／恢復**：每筆紀錄都是本人在 App 按按鈕建立。

### 流程

1. 本人按「換成我」。
2. **吃前記錄**：食物連容器放上秤，App 顯示即時穩定重量，本人按「記錄」→ 建立一筆，存吃前重量（含容器）。
3. **吃後記錄**：吃完把容器（含剩下的）放上秤，在 App 選剛才那筆 →「記錄吃完」→ 存吃後重量。
4. 吃掉的量 = 吃前 − 吃後（容器重量互相抵消，不需要事先歸零）。
5. **標記食物**（可在吃前或吃後做）：
   - 從食品資料庫選 → 後端依重量計算熱量與營養素；
   - 資料庫沒有 → AI 回傳「每 100 g」的熱量與營養素，**後端乘上重量**，紀錄標示「AI 估算」；
   - AI 照片辨識：之後再做（Future Work），MVP 不含。

### 規則

- 只有目前綁定者能按「記錄」；不是綁定者 → 409 `NOT_SCALE_OWNER`，App 提示先「換成我」。吃後記錄時也要是本人綁定（中間別人換過，就再按一次「換成我」）。
- 只使用按下按鈕當下、且晚於本次綁定開始時間的穩定讀值。
- 吃前、吃後是兩次各自的記錄，中間沒有「量測中」狀態，所以別人在中間換人不影響這筆紀錄。
- 一筆紀錄對應一種食物；便當等混合餐點選一個品項（如「雞腿便當」），資料庫沒有就走 AI 估算並標示。
- 熱量與營養素一律由後端計算並保存來源（`database`／`ai_estimate`／`manual`）。網頁顯示「修正熱量」，「熱量」也保存。
- **只算已標記食物、且有吃掉重量的紀錄**；未標記的在 App 提醒本人補。
- **台北時間午夜前沒有吃後重量** → 標記「未完成」，不算進熱量，App 提醒補。補的方式：
  - 選容器種類（鐵碗、玻璃碗、瓷碗、紙盒、便當盒等，用參考重量，標示「估算」）→ 吃掉的量 = 吃前 − 容器重量（視為全部吃完）；
  - 手動輸入容器重量；
  - 容器很輕（如紙盒）選擇忽略 → 吃前重量直接當作吃掉的量；
  - 直接手動輸入吃掉的公克數（標示「手動」）。
- 校正：目前兩台秤誤差在 1 g 內可接受，不需重新校正；E1 精度實驗仍要量測。

## H4 介面決定（pi 授權組員追蹤對話決定，2026-12-16；回覆 PR #11）

- **a. 換人 API 路徑**：採用 `contracts/h4-scales.md` 的四個入口。`owner` 改回傳 `app_users.id`＋顯示名稱，不用實驗用成員代號。
- **b. 「秤現在是誰的」**：併入查詢 API，不另做一支；加 `device_id` 參數，只讀、不鎖資料列（取代 PR #11 審查第 6 點的「唯讀 RPC」寫法）。
- **c. 日界與提醒**：日界為 Asia/Taipei **凌晨 04:00**（12-17 pi 改，與食物補記一致；原為午夜）；10 分鐘提醒從拿起時起算；只提醒仍在拿起中的事件，暫停中的事件不提醒（換人時已通知）。
- **d. 分工**：Worker 以 `event_id`／`request_id` 重送，`device_id` 由設定檔提供（目前只有 `water_scale_01`）；確認私訊由 Worker 發，換人通知與 10 分鐘提醒按鈕由 Discord Receiver 處理。
- **e. Discord 重送**：`request_id` 由 Discord 互動 ID 以 uuid5 產生，同一互動重送得到同一 ID。
- **f. Origin 檢查**：比對設定值（如 `WEBAPP_ORIGIN=https://smartintake.bambamboo.xyz`），不使用後端看到的 `base_url`（經 Cloudflare／Nginx 後為 http，會誤判 403）。
- **g. 正式資料表**：新功能用新資料表（綁定、水秤事件、通知、冪等紀錄），關聯 `app_users.id`；`water_records` 只新增唯一的 `source_event_id` 欄位，不動既有資料。migration PR 須附正式欄位對應表。
- 臨界值：一律以原始差值判斷（9.999 g 不建紀錄）；水秤 Worker 的 FakeServer 也應改為不先取兩位小數。

## 換人按鈕維持一個（pi，2026-12-17）

- 「換成我」維持一個按鈕、兩台秤同步換人，不拆成水／食物兩個。
- Worker 補強：記住每位使用者最後的水杯基準重量；換人後若秤上穩定重量與**新主人自己的最後基準**相差 ≤ 2 g，視為他的杯子沒被動過，直接恢復基準，不套用「換人後第一次拿起不算」。其他情況照原規則。
- 使用規則：要喝水前先換回自己（被換下時會收到 Discord 通知）；展示說明需寫明。
