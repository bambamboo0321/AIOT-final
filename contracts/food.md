# Food Scale & Food Record Contract (Draft v0.1)

**Owner**：A（`pi-an`，H3）起草，`pi` 確認。**狀態**：討論草案，**尚未實作**。欄位、路徑、錯誤碼都可以改；修改以 PR 提交，`pi` 確認後才合併。

相關文件：[`docs/team/H3-pi-an.md`](../docs/team/H3-pi-an.md) 第 8 節、[`docs/plans/web-app.md`](../docs/plans/web-app.md)、[`interactions.md`](interactions.md)（Food）、[`sensor-event.md`](sensor-event.md)（水秤的對應規則）、`h4-session.md`（PR #5，兩秤共用 session，D3 由本文件第 4.5 節回覆）。

## 0. 這份草案要決定的事

| # | 問題 | 本草案的提議 | 狀態 |
|---|---|---|---|
| F1 | 食物秤怎麼把重量給 Web App | Pi 常駐程式只送「目前毛重＋是否穩定」到 FastAPI，FastAPI 存在記憶體，Web App 讀取 | 待 `pi` 確認 |
| F2 | Tare（歸零）由誰觸發（H3 文件 8.3 的待討論） | **(c) 由後端做虛擬歸零**：Web App 按「歸零」時，後端記下當下的穩定毛重當 `tare_g`。Pi 不需要接收任何指令 | 待 `pi` 確認 |
| F3 | 便當這類吃不完、不能先歸零的餐點 | 新增「吃前／吃後」模式：吃前量總重、吃完量剩下，**吃掉的重量 = 吃前 − 吃後** | 待 `pi` 確認 |
| F4 | 重量由誰提供 | **一律由後端從即時讀值擷取**，前端只送「現在擷取」的指令，不送重量數字 | 待 `pi` 確認 |
| F5 | 紀錄歸屬哪個使用者 | 依 H4 D5：**用秤量的紀錄歸給擷取當下食物秤的綁定者**，且登入者必須就是綁定者才能擷取；沒有用秤（搜尋＋參考份量）的紀錄歸給登入者 | 待 `pi`、`pi-57` 確認 |
| F6 | 量測中換人（H4 D3） | 單一食物：**取消，新主人重新 Tare**；吃前／吃後：**暫停，原主人換回後繼續**；當日未完成標 `incomplete`（見 4.5） | 已在 PR #5 提出，待 `pi`、`pi-57` 確認 |

> 與 H3 文件 8.2 第 4 項的差異：該處建議 Pi 送 `{scale, net_g, stable, tared, ts}`。本草案改為 Pi 只送**毛重**，扣容器在後端完成，原因是 F2：Pi 端不用知道是否已歸零，也就不需要「Web → Pi」的指令通道。

## 1. 資料流程

```
硬體 B（GPIO 17/27）
  → Food Scale Worker（Pi host，常駐）
     每 FOOD_LIVE_INTERVAL_S 秒 POST 一次最新濾波毛重
  → FastAPI  POST /internal/sensor/food-live（Sensor Key）
     只存記憶體，不寫資料庫
  → Web App  GET /app/api/scales/food/live（Session）
     顯示即時重量；使用者按「歸零／吃前／吃後」
  → FastAPI 從記憶體擷取「最新且穩定」的讀值 → 寫入 food_records
  → 使用者選食品 → FastAPI 依 food_catalog 計算營養 → confirmed
```

## 2. Pi → FastAPI：即時讀值

`POST /internal/sensor/food-live`，標頭 `X-SmartIntake-Sensor-Key`（與水秤相同的 `verify_sensor_key`）。

```json
{
  "device_id": "food_scale_01",
  "seq": 18342,
  "observed_at": "2026-12-15T12:30:05.120+08:00",
  "gross_g": 512.4,
  "stable": true,
  "spread_g": 0.6,
  "rejected_samples": 0
}
```

> 此例為假資料。

| 欄位 | 說明 |
|---|---|
| `device_id` | 必須對應 `devices` 中 `device_type = food_scale` 的裝置 |
| `seq` | 遞增序號；後端忽略比已收到更舊的序號（處理重送與亂序） |
| `observed_at` | ISO 8601，含時區 |
| `gross_g` | 校正後的毛重（g），已經過中位數＋MAD 濾波；被剔除的樣本**不會**成為這個值 |
| `stable` | Pi 端的穩定判定（連續 `window` 次讀值差距 ≤ `tolerance_g`，見 PR #2 的 `hardware/README.md`） |
| `spread_g` | 穩定視窗內的最大差距，供除錯與 E1 分析 |
| `rejected_samples` | 這次讀值被 MAD 剔除的樣本數（剔除的原始值保留在 Pi 的本機紀錄） |

回應：`204 No Content`。錯誤：`403`（金鑰錯誤）、`404 unknown_device`、`422`（欄位驗證失敗）。

**規則**

- Worker 推送失敗只記 log，**不得影響讀值、不重試堆積**（下一次讀值會蓋過）。
- 即時讀值**不產生任何紀錄**；只有使用者按下擷取按鈕才寫資料庫。
- 後端超過 `FOOD_LIVE_STALE_S` 秒沒收到讀值，即視為離線。

## 3. FastAPI → Web App：即時重量

`GET /app/api/scales/food/live`（Session）。先用 1 秒 polling；SSE 等水秤的即時重量（Web App 計畫第 5 步）做好後再共用。

```json
{
  "device_id": "food_scale_01",
  "online": true,
  "observed_at": "2026-12-15T12:30:05.120+08:00",
  "age_s": 0.4,
  "gross_g": 512.4,
  "stable": true,
  "tare_g": 244.7,
  "net_g": 267.7,
  "session_version": 7,
  "bound_to_me": true
}
```

- `tare_g`／`net_g`：只在「單一食物」模式歸零後才有值，否則為 `null`。
- `online = false` 時 `gross_g` 等欄位為 `null`，前端顯示「食物秤離線」，不顯示舊數字。
- `bound_to_me`：登入者是不是食物秤目前的綁定者（H4）。`false` 時按鈕停用並提示用 Discord `/switch-user`；即時重量仍可顯示（Web App W6）。

## 4. 量測流程

兩種模式共用 `food_records`（第 6 節），差別在 `weigh_method`。

### 4.1 吃前／吃後（`before_after`，便當、外帶餐）

| 步驟 | 使用者動作 | API | 後端做的事 | 紀錄狀態 |
|---|---|---|---|---|
| 1 | 整份餐（含餐盒）放上秤，按「吃前量」 | `POST /app/api/food/records` `{"weigh_method": "before_after"}` | 擷取穩定毛重 → `weight_before_g` | `weighing` |
| 2 | 吃完，剩下的（含餐盒）放上秤，按「吃完量」 | `POST /app/api/food/records/{id}/after` | 擷取穩定毛重 → `weight_after_g`；`amount_g = before − after` | `pending` |
| 3 | 選食品（或餐點），按「加入紀錄」 | `POST /app/api/food/records/{id}/confirm` `{"food_id": ...}` | 依 `food_catalog` 計算營養並寫入快照 | `confirmed` |

- 吃前和吃後之間可能隔很久，步驟 1 之後秤可以拿去做別的事；`weighing` 狀態的紀錄會在列表上保留，讓使用者稍後按「吃完量」。
- 餐盒重量在相減時抵銷，**不需要知道餐盒多重**。這樣也符合 `DESIGN.md`「不得把未知餐盒毛重當食物淨重」的規則。
- 中途丟棄、倒掉的食物會被算成「吃掉」：畫面上要提示，並允許在確認前修改 `amount_g`（改過後 `amount_basis` 變成 `manual`）。

### 4.2 單一食物（`tare_net`，`interactions.md` 原本的流程）

| 步驟 | 使用者動作 | API | 後端做的事 |
|---|---|---|---|
| 1 | 放容器，按「歸零」 | `POST /app/api/scales/food/tare` | 擷取穩定毛重 → 這台秤的 `tare_g`（記憶體，`FOOD_TARE_TTL_S` 秒後失效） |
| 2 | 放食物，等穩定，按「記錄」 | `POST /app/api/food/records` `{"weigh_method": "tare_net"}` | `amount_g = gross − tare`，寫入 `tare_g`、`weight_before_g = gross` → `pending` |
| 3 | 選食品，按「加入紀錄」 | `POST /app/api/food/records/{id}/confirm` | 同 4.1 |

### 4.3 沒有秤（搜尋＋參考份量）

`POST /app/api/food/records` `{"weigh_method": "none", "food_id": ..., "servings": 1}` → `amount_g = reference_serving_g × servings`，`amount_basis = reference_serving`，直接 `pending`。

### 4.4 共同規則

- **擷取條件**：最新讀值必須 `online`、`stable`，且 `age_s ≤ FOOD_CAPTURE_MAX_AGE_S`；否則回錯誤，前端提示「請等讀值穩定」，**不得退而使用不穩定的值**。
- **前端不送重量**：上面 API 的 body 都沒有重量欄位。唯一例外是確認前手動修改 `amount_g`，此時會標成 `manual`。
- **冪等**：建立紀錄的 POST 帶 `Idempotency-Key` 標頭（UUID）；同一個 key 重送時回傳原本的紀錄，不重複建立。
- **擷取者必須是綁定者**：吃前、吃後、Tare 都要求登入者等於食物秤目前的綁定者（H4 binding），否則回 `409 not_scale_owner`，畫面提示「請先用 Discord `/switch-user`」。網頁不提供切換按鈕（H4 D7）。
- **讀值不跨人**：擷取的讀值 `observed_at` 必須晚於目前 session 的開始時間（H4-15、H4-22），否則視同 `scale_not_stable`。
- 取消：`POST /app/api/food/records/{id}/cancel`（`weighing`／`suspended`／`pending` → `cancelled`）。不提供刪除，與水秤一致。

### 4.5 量測中換人（回覆 H4 D3）

| 模式 | 換人時 | 換回原主人時 |
|---|---|---|
| `tare_net` | 虛擬歸零值立即失效（與 session version 綁定）；還沒按「記錄」就不產生紀錄。新主人要重新 Tare | 不恢復，原主人也要重新 Tare |
| `before_after` | `weighing` → `suspended`，保留 owner、`session_id`／`session_version` 快照與吃前重量 | `suspended` → `weighing`，原主人可以按「吃完量」，只採用換回之後的穩定讀值 |
| 已 `pending` 的紀錄 | 不受影響，仍屬原主人，只有原主人能確認（H4-09） | — |

- **期限**：與 H4 D4 一致，以 Asia/Taipei 日期為界。吃前當天午夜前沒有量吃後的 `weighing`／`suspended` 紀錄標為 `incomplete`，不計入營養、隔天不能復活。
- **提醒**：量吃前之後滿 `FOOD_MEAL_REMIND_MIN` 分鐘提醒本人一次「還要量吃後嗎？」與「取消這次」，不自動作廢。
- 例：12:00 U1 量吃前 620 g → 12:10 U2 換人並用秤（U1 的紀錄 `suspended`，通知 U1）→ 12:40 U1 換回 → U1 量吃後 180 g → 只有一筆 U1 的 `pending`，`amount_g = 440`。

## 5. 查詢

| Method | Path | 說明 |
|---|---|---|
| GET | `/app/api/food/search?q=白飯` | 搜尋 `food_catalog`，回傳名稱、每 100 g 營養、參考份量、來源 |
| GET | `/app/api/food/today` | 今日（Asia/Taipei）`confirmed` 紀錄的四項營養合計與列表，另附 `weighing`／`pending` 待處理清單 |
| GET | `/app/api/food/records/{id}` | 單筆紀錄（只能看自己的） |

`/app/api/food/today` 合計時，缺少某項營養的紀錄要在 `warnings` 標出 `missing_nutrient`，**不可當成 0**（`agent-tools.md` 的缺失 vs 0 規則）。

## 6. 資料表草案

實際 schema 以 `database/migrations/` 的 PR 為準。

### `food_catalog`（食品資料庫，H3 交付第 2 項）

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | uuid PK | |
| `source` | text | 例：`tfda`（衛福部食藥署食品營養成分資料庫） |
| `source_code` | text | 來源資料庫中的編號；`(source, source_code)` 唯一 |
| `source_version` | text | 匯入的資料版本 |
| `name_zh` | text | |
| `category` | text | |
| `kcal_per_100g`、`protein_g_per_100g`、`carb_g_per_100g`、`fat_g_per_100g` | numeric，可為 NULL | 來源沒有的值保持 NULL，不補 0 |
| `reference_serving_g` | numeric，可為 NULL | 參考份量 |
| `reference_serving_label` | text | 例：「一碗」 |
| `imported_at` | timestamptz | |

### `food_records`（食物紀錄，H3 交付第 3 項）

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid → `app_users` | 用秤：擷取時食物秤的綁定者；不用秤：登入者（F5） |
| `session_id`、`session_version` | uuid、int，可為 NULL | 擷取時的 H4 binding 快照（不用秤時為 NULL），之後不變 |
| `device_id` | uuid → `devices`，可為 NULL | 沒有秤時為 NULL |
| `idempotency_key` | uuid，唯一 | |
| `status` | text | `weighing`／`suspended`／`pending`／`confirmed`／`cancelled`／`incomplete` |
| `weigh_method` | text | `before_after`／`tare_net`／`none` |
| `weight_before_g`、`weight_after_g`、`tare_g` | numeric，可為 NULL | 擷取到的原始毛重，保留供追溯與 E1 |
| `amount_g` | numeric，可為 NULL | 吃下（或秤得）的重量；`weighing` 時為 NULL |
| `amount_basis` | text | `scale`／`reference_serving`／`manual` |
| `food_id` | uuid → `food_catalog`，可為 NULL | 確認前可為 NULL |
| `food_name` | text | 確認時的名稱快照 |
| `kcal`、`protein_g`、`carb_g`、`fat_g` | numeric，可為 NULL | 確認時由後端計算的快照：`amount_g × 每 100 g 數值 / 100` |
| `nutrition_basis` | text | `catalog`／`estimated` |
| `nutrition_source` | text | 例：`tfda:<source_code>@<source_version>` |
| `warnings` | jsonb | 例：`["negative_amount", "manual_override"]` |
| `started_at`、`measured_at`、`confirmed_at`、`created_at` | timestamptz | |

**來源標記**（對應 Web App「秤重／參考份量／估算」標籤）：`amount_basis` 說明重量怎麼來，`nutrition_basis` 說明營養怎麼來，兩者分開。例如便當用秤量了吃掉的重量（`scale`），但混合餐沒有可靠的每 100 g 數值，營養就是 `estimated`。

## 7. 待討論

1. **H4 對接**：F5、F6 已在 PR #5 提出。另需確認 Discord 是否也要有 `/food` 流程，以及換人時由誰通知食物秤的暫停事件（水秤是 Discord Receiver）。
2. **同一位綁定者同時多筆**：同一人可以有多筆 `weighing`（例如午餐、點心），但同一時間只有一個虛擬歸零值。
3. **混合餐營養**：`food_catalog` 若沒有合適的「餐點」品項，要用什麼有來源的估算方式？在決定之前，`estimated` 的數值不得由 LLM 產生。
4. **拍照辨識**：維持 Web App 計畫的「未來功能」，本 contract 不含。未來若加入，結果一律標 `estimated`，並需使用者確認。
5. Sensor Key 是否和水秤共用一把，還是每台裝置各一把。

## 8. 可設定參數（皆為 Illustrative，尚未經 E1 驗證）

| 參數 | 草案值 | 說明 |
|---|---|---|
| `FOOD_LIVE_INTERVAL_S` | 0.5 | Worker 推送間隔（H3 文件建議約 2 Hz） |
| `FOOD_LIVE_STALE_S` | 3 | 超過此秒數沒有讀值視為離線 |
| `FOOD_CAPTURE_MAX_AGE_S` | 1.5 | 擷取時讀值的最大年齡 |
| `FOOD_TARE_TTL_S` | 600 | 虛擬歸零的有效時間（換人時也會失效） |
| `FOOD_MEAL_REMIND_MIN` | 60 | 量吃前之後多久提醒一次 |
| `FOOD_MIN_AMOUNT_G` | 2 | 小於此值加 `near_zero` 警告（沿用 PR #2 `FoodScale` 的 `min_net_g`） |
| 穩定判定 `window`／`tolerance_g` | 3／2.0 g | 沿用 PR #2 的 `hardware/README.md` |

## 9. 錯誤碼

`detail` 使用固定字串，方便前端判斷：

| HTTP | `detail` | 情況 |
|---|---|---|
| 409 | `scale_offline` | 超過 `FOOD_LIVE_STALE_S` 沒有讀值 |
| 409 | `scale_not_stable` | 最新讀值不穩定或太舊 |
| 409 | `not_scale_owner` | 登入者不是食物秤目前的綁定者 |
| 409 | `scale_unbound` | 食物秤目前沒有綁定任何人（H4-03） |
| 409 | `not_tared` | `tare_net` 但沒有有效的歸零值 |
| 409 | `invalid_state` | 例：對 `confirmed` 或 `suspended` 紀錄按「吃完量」 |
| 422 | `negative_amount` | 吃後比吃前重（可能放錯東西），紀錄不變，請使用者重量 |
| 404 | `not_found` | 紀錄不存在**或不屬於這個使用者**（不透露是哪一種） |
| 404 | `food_not_found` | `food_id` 不存在 |

## 10. 對 H3 程式（PR #2）的影響

- `hardware/` 的 `Scale`、濾波、校正可以直接重用；新增常駐的 Food Scale Worker，負責推送 `food-live`。
- `FoodScale.tare()`／`measure()` 的本機流程保留給 CLI 測試與 E1 實驗；Web App 流程改由後端做歸零與相減（F2）。
- `food_measurements_*.jsonl` 的 `food_weight_measured` 草案格式不再是上傳格式，只作為本機實驗紀錄。

## Next Action

`pi` 確認 F1–F5 與第 7 節 → 確認後依序：`food_catalog`＋匯入腳本 → `food_records` migration → `food-live` 與 Worker → `/app/api/food/*` → 接 `Food.jsx`。
