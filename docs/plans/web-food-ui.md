# Web App「飲食」頁畫面規劃（討論稿）

> 2026-12-16｜`pi`＋Claude（Web App 對話）｜v2：依 `pi-an` 12-16 回饋修正（截止 04:00、`request_id`、錯誤碼、`/today` 格式、補記 method），待討論 4 項已定案
> 依據：[`docs/team/h4-decisions.md`「食物秤流程」](../team/h4-decisions.md)。流程以該決議為準，本檔只規劃畫面與 Web App 需要的 API。
> 視覺沿用現有 Web App（[`docs/design/`](../design/README.md)）。

## 1. 畫面總覽

「飲食」分頁改成**以「今天的紀錄」為中心**，取代原本設計稿的「食物秤／拍照估算／搜尋」三個分頁：

```
飲食
├─ [秤卡片]      食物秤即時重量・目前使用者・「換成我」
├─ [主要按鈕]    記錄吃前重量            ← 沒有進行中的紀錄時
├─ [待完成]      進行中的紀錄（還沒吃後重量）→「記錄吃完」
├─ [待補]        04:00 後未完成（incomplete）、未標記（untagged）→ 各自一個入口
├─ [今天]        已完成紀錄列表＋營養合計
└─ 拍照估算      灰階「未來功能」（保留，不可點）
```

## 2. 各畫面

### 2.1 秤卡片（頁面頂端，固定）

| 狀態 | 顯示 | 按鈕 |
|---|---|---|
| 綁定是我、讀值穩定 | `612 g`＋綠點「穩定」 | 「記錄吃前重量」可按 |
| 綁定是我、不穩定 | `—`「等待穩定」 | 記錄按鈕灰掉 |
| 綁定是別人 | 「目前使用者：pi-57」 | **「換成我」**（記錄按鈕隱藏） |
| 未綁定／離線 | 「食物秤離線」或「未綁定」 | 「換成我」 |

- 重量來自即時讀值（[`contracts/scale-live.md`](../../contracts/scale-live.md)，`kind: "food"`）。
- **按下「記錄」時，數值由後端取當下穩定讀值**，畫面上的數字只是顯示（決議：只用按下當下、晚於綁定開始的穩定讀值）。前端不送重量。
- 吃前、吃後、補記的 POST 都帶 **`request_id`**：前端每次「決定」產生一個 UUID，網路重試時沿用同一個（與「換成我」相同做法），避免重送變成兩筆。

### 2.2 吃前記錄

1. 按「記錄吃前重量」→ 後端回傳這筆紀錄（含 `before_g`）。
2. 立刻跳出 **標記食物** 面板（可略過，之後再補）：
   - 搜尋框（食品資料庫）→ 點選 → 顯示「每 100 g：熱量／蛋白質／碳水／脂肪・來源：衛福部」
   - 搜不到 → 「用 AI 估算『雞腿便當』」按鈕 → 顯示每 100 g 估算值，**標示「AI 估算」**，按「使用」
   - 「稍後再標記」

### 2.3 吃後記錄

- 「待完成」區列出今天還沒有吃後重量的紀錄（通常只有一筆）：
  `12:05 吃前 612 g・雞腿便當` →「**記錄吃完**」
- 按下 → 後端取當下穩定讀值當 `after_g` → 顯示「吃掉 **385 g**・約 **612 kcal**」。
- 多筆時要選一筆（決議：在 App 選剛才那筆）。
- 吃後重量 > 吃前（加了東西）→ 422 `AFTER_GT_BEFORE`，提示「重量比吃前多，請確認是同一份」。
- 吃掉 0 g（沒吃）是允許的：顯示 0 g、0 kcal。

### 2.4 補記（04:00 後未完成）

- 截止時間是**隔天凌晨 04:00**（台北時間），不是午夜。紀錄屬於哪一天以**吃前那一刻的 `local_date`** 為準：凌晨 01:00 吃宵夜，仍算前一天。
- 04:00 前還沒記吃後重量 → 狀態變 `incomplete`，出現在「待補」（`/today` 最多列 7 天內）。

「待補」區出現「昨天 12:05 雞腿便當・沒有吃後重量」→「補記」→ 四選一：

| 選項 | 輸入 | 吃掉的量 | 標示 |
|---|---|---|---|
| 選容器種類 | 鐵碗／玻璃碗／瓷碗／紙盒／便當盒… | 吃前 − 參考容器重量（視為吃完） | 估算 |
| 輸入容器重量 | 數字（g） | 吃前 − 輸入值 | 估算 |
| 容器很輕，忽略 | — | 吃前重量 | 估算 |
| 直接輸入吃掉的量（`method: eaten_g`，結果 `eaten_basis: manual`） | 數字（g，0～`FOOD_MAX_EATEN_G`） | 輸入值 | 手動 |

### 2.5 今天的紀錄與合計

`GET /app/api/food/today` 回傳 `{date, records, open, incomplete, untagged, totals}`：`open`＝待完成、`incomplete`＝待補（7 天內）、`untagged`＝未標記。

- 合計卡：熱量、蛋白質、碳水、脂肪（**只算已標記且有吃掉重量的紀錄**），與「今日」分頁的「今日飲食」同一組數字（共用 `totals`）。
- `totals.partial` 為 true（有營養素缺值）→ 顯示「**合計不完整**」，缺值**不當 0**。
- 刪除（記錯了）：`DELETE /app/api/food/records/{id}`，狀態變 `cancelled`，不再出現在列表、不計入合計。
- 列表：時間・食物名稱・吃掉 g・kcal・來源徽章（`資料庫`／`AI 估算`／`手動`／`估算`）。
- 未標記的紀錄顯示「未標記」黃色徽章 → 點擊開標記面板。

## 2.6 錯誤訊息（畫面文字）

| HTTP | 代碼 | 畫面文字 |
|---|---|---|
| 409 | `NOT_SCALE_OWNER` | 目前不是你在用秤，請先按「換成我」。 |
| 409 | `NOT_STABLE` | 讀值還不穩定，請等秤上的數字停住再按。 |
| 409 | `INVALID_STATE` | 這筆已經完成或已逾期，請重新整理。 |
| 409 | `REQUEST_CONFLICT` | 這個操作已經送出過，請重新整理確認結果。 |
| 422 | `SCALE_EMPTY` | 秤上沒有東西（小於 5 g）。 |
| 422 | `AFTER_GT_BEFORE` | 重量比吃前多，請確認是同一份。 |
| 503 | `SCALE_OFFLINE` | 食物秤離線（超過 2 秒沒有讀值），請檢查秤。 |
| 503 | `TEMPORARILY_UNAVAILABLE` | 系統暫時無法連線，請稍後再試（會用同一個 `request_id` 自動重試一次）。 |
| 403 | `INVALID_ORIGIN` | 請從 SmartIntake 網站操作。 |
| 404 | `NOT_FOUND` | 找不到這筆紀錄。 |

## 3. Web App 需要的 API（依 `contracts/food.md` v0.2）

**分階段**：第一階段（PR #25／#28，已在 main）＝吃前、吃後、今日、取消、04:00 逾期；第二階段（pi-an 進行中）＝搜尋、標記、AI 估算、容器種類、補記。Web App 先接第一階段。

前端一律不傳使用者 ID、不傳重量（重量由後端取穩定讀值）、不自行計算營養。

| 用途 | 建議 | 備註 |
|---|---|---|
| 今天的紀錄＋合計 | `GET /app/api/food/today` | 含進行中、未標記、昨日未完成 |
| 吃前記錄 | `POST /app/api/food/records` | 409 `NOT_SCALE_OWNER`、`NOT_STABLE` |
| 吃後記錄 | `POST /app/api/food/records/{id}/after` | 409 同上；422 吃後 > 吃前 |
| 搜尋食品 | `GET /app/api/food/search?q=` | 回傳每 100 g 數值與來源 |
| 標記食物 | `PUT /app/api/food/records/{id}/food` | `{food_id}` 或 `{ai_estimate_id}` |
| AI 估算 | `POST /app/api/food/ai-estimate` | `{name}` → 每 100 g 估算＋`estimate_id`（後端保存，標記時引用，避免前端竄改數值） |
| 補記 | `POST /app/api/food/records/{id}/complete-manually` | `{request_id, method: container_type|container_weight|ignore_container|eaten_g, value}`（以 `contracts/food.md` 4.5 為準；算出負值 → 422 `NEGATIVE_AMOUNT`） |
| 容器種類 | `GET /app/api/food/container-types` | 名稱＋參考重量（來源要寫） |

Web App 端（`pi`／Claude）負責：畫面、`/app/api/food/*` 的 Session 驗證包裝。資料表、RPC、營養計算、AI 估算的 prompt 由 `pi-an` 負責。

## 4. 已定案（pi-an 12-16 回覆）

1. 吃前記錄後**立刻跳出標記面板，可略過**。
2. AI 估算由 **FastAPI 直接呼叫 Groq**（`backend/api/nutrition_estimate.py`），輸出固定 JSON，不經 n8n；Groq 金鑰由 pi 放 Pi secrets，不進 GitHub。
3. 容器參考重量：pi-an 自己量 5 種常用容器，記在 `experiments/`。
4. 「今日」分頁的「今日飲食」卡片共用 `GET /app/api/food/today` 的 `totals`。
