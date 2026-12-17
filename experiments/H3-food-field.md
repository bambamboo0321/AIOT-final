# H3 食物秤實機測試清單（未執行）

> 2026-12-17｜`pi-an`（D2）與 Claude｜依 [`contracts/food.md`](../contracts/food.md) 第 10 節 F-01～F-13，與目前的 Web App 飲食頁（`frontend/web/src/pages/Food.jsx`、`FoodSheets.jsx`）。
> 狀態：**還沒跑，沒有結果。** 同樣的案例已在 `backend/api/tests/test_food_api.py` 用臨時資料庫測過（40 項），這份清單是用真的秤、真的 API、真的 Supabase 再走一次。

## 0. 開跑前

| # | 檢查 | 誰 |
|---|---|---|
| 0-1 | 三個帳號：U1 = `pi-an`、U2 = `pi-57`、U3 = `pi`，都能登入 Web App，都是 H4 成員 | 各自 |
| 0-2 | `devices` 有 `food_scale_01` 這一列（不然 `food_records.device_id` 是空值，不影響流程） | `pi` |
| 0-3 | 食物秤零點：空秤讀值記下來（目前約 −6.9 g）。吃掉的量是相減，零點偏移會抵銷，但 `SCALE_EMPTY` 判斷（< 5 g）會受影響 | `pi-an` |
| 0-4 | 準備：兩個容器（例如瓷碗、便當盒），一份可以分次吃或移走的食物（白飯、水果）；記下容器空重 | `pi-an` |
| 0-5 | 三人手機或電腦校時；記錄 API commit（`git log -1 origin/main`）| `pi-an` |
| 0-6 | 開一張紀錄表（第 3 節），每個案例記：時間、操作者、畫面訊息、資料庫結果、通過／失敗 | 觀察者 |

**資料庫查詢**（Supabase SQL Editor，唯讀；每個案例做完查一次）：

```sql
SELECT r.created_at AT TIME ZONE 'Asia/Taipei' AS created, u.display_name AS who,
       r.status, r.local_date, r.before_g, r.after_g, r.eaten_g, r.eaten_basis,
       r.food_name, r.nutrition_source, r.kcal, r.id
FROM public.food_records r JOIN public.app_users u ON u.id = r.user_id
WHERE r.created_at > now() - interval '3 hours'
ORDER BY r.created_at DESC LIMIT 10;
```

**測試資料**：每個案例結束按「刪除」（狀態變 `cancelled`，不計入合計，資料列保留）。案例的紀錄 id 記在紀錄表，之後整理實驗資料時排除。

## 1. 案例

畫面文字照目前的飲食頁。「秤卡片」是頁面上方「秤的使用者」區塊；「記錄吃前重量」是食物秤卡片上的大按鈕。

### F-01 單人吃前→吃後

| 步驟 | 操作 | 預期畫面 | 預期資料庫 |
|---|---|---|---|
| 1 | U1 在秤卡片按「換成我」 | 「已換成你。」，目前：`pi-an（你）` | — |
| 2 | 碗＋食物放上秤，等數字停住、出現穩定綠點 | 重量顯示 | — |
| 3 | 按「記錄吃前重量」 | 「已記錄吃前 ○○○ g。」，跳出「標記食物」 | 一筆 `open`，`before_g` ≈ 畫面數字 |
| 4 | 按「稍後再標記」 | 「吃完了嗎？」區出現這筆，標「未標記」 | 不變 |
| 5 | 吃掉一部分（或移走一部分），碗放回，等穩定 | — | — |
| 6 | 按「記錄吃完」 | 「吃掉 ○○○ g。」 | `complete`，`eaten_basis = scale`，`eaten_g = before_g − after_g` |

另外用 0-4 的空重驗算：`eaten_g` 和「吃前 − 吃後」的手算值差多少，記在備註（這也是 E1 的參考）。

### F-02 不是綁定者

| 步驟 | 操作 | 預期畫面 | 預期資料庫 |
|---|---|---|---|
| 1 | U1 是綁定者；U2 登入自己的帳號開飲食頁 | 秤卡片：目前 `pi-an` | — |
| 2 | U2 按「記錄吃前重量」 | 「目前不是你在用秤，請先按「換成我」。」 | 沒有新紀錄 |

### F-03 兩人輪流用

> 更大規模的離線／隔離驗證見 #32 的 `test_food_rotation` 與 E3 M01–M30（3 人輪換 30 次）；這裡只做最小實機確認。

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | U1 換成我 → 碗 A 吃前 | U1 一筆 `open` |
| 2 | 拿走碗 A；U2 換成我 → 碗 B 吃前 → 吃一點 → 吃完 | U2 一筆 `complete` |
| 3 | U1 換成我 → 碗 A 放回 → 記錄吃完 | U1 那筆 `complete`，`eaten_g` 只和碗 A 有關 |

### F-04 換人後原本的人按吃完

> 更大規模的離線／隔離驗證見 #32 的 `test_binding_lock_during_capture` 與 E3 R01–R09；這裡只做最小實機確認。

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | U1 吃前（`open`） → U2 換成我 | — |
| 2 | U1 不換回，直接按「記錄吃完」 | 「目前不是你在用秤，請先按「換成我」。」；U1 那筆仍 `open` |

### F-05 剛換人就按

> 更大規模的離線／隔離驗證見 #32 的 `test_invalid_sample` 與 E3 的 10 秒同步期限；這裡只做最小實機確認。

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | U2 換成我後**立刻**（5 秒內）按「記錄吃前重量」 | 「讀值還不穩定，請等秤上的數字停住再按。」，沒有新紀錄 |
| 2 | 等約 5 秒再按 | 成功 |

記下第一次成功時距離換人幾秒。

### F-06 不穩定／秤上沒東西／離線

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 一邊按壓碗一邊按「記錄吃前重量」 | 「讀值還不穩定…」 |
| 2 | 空秤按 | 「秤上沒有東西（小於 5 g）。」 |
| 3 | 離線：**只在 `pi` 暫停 `smartintake-food-live` 時做**（歸零、E1 時順便） | 「食物秤離線（超過 2 秒沒有讀值），請檢查秤。」 |

三步都沒有新紀錄。

### F-07 吃後比吃前重

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 吃前後，碗裡再加一些食物 | — |
| 2 | 按「記錄吃完」 | 「重量比吃前多，請確認是同一份。」；紀錄仍 `open` |

### F-08 同一個請求重送

> 更大規模的離線／隔離驗證見 #32 的整合測試（重送）；這裡只做最小實機確認。

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 電腦瀏覽器開 DevTools → Network，按「記錄吃前重量」 | 一筆 `open` |
| 2 | 對那個 `POST /app/api/food/records` 右鍵「Replay XHR」 | 回同一筆（同 `id`），資料庫沒有第二筆 |
| 3 | 吃完後對 `…/after` 重播一次 | 回同一筆，`after_g` 不變 |

### F-09 跨午夜（選做）

23:30 後吃前、00:00 後吃完。預期 `local_date` 是前一天，畫面「今天」區不出現（已經是隔天），隔天查前一天的資料才有。做不到就標「未驗」。

### F-10 逾期與補記

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 前一天晚上：吃前，**不按吃完** | `open`，`deadline_at` = 隔天 04:00 |
| 2 | 隔天 04:00 後打開飲食頁 | 這筆出現在「待補記」；資料庫 `incomplete` |
| 3 | 「待補記」只有「補記」「刪除」，沒有「記錄吃完」。用 DevTools Console 對這筆送 `POST /app/api/food/records/{id}/after`（`{request_id: crypto.randomUUID()}`） | 409 `INVALID_STATE` |
| 4 | 按「補記」→ 四種方式各做一筆（需要 4 筆逾期紀錄） | 都變 `complete` |

補記的四種方式與預期 `eaten_basis`：

| 補記選項 | 輸入 | 預期 `eaten_g` | `eaten_basis` |
|---|---|---|---|
| 選容器種類 | 選一種 | 吃前 − 參考重量 | `container_type` |
| 輸入容器重量 | 0-4 量的空重 | 吃前 − 輸入值 | `container_weight` |
| 容器很輕，忽略 | — | 吃前 | `ignore_container` |
| 直接輸入吃掉的量 | 例如 150 | 150 | `manual` |

「選容器種類」要等 `food_container_types` 有資料（5 種容器量測完成）才能測，之前標「未驗」。

### F-11 標記：資料庫 → AI → 撤銷

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 對一筆 `complete` 按「標記」→ 搜尋「白飯」→ 選一筆 | 顯示「來源：衛福部食品營養成分資料庫」；紀錄出現 kcal；資料庫 `nutrition_source = database` |
| 2 | 按「改」→ 搜尋一個資料庫沒有的名稱（例如「雞腿便當」）→ 選「不適用」→「開始估算」 | 顯示「AI 估算」與每 100 g 數值 |
| 3 | confidence 是 high：按「使用這個估算」 | `nutrition_source = ai_estimate`；kcal 依新數值重算 |
| 4 | 撤銷：目前畫面沒有「取消標記」按鈕（`foodApi.js` 有 `untagFood`，畫面沒用到）→ 在網站上開 DevTools Console 送 `fetch('/app/api/food/records/{id}/food', {method: 'DELETE'})` | 紀錄變「未標記」，不計入「今天」合計 |

步驟 4 如果 Web App 之後加了按鈕，改用按鈕。

### F-12 AI 估算沒把握

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | 找一個 confidence 不是 high 的名稱（例如生熟不明的食材） | 「AI 對這個結果不夠有把握，請確認或修改數值後再儲存。」 |
| 2 | 數值不改，按「確認並儲存」 | `nutrition_source = ai_estimate` |
| 3 | 再標一次，改一個數值後儲存 | `nutrition_source = manual`，`ai_estimate_key` 保留 |

每次 AI 估算會呼叫 Groq（同名第二次用快取），整份清單估算不要超過 10 次。

### F-13 看別人的紀錄

> 更大規模的離線／隔離驗證見 #32 / E3 的「越權可見」統計；這裡只做最小實機確認。

| 步驟 | 操作 | 預期 |
|---|---|---|
| 1 | U2 在瀏覽器網址列開 `https://smartintake.bambamboo.xyz/app/api/food/records/{U1 的紀錄 id}` | `{"detail":"NOT_FOUND"}`（404） |
| 2 | U2 的飲食頁 | 看不到 U1 的任何紀錄 |

## 2. 不在這份清單的

- 營養數值正確性：用資料庫查到的每 100 g × 吃掉量，手算比對即可，不另設案例。
- 食物秤精度：E1。
- 三人換人統計：E3（`experiments/E3-field.md`）。

## 3. 紀錄表

```text
case,step,time,operator,screen_message,record_id,db_status,before_g,after_g,eaten_g,eaten_basis,nutrition_source,kcal,pass,notes
```

| case | 結果 | 備註 |
|---|---|---|
| F-01 | 未跑 | |
| F-02 | 未跑 | |
| F-03 | 未跑 | |
| F-04 | 未跑 | |
| F-05 | 未跑 | |
| F-06 | 未跑 | 離線那步要 `pi` 暫停服務 |
| F-07 | 未跑 | |
| F-08 | 未跑 | |
| F-09 | 未跑 | 選做 |
| F-10 | 未跑 | 選容器種類要等容器資料 |
| F-11 | 未跑 | 撤銷目前只能用 API |
| F-12 | 未跑 | |
| F-13 | 未跑 | |
