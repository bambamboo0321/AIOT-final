# Contract — 食物秤與飲食紀錄（Food）

> Draft v0.2｜2026-12-16｜`pi-an`（H3）與 Claude｜實作：`backend/api/food.py`（第一、二階段：吃前、吃後、查詢、取消、逾期、搜尋、標記、AI 估算、容器種類、補記）＋`database/migrations/20261217_food_rpc.sql`、`20261218_food_tagging.sql`；食物秤 Worker（PR #17，已合併）
> 依據（以這些為準，本檔只補介面細節）：
> - 流程：[`docs/team/h4-decisions.md`「食物秤流程」](../docs/team/h4-decisions.md)（`pi`，2026-12-16，取代 H4 D3）
> - 畫面與 API 清單：[`docs/plans/web-food-ui.md`](../docs/plans/web-food-ui.md)
> - 即時讀值：[`contracts/scale-live.md`](scale-live.md)（`kind: "food"`）
> - AI 估算：`backend/api/nutrition_estimate.py`、[`experiments/food_ai_eval/README.md`](../experiments/food_ai_eval/README.md)「給食物 API 的接法」
> - 食品資料庫：`food_catalog`（PR #14）
>
> v0.1 的虛擬歸零（Tare）、`tare_net`／`before_after` 兩種模式、量測中暫停／恢復都**已刪除**，改成定案的「吃前／吃後」單一流程。`contracts/interactions.md`「Food (MVP)」一節仍是舊流程，請 `pi` 決定是否改成連到本檔。

## 0. 決定狀態

| # | 項目 | 內容 | 狀態 |
|---|---|---|---|
| F1 | 流程 | 換成我 → 吃前記錄 → 吃後記錄 → 吃掉 = 吃前 − 吃後；不需歸零、沒有暫停／恢復 | ✅ `pi` 定案 |
| F2 | 誰能記錄 | 只有目前綁定者；不是 → 409 `NOT_SCALE_OWNER` | ✅ `pi` 定案 |
| F3 | 重量來源 | 後端取「按下當下、晚於本次綁定開始」的穩定讀值；前端不送重量 | ✅ `pi` 定案 |
| F4 | 營養計算 | 一律由後端計算並保存來源 `database`／`ai_estimate`／`manual`；顯示修正熱量，熱量也保存 | ✅ `pi` 定案 |
| F5 | **吃後記錄截止時間** | **提議改成隔天凌晨 04:00**（原定案為午夜），見第 5 節 | ⏳ `pi-an` 提議，待 `pi` 確認 |
| F6 | AI 估算的使用規則 | 資料庫查不到才用；先選生／熟／乾燥；`needs_review` → 使用者確認後才存；酒類走手動 | ✅ `pi` 定案 |
| F7 | AI 估算快取表 | 新表 `food_ai_estimates`，走 migration PR | ⏳ 待 migration PR |
| F8 | 容器參考重量 | `pi-an` 實測 5 種常用容器，記在 `experiments/`；**目前沒有數值** | ⏳ Planned |
| F9 | 食物秤狀態代碼 | 第 2 節 | ⏳ 待 `pi` 確認（`scale-live.md` 要補中文） |
| F10 | 綁定查詢 | 用 `pi-57` 的 H4 查詢 API；需要回傳綁定開始時間，見第 3 節 | ⏳ 待 `pi-57` 確認欄位 |

## 1. 資料流程

```
食物秤 HX711 ─ Pi 食物秤 Worker（濾波、穩定判定、每 5 秒查一次綁定版本）
        │  POST /internal/scales/live（scale-live.md，約 2 Hz，kind=food）
        ▼
FastAPI 記憶體（最新讀值＋received_at）◀── GET /app/api/scales/live（SSE，只顯示）── 瀏覽器
        │  使用者按「記錄」：後端核對綁定 → 取當下穩定讀值 → 寫入
        ▼
Supabase：food_records、food_catalog、food_ai_estimates、food_container_types
```

- 即時讀值只用來顯示，以及在按「記錄」那一刻擷取；**不存歷史讀值**，也不會自動建立紀錄。
- `/app/api/food/*` 的 Session 驗證包裝由 Web App（`pi`）負責。資料表、RPC、營養計算與 AI 估算的呼叫由 `pi-an` 負責（`web-food-ui.md` 第 3 節）。

## 2. 食物秤即時讀值（補充 `scale-live.md`）

格式完全照 `scale-live.md` 第 1 節，食物秤的固定值如下：

| 欄位 | 食物秤 |
|---|---|
| `device_id` | `food_scale_01`（`devices.device_name`，需加進 Worker 的 `device_id` 白名單） |
| `kind` | `food` |
| `weight_g` | 校正後毛重（g），經中位數＋MAD 濾波；不穩定或被濾掉時送 `null` |
| `stable` | Pi 端穩定判定：連續 `window` 次讀值差距 ≤ `tolerance_g`（`hardware/README.md`） |
| `binding_version` | **必填**（`scale-live.md` 是選填）：Worker 最近一次查到的 H4 `session_version`；後端用它排除換人前的讀值 |
| `state` | 下表 |

| state | 條件 | 顯示（建議） |
|---|---|---|
| `EMPTY` | 穩定且毛重 < `FOOD_EMPTY_G`（零點偏移造成的負值也算） | 秤上沒有東西 |
| `SETTLING` | 不穩定 | 等待穩定 |
| `LOADED` | 穩定且毛重 ≥ `FOOD_EMPTY_G` | 穩定 |

**零點追蹤**（12-22 起）：讀值穩定且與零點差距 < `FOOD_EMPTY_G` 持續 `--zero-track-s`（預設 10 秒，0 = 關閉），就把它當新的零點；累計最多偏離校正值 30 g。只有本來就算「空秤」的讀值會被歸零。零點只存在 Worker 記憶體，重啟後回到校正檔的值；一次跳超過 5 g 的偏移不會被追到，要重新校正。

實作：PR #17（`hardware/smartintake_hw/live.py`、`hardware/scripts/food_scale_live.py`）。綁定查詢失敗或未綁定時 `binding_version` 送 `null`，後端第 3 節第 4 步會拒絕擷取。

食物秤不需要 `NO_OWNER` 等狀態：綁定者由伺服器查詢（`scale-live.md` 第 2 節），Worker 也不判斷吃前、吃後。

## 3. 擷取穩定讀值（所有「記錄」按鈕共用）

使用者按「記錄吃前重量」或「記錄吃完」時，後端依序檢查，第一個不通過的就回對應錯誤：

1. 查 H4 綁定（`pi-57` 的查詢 API，以 `device_id=food_scale_01` 查詢）：登入者的 `app_users.id` 必須等於目前綁定者，否則 409 `NOT_SCALE_OWNER`；未綁定也回 `NOT_SCALE_OWNER`（App 一律提示「換成我」）。
2. 記憶體中有 `food_scale_01` 的讀值，且 `now − received_at ≤ FOOD_READING_MAX_AGE_S`，否則 503 `SCALE_OFFLINE`。
3. 讀值 `stable = true` 且 `weight_g` 不是 `null`，否則 409 `NOT_STABLE`。
4. 讀值的 `binding_version` 等於第 1 步查到的 `session_version`，**且** `received_at` 晚於本次綁定開始時間；否則 409 `NOT_STABLE`（換人後還沒有新讀值，App 提示稍候再按）。
5. 毛重 ≥ `FOOD_EMPTY_G`，否則 422 `SCALE_EMPTY`。

需要 `pi-57` 確認：H4 查詢 API 回傳 `owner`（`app_users.id`＋顯示名稱）、`session_id`、`session_version`，以及**綁定開始時間**（例如 `session_started_at`）。如果不打算提供開始時間，只核對 `binding_version` 也能成立：Worker 要先查到新版本，才會送出帶新版本的讀值，這筆讀值一定晚於換人。

寫入時把擷取當下的 `session_id`、`session_version` 存進紀錄，之後不再變動。

## 4. 流程與 API

前端一律不傳使用者 ID、不傳重量、不自己算營養。所有寫入都帶 `request_id`（uuid，前端每次按鈕產生一個；重送沿用同一個）：同一個 `request_id`＋同內容回原結果，內容不同回 409 `REQUEST_CONFLICT`。

### 4.1 吃前記錄

`POST /app/api/food/records` `{"request_id": "…"}`

- 第 3 節擷取 → 建立一筆 `open` 紀錄，`before_g` = 毛重（含容器）。
- 201 回傳整筆紀錄（格式見 4.7）。
- App 接著跳出「標記食物」面板，可略過（`web-food-ui.md` 2.2）。

### 4.2 吃後記錄

`POST /app/api/food/records/{id}/after` `{"request_id": "…"}`

- 紀錄必須是登入者自己的，且狀態是 `open`，否則 404 `NOT_FOUND`／409 `INVALID_STATE`。
- 第 3 節擷取 → `after_g`；`eaten_g = before_g − after_g`。
- `after_g > before_g` → 422 `AFTER_GT_BEFORE`（「重量比吃前多，請確認是同一份」），紀錄維持 `open`。
- `eaten_g = 0` 允許（沒吃），狀態仍改成 `complete`。
- 狀態 → `complete`，`eaten_basis = scale`；已標記食物的話，同時計算營養。
- 吃前與吃後之間別人換過人也沒關係（兩次各自核對）；只要按「吃完」時本人是綁定者即可。

### 4.3 標記食物

可以在吃前、吃後、補記後任何時候做，也可以重新標記。

| 方式 | 請求 |
|---|---|
| 從資料庫選 | `PUT /app/api/food/records/{id}/food` `{"food_id": "…"}` |
| 使用 AI 估算（不改數值） | `PUT …/food` `{"ai_estimate_id": "…"}` |
| 確認／修改 AI 估算的數值，或完全手動 | `PUT …/food` `{"name": "雞腿便當", "per_100g": {"kcal": 180, "protein_g": 9, "fat_g": 7, "carb_g": 20}, "ai_estimate_id": "…（選填）"}` |
| 取消標記（包括撤銷 AI 估算） | `DELETE /app/api/food/records/{id}/food` |

- 後端把「名稱＋每 100 g 數值＋來源」**複製一份存進紀錄**（`food_name`、`per100_*`），之後資料庫或快取改了也不影響舊紀錄。
- `nutrition_source`：選資料庫 → `database`；使用 AI 估算且數值與估算相同 → `ai_estimate`；改過任何數值或手動輸入 → `manual`（有 `ai_estimate_id` 的話保留，供追溯）。
- AI 估算的 `needs_review(est)` 為 True（confidence 不是 high）時，App 必須把數值顯示成可編輯欄位，使用者確認或修改後，用「帶 `per_100g`」那一種請求送出（數值沒改仍記 `ai_estimate`）；後端拒絕只帶 `{"ai_estimate_id"}` 的請求，回 409 `ESTIMATE_NEEDS_REVIEW`。

### 4.4 搜尋與 AI 估算

`GET /app/api/food/search?q=雞腿&limit=20`

- 搜 `food_catalog.name_zh`、`common_names`（包含比對；之後可加 `pg_trgm`）。`q` 去頭尾空白後 1–50 字，否則 422。
- 每筆回傳：`food_id`、`name`、`category`、`per_100g`（`kcal` = `kcal_adjusted_per_100g`，沒有時用 `kcal_per_100g`，並附 `kcal_raw`）、`reference_serving_g`、`quality_flags`、`source: "衛福部食品營養成分資料庫"`。

`POST /app/api/food/ai-estimate` `{"name": "樹豆", "state": "dried"}`

- `state` 必填：`raw`（生）／`cooked`（熟）／`dried`（乾燥）／`na`（不適用，例如飲料、便當）；後端組成 `樹豆（乾燥）` 再呼叫 `estimate_per_100g`。
- 回 200：`{"estimate_id", "name", "per_100g": {kcal, protein_g, fat_g, carb_g}, "confidence", "needs_review", "model", "prompt_version"}`。
- `EstimateRejected` → 422 `{"detail": "ESTIMATE_REJECTED", "reason": "…"}`（`reason` 如 如 `NOT_RECOGNIZED`、`ENERGY_INCONSISTENT`、酒類被擋；`UPSTREAM_*`（Groq 連不上、429、金鑰錯）和沒設 `GROQ_API_KEY` 改回 503 `ESTIMATE_UNAVAILABLE`，不透露原因）；App 改走手動輸入。名稱經 NFKC 正規化（全形括號會變半形）。
- 每位使用者每分鐘最多 `FOOD_ESTIMATE_RATE_PER_MIN` 次實際呼叫 Groq，超過 → 429 `RATE_LIMITED`；命中快取不計次。計數在單一 api 容器的記憶體內，重啟歸零。
- 結果存進 `food_ai_estimates`（主鍵 = 模組的快取鍵 `prompt_version:model:name`），同一名稱不再呼叫 Groq。
- `GROQ_API_KEY` 由 `pi` 放在 Pi 的 secrets，不進程式碼或 GitHub。

### 4.4b 照片辨識候選

`POST /app/api/food/photo-candidates`，body 是原始圖片位元組（`Content-Type: image/jpeg`、`image/png` 或 `image/webp`，不用 multipart）。

- 只回答「這是什麼食物」，不估份量與營養；重量由食物秤量，營養素走 `/search`，查不到才走 `/ai-estimate`。
- 後端用 `FOOD_PHOTO_MODEL`、`FOOD_PHOTO_EFFORT`、`FOOD_PHOTO_PROMPT_VERSION`（`photo-v2`，prompt 內容放在程式碼）呼叫 Groq。照片只在記憶體，不存檔、不寫資料庫、不寫 log。
- 回 200：`{"is_food": true, "candidates": [{"name": "油條", "state": "cooked"}, …], "model", "prompt_version"}`。`candidates` 至多 3 個，名稱已簡轉繁（OpenCC `s2twp`）並去重；`state` 為 `raw`／`cooked`／`dried`。**不回模型的把握程度**：實驗中第 1 名全回 `high`，不能用來分流。
- `is_food` 為 false（照片沒有食物）時回 200 與空陣列，App 提示改用手動搜尋。
- 模型輸出不是合格 JSON（欄位、數量、`state` 不符）→ 422 `{"detail": "PHOTO_REJECTED", "reason": "…"}`，App 改用手動搜尋。
- **使用者一定要點選候選確認**，App 不可依任何分數自動採用；點選後的名稱走 `/search`，查不到才走 `/ai-estimate`（`state` 帶入選的生／熟／乾燥）。
- 圖片超過 `FOOD_PHOTO_MAX_BYTES` → 413 `PHOTO_TOO_LARGE`；格式不符 → 415 `PHOTO_UNSUPPORTED`；每位使用者每分鐘超過 `FOOD_PHOTO_RATE_PER_MIN` 次 → 429 `RATE_LIMITED`；Groq 連不上、429、沒設金鑰 → 503 `ESTIMATE_UNAVAILABLE`。

### 4.5 補記（逾期未完成）

`POST /app/api/food/records/{id}/complete-manually` `{"request_id": "…", "method": "…", "value": …}`

只限自己的 `open` 或 `incomplete` 紀錄。

| `method` | `value` | `eaten_g` | `eaten_basis` |
|---|---|---|---|
| `container_type` | `container_type_id` | `before_g − 參考容器重量`（視為吃完） | `container_type`（顯示「估算」） |
| `container_weight` | 容器重量 g（0 < 值 ≤ `before_g`；等於時 `eaten_g` = 0） | `before_g − value` | `container_weight`（估算） |
| `ignore_container` | — | `before_g` | `ignore_container`（估算） |
| `eaten_g` | 吃掉的量 g（0 ≤ 值 ≤ `FOOD_MAX_EATEN_G`） | `value` | `manual`（顯示「手動」） |

- 算出 `eaten_g < 0` → 422 `NEGATIVE_AMOUNT`。
- 狀態 → `complete`。這時 `after_g` 保持 NULL，從 `eaten_basis` 就能看出是補記的。

`GET /app/api/food/container-types` → `[{id, name, ref_weight_g, source}]`。

### 4.6 查詢、刪除

- `GET /app/api/food/today` → 今天（第 5 節的 `local_date`）的 `complete` 紀錄列表與合計，另外列出：`open`（待完成）、`incomplete`（待補）、未標記食物的紀錄。合計**只算已標記且有 `eaten_g` 的紀錄**；營養素缺值（NULL）不當 0，合計附 `partial: true`。「今日」分頁共用這組合計。
- `GET /app/api/food/records/{id}`：只能看自己的，別人的回 404（不透露是否存在）。
- `DELETE /app/api/food/records/{id}`：本人取消一筆（記錯了），狀態 → `cancelled`，不再列出也不計入；不實際刪除資料列。

### 4.7 紀錄格式（API 回傳）

```json
{
  "id": "…", "status": "complete", "local_date": "2026-12-16",
  "before_g": 612.4, "before_at": "2026-12-16T12:05:10+08:00",
  "after_g": 227.0, "after_at": "2026-12-16T12:41:52+08:00",
  "eaten_g": 385.4, "eaten_basis": "scale",
  "food": {"name": "雞腿便當", "nutrition_source": "ai_estimate", "needs_review": false},
  "nutrients": {"kcal": 612.0, "kcal_raw": 640.1, "protein_g": 30.1, "fat_g": 22.0, "carb_g": 75.3},
  "deadline_at": "2026-12-17T04:00:00+08:00"
}
```

（數字為示意，Illustrative Example。）

## 5. 截止時間（F5，提議）

原定案：「台北時間午夜前沒有吃後重量 → 標記未完成」。**提議改成：吃前記錄那天之後的凌晨 04:00（Asia/Taipei）才截止**，參數 `FOOD_AFTER_DEADLINE_LOCAL = 04:00`。

理由：宵夜常在 23:00 後開始吃，跨過午夜才吃完；以午夜為界，這些紀錄還沒吃完就會被標成未完成。

| 吃前記錄時間 | 算在哪天（`local_date`） | 吃後記錄截止 |
|---|---|---|
| 12/16 12:05 | 12/16 | 12/17 04:00 |
| 12/16 23:30 | 12/16 | 12/17 04:00 |
| 12/17 01:30 | 12/17 | 12/18 04:00 |

- **算在哪天不變**：仍依吃前記錄的台北日期（午夜為界），跟水秤（H4 決議 c）一致，「今日」分頁的水和飲食是同一天。
- 代價：前一天的飲食合計到隔天 04:00 前還可能變動（宵夜吃完才記錄）。
- 截止時，排程（或下次讀取時）把逾期的 `open` 改成 `incomplete`；`after` API 在同一交易內也檢查截止時間，避免逾期後才送達的請求寫入。逾期後只能用 4.5 補記。
- `pi` 若維持午夜，只要把參數設成 `00:00`，其他規則不變。

## 6. 狀態

```
          after（秤）／complete-manually
  open ───────────────────────────────▶ complete
   │  截止時間到                          ▲
   ▼                                      │ complete-manually
 incomplete ──────────────────────────────┘

  open／incomplete／complete ──DELETE──▶ cancelled
```

「是否已標記食物」跟狀態分開記（`food_name IS NULL` 就是未標記），任何狀態都能標記。

## 7. 資料表（草案，實際 SQL 走 migration PR）

### `food_records`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid → `app_users`，NOT NULL | 吃前記錄時的綁定者（＝登入者） |
| `device_id` | uuid → `devices` | 食物秤 |
| `session_id`、`session_version` | uuid、int | 吃前擷取時的 H4 綁定快照 |
| `after_session_id`、`after_session_version` | uuid、int，可 NULL | 吃後擷取時的快照 |
| `status` | text CHECK | `open`／`complete`／`incomplete`／`cancelled` |
| `local_date` | date | 吃前記錄的台北日期 |
| `deadline_at` | timestamptz | 第 5 節 |
| `before_g`、`before_at` | numeric、timestamptz | |
| `after_g`、`after_at` | numeric、timestamptz，可 NULL | |
| `eaten_g` | numeric，可 NULL，≥ 0 | |
| `eaten_basis` | text CHECK，可 NULL | `scale`／`container_type`／`container_weight`／`ignore_container`／`manual` |
| `container_type_id`、`container_weight_g` | 可 NULL | 補記時使用的值 |
| `food_name` | text，可 NULL | 標記時的名稱快照 |
| `nutrition_source` | text CHECK，可 NULL | `database`／`ai_estimate`／`manual` |
| `food_id` | uuid → `food_catalog`，可 NULL | |
| `ai_estimate_key` | text → `food_ai_estimates`，可 NULL | |
| `per100_kcal`、`per100_kcal_raw`、`per100_protein_g`、`per100_fat_g`、`per100_carb_g` | numeric，可 NULL | 標記時的每 100 g 快照 |
| `kcal`、`kcal_raw`、`protein_g`、`fat_g`、`carb_g` | numeric，可 NULL | `eaten_g × per100 / 100`，四捨五入到 0.1；`eaten_g` 或標記變動時重算 |
| `before_request_id`、`after_request_id` | uuid，UNIQUE | 冪等 |
| `created_at`、`updated_at` | timestamptz | |

索引：`(user_id, local_date)`、`(status, deadline_at)`。RLS 開啟、`anon`／`authenticated` 無權限，與 `food_catalog` 相同。寫入以 RPC 在單一交易完成（H4 D6）。

### `food_ai_estimates`

`cache_key` text PK（`prompt_version:model:name`）、`name`、`per_100g` jsonb、`confidence`、`model`、`prompt_version`、`response_sha256`、`estimated_at`、`created_by` uuid → `app_users`。只新增，不覆寫。

### `food_container_types`

`id`、`name`、`ref_weight_g`、`source`（例如「pi-an 實測 n 個，2026-12-xx」）。數值來自實測（F8），沒有量到前不建資料。

## 8. 錯誤碼

| HTTP | code | 情況 | App 提示 |
|---|---|---|---|
| 401 | `UNAUTHENTICATED` | 沒登入 | 重新登入 |
| 404 | `NOT_FOUND` | 紀錄不存在或不是自己的 | — |
| 409 | `NOT_SCALE_OWNER` | 不是目前綁定者（含未綁定） | 先按「換成我」 |
| 409 | `NOT_STABLE` | 讀值不穩定，或換人後還沒有新讀值 | 等待穩定再按 |
| 409 | `INVALID_STATE` | 狀態不允許（例如已完成還按吃完、逾期後按吃完） | 重新整理；逾期改用補記 |
| 409 | `REQUEST_CONFLICT` | 同 `request_id` 不同內容 | 重新操作 |
| 409 | `ESTIMATE_NEEDS_REVIEW` | 未確認的 AI 估算直接使用 | 確認數值後再存 |
| 422 | `SCALE_EMPTY` | 秤上沒有東西 | 放上食物 |
| 422 | `AFTER_GT_BEFORE` | 吃後 > 吃前 | 請確認是同一份 |
| 422 | `NEGATIVE_AMOUNT` | 補記算出負值 | 檢查容器重量 |
| 422 | `FOOD_NOT_FOUND` | `food_id`／`ai_estimate_id`／`container_type_id` 不存在 | 重新搜尋 |
| 422 | `ESTIMATE_REJECTED` | AI 估算被擋下（帶 `reason`） | 手動輸入 |
| 422 | `VALIDATION_ERROR` | 欄位格式錯誤 | — |
| 503 | `SCALE_OFFLINE` | 讀值超過 `FOOD_READING_MAX_AGE_S` 秒沒更新 | 檢查食物秤 |
| 413 | `PHOTO_TOO_LARGE` | 照片超過上限 | 縮小後重試 |
| 415 | `PHOTO_UNSUPPORTED` | 不是 JPEG／PNG／WebP | 換一張 |
| 422 | `PHOTO_REJECTED` | 模型輸出不合格 | 改用手動搜尋 |
| 429 | `RATE_LIMITED` | 照片辨識或 AI 估算太頻繁 | 稍後再試 |
| 503 | `ESTIMATE_UNAVAILABLE` | Groq 無法連線、429 | 稍後再試或手動輸入 |
| 403 | `INVALID_ORIGIN` | 寫入請求的 `Origin` 不是 Web App（與 H4 相同） | — |
| 503 | `TEMPORARILY_UNAVAILABLE` | 資料庫或 H4 查詢失敗 | 稍後再試 |

## 9. 參數

以下數值都還沒有經過實測，是可以調整的參數（Illustrative）：

| 參數 | 預設 | 用途 |
|---|---|---|
| `FOOD_READING_MAX_AGE_S` | 2 | 擷取時讀值最舊幾秒 |
| `FOOD_EMPTY_G` | 5 | 低於這個毛重視為秤上沒有東西 |
| `FOOD_MAX_EATEN_G` | 5000 | 手動輸入上限（與 `nutrition_estimate.GRAMS_MAX` 相同） |
| `FOOD_AFTER_DEADLINE_LOCAL` | 04:00 | 第 5 節（`pi` 已同意；設成 00:00 就是原本的午夜） |
| `FOOD_PHOTO_MODEL` | `qwen/qwen3.8-27b` | 照片辨識模型（換模型只改設定） |
| `FOOD_PHOTO_EFFORT` | `none` | Groq `reasoning_effort` |
| `FOOD_PHOTO_PROMPT_VERSION` | `photo-v2` | 選用的 prompt |
| `FOOD_PHOTO_MAX_BYTES` | 4194304 | 照片上限（App 上傳前先縮圖） |
| `FOOD_PHOTO_RATE_PER_MIN` | 6 | 每位使用者每分鐘照片辨識次數（Illustrative） |
| `FOOD_ESTIMATE_RATE_PER_MIN` | 6 | 每位使用者每分鐘 `/ai-estimate` 實際呼叫 Groq 的次數；命中快取不算（Illustrative） |
| `FOOD_PENDING_DAYS` | 7 | `GET /today` 列出最近幾天內的 `incomplete`（待補）紀錄 |

## 10. 驗收案例

| ID | 情境 | 預期 |
|---|---|---|
| F-01 | U1 換成我 → 吃前 612 g → 吃後 227 g | 一筆 U1 `complete`，`eaten_g` 385 |
| F-02 | U2（非綁定者）按記錄 | 409 `NOT_SCALE_OWNER`，不建紀錄 |
| F-03 | U1 吃前 → U2 換成自己並記錄自己的 → U1 換回 → U1 吃後 | 兩筆各自正確，U1 的 `eaten_g` 不受 U2 影響 |
| F-04 | U1 吃前 → U2 換人 → U1 沒換回就按吃完 | 409 `NOT_SCALE_OWNER` |
| F-05 | 換人後 5 秒內（Worker 還沒查到新版本）就按記錄 | 409 `NOT_STABLE`，稍後成功 |
| F-06 | 讀值不穩定／秤離線／秤上沒東西 | 409 `NOT_STABLE`／503 `SCALE_OFFLINE`／422 `SCALE_EMPTY` |
| F-07 | 吃後 > 吃前 | 422 `AFTER_GT_BEFORE`，紀錄仍 `open` |
| F-08 | 同一 `request_id` 重送吃前、吃後 | 只建一筆，回原結果 |
| F-09 | 23:30 吃前，00:40 吃後 | 成功，算在前一天（F5 通過時） |
| F-10 | 吃前後，到截止時間還沒記吃後 | 變 `incomplete`，不計入；之後按吃完回 409；四種補記都能完成 |
| F-11 | 標記資料庫食物，之後改標 AI 估算，再撤銷 | 營養依最新標記重算；撤銷後不計入合計 |
| F-12 | AI 估算 confidence 非 high，直接使用 | 409 `ESTIMATE_NEEDS_REVIEW`；確認不改存為 `ai_estimate`，改過存為 `manual` |
| F-13 | 查別人的紀錄 | 404 |

## 11. 與 v0.1 的差異

- 刪除：虛擬歸零（Tare）、`tare_net`／`before_after` 兩種模式、量測中暫停／恢復（舊 F2、F3、F6）、`FOOD_TARE_TTL_S`、沒有秤的「搜尋＋參考份量」紀錄（MVP 不做）。
- 即時讀值改用 `scale-live.md`，刪除本檔自訂的 `/internal/sensor/food-live`。
- 新增：補記四種方式、AI 估算、營養來源、04:00 截止提議、`food_ai_estimates`、`food_container_types`。
- 錯誤碼改成大寫，與 `pi` 的用法（`NOT_SCALE_OWNER`、`NOT_STABLE`）一致。
