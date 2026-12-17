# pi-an 狀態

更新：2026-12-17 11:40
任務：H3 第二台食物秤（硬體 B）與食物紀錄
Branch：`feat/e2-event-eval`（PR #35）、`docs/food-field-checklist`（PR #36）、`docs/report-h3`（PR #37），都在等 review；`feat/h3-e1-accuracy` 只在本機，還沒 push

## 完成

- 2026-12-14 H3 驗收（第 2 節）全部通過：`id` 含 `gpio` 和 `smartintake-dev`；`shared/` 可寫；GPIO 5 和 6 是 `consumer="lg"`，17 和 27 空閒。
- 2026-12-14 硬體 B raw 測試兩次（`shared/h3/raw_20261214_*.log`）。第二次：空載 478926.9 → 放上 145 g 物品 536826.5 → 拿掉 478853.0 counts。用現有校正檔換算約 145.7 g。
- **PR #2 已合併**：`[H3] feat(hardware): 食物秤 Tare 與穩定淨重`（`hardware/smartintake_hw`、`food_scale_cli.py`）。Mac（Python 3.9）和 Pi（Python 3.13）上 31 個 unittest 都通過。
- 2026-12-16 Review PR #5，提出 D3 提案；`pi` 改用「食物秤流程」定案（`docs/team/h4-decisions.md`）。
- 2026-12-16 Discord `/water today` 註冊完成。
- **PR #14 已合併**：`food_catalog` 與衛福部 TFDA 匯入腳本（`database/`，10 個 unittest）。
  - 經 `pi` 同意，已在 `smartintake-dev` 建表並匯入 **2,213 筆**（97 筆是平均值；1,140 筆有參考份量；90 筆帶 `quality_flags`）。
  - 收回 Supabase 預設給 `service_role` 的 TRUNCATE、TRIGGER、REFERENCES，現在只剩 SELECT、INSERT、UPDATE；`anon` 和 `authenticated` 沒有權限。
  - 驗算「熱量 − 修正熱量 ≈ 2 × 膳食纖維」：1,428 筆可以驗算，90% 的差值在 1 kcal 以內（寫在 PR #14）。
  - 匯入用的是 `pi` 另外建立的 secret key，只放在本機 `backend/api/.env`（git 已忽略）。
- 2026-12-16 用 Discord 登入 Web App，在「我的」頁填好身高體重並儲存，重新整理後資料都還在。
- **PR #15 已合併**：`contracts/food.md` v0.2（吃前／吃後流程；吃後記錄截止時間是隔天 04:00）。
- **PR #17 已合併**：食物秤即時重量推送（`hardware/smartintake_hw/live.py`、`scripts/food_scale_live.py`）。Mac 和 Pi 上 43 個 unittest 通過。換人測試（`experiments/h3_food_live/test_switch_capture.py`）只用本機 API：換人後，前一位使用者拿到 `NOT_SCALE_OWNER`，新使用者要等新版本的穩定讀值（約 3 秒）才擷取得到。**已上線**：`pi` 在 Pi 上設好常駐服務 `smartintake-food-live`，手動測試 binding=3、送出 200。
- **PR #21 已合併**：`contracts/interactions.md` 的 Food 一節改成連到 `food.md`。
- **PR #22 已合併**：migration 收回舊 4 張表（`app_users`、`daily_goals`、`devices`、`water_records`）給 `anon` 和 `authenticated` 的權限。**還沒在正式庫執行**。本機 PostgreSQL 16 試過：`service_role` 和欄位權限不變，可以重複執行。
- **PR #23 已合併**：migration 建立 `food_records`、`food_ai_estimates`、`food_container_types`（依 `food.md` 第 7 節）。**還沒在正式庫執行**。RLS 開啟，前端沒有權限；`food_records` 不給 DELETE。本機 PostgreSQL 跑 5 個測試都通過（`database/tests`），會擋下 10 種前後不一致的資料。
- **PR #25 已合併**（經 #28 進 main，`pi` 審過）：記錄 API 第一階段（`backend/api/food.py`、`database/migrations/20261217_food_rpc.sql`）：吃前、吃後、查詢、今日、取消，吃後記錄截止後（隔天 04:00）自動變成待補。重量由後端取食物秤最新讀值，前端只送 `request_id`；同一個 `request_id` 重送回原結果。對 `pi` 的 `live.py`、`app.py` 各加一行（`FOOD_ENABLED=true` 才掛載）。25 個測試用臨時 PostgreSQL 通過。**已上線**：`pi` 12-16 23:02 以 `FOOD_ENABLED=true` 部署（`deploy/h4/README.md`）。
- **PR #27 已合併**（`pi` 審過）：記錄 API 第二階段：搜尋、標記食物（資料庫／AI 估算／手動）、`POST /ai-estimate`（存進 `food_ai_estimates`，同名不再呼叫）、容器種類、四種補記（`database/migrations/20261218_food_tagging.sql`）。`test_food_api.py` 共 40 個測試通過。**已上線**：`food_tagging` 已執行、`GROQ_API_KEY` 已設（12-16 23:12）。真的 PostgREST、Groq 與食物秤的端對端測試還沒做（要到秤旁邊）。

## 進行中

- **12/17 `pi` 指派的不需硬體任務都已開 PR，等 review**：
  - D1 **PR #35**：`experiments/E2.md`（方法 A／B／C、每人 20 次的操作清單〔計畫值〕、記錄表、匯出 SQL）＋`experiments/e2_events/eval_e2.py`（依時間一對一配對，輸出 P／R／F1、各類動作被記錄次數、量的 MAE、確認負擔）。8 個 unittest 用合成資料。**未實測**。
  - D2 **PR #36**：`experiments/H3-food-field.md`，F-01～F-13 的實機步驟、預期畫面與資料庫結果。**未執行**。
  - D3 **PR #37**：`docs/report/h3.md`，流程圖、TFDA 欄位對應、熱量驗算、AI 估算條件與誤差實驗摘要。沒有新量測，數字都附出處。
- **到秤旁邊才能做**：零點檢查（空秤約 −6.9 g）、5 種容器重量、E1 實測（腳本在 `feat/h3-e1-accuracy`，本機 commit）、食物端對端測試。歸零與 E1 要先請 `pi` 暫停 `smartintake-food-live`（占 GPIO 17／27）。

## 卡住／需要誰幫忙

- **`pi`**
  - PR #35：方法 A 要的水秤原始重量紀錄有沒有保存？H4 飲水紀錄的時間用 `created_at` 還是 `returned_at`？次數與間隔可以嗎？
  - PR #36：飲食頁沒有「取消標記」按鈕（`foodApi.js` 有 `untagFood` 但沒用到）。
  - #22、#23 已在正式庫套用（`pi` 查證）。`devices` 的 `food_scale_01` 列有沒有建立？沒有的話 `food_records.device_id` 是空值。
  - `/ai-estimate` 要不要加每人頻率限制（#27 沒有）；排程要不要定期呼叫 `food_expire`。
  - 正式推送用的 Sensor Key 和常駐服務歸 `pi` 管。
  - `https://smartintake.bambamboo.xyz/` 會 302 轉到 `http://…:8080/app/`（沒有 HTTPS，8080 也對外開放）；直接用 HTTPS 開 `/app/` 是正常的。

## 改了共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）

- **Schema**：`smartintake-dev` 新增 `food_catalog` 資料表與資料（PR #14，已合併）。#22、#23 已套用；#25（`food_rpc`）、#27（`food_tagging`）的 migration 還沒執行。
- **Contract**：`contracts/food.md` v0.2（PR #15，已合併）；`interactions.md` 的修改在 PR #21（已合併）；PR #27 微調 `food.md`（`container_weight` 允許等於吃前重量、`FOOD_NOT_FOUND` 也用在容器種類、`ESTIMATE_REJECTED` 格式）。
- 沒有改 Nginx、Docker、n8n 或 Pi 服務。Pi 上的 `~/AIOT-final` 目前在 `feat/h3-food-live`（已合併進 main）。食物秤推送的常駐服務 `smartintake-food-live`（`~/smartintake/food-live`）是 `pi` 設定的，不是我。

## 下一步

1. 等 #35、#36、#37 review，依意見修改。
2. 到秤旁邊時：照 `experiments/H3-food-field.md` 做食物端對端測試（真的 PostgREST、Groq、食物秤），換人測試改成打真的 API。
3. 食物秤重新歸零：空秤目前讀到約 −6.9 g（`pi` 也量到），只更新 offset，不動砝碼換算比例。常駐服務占用 GPIO 17／27，歸零和 E1 實測要先請 `pi` 暫停 `smartintake-food-live`，做完再請他重啟。
4. 用校正砝碼和硬幣做 E1 精度實測，原始資料存到 `shared/h3/`，結果更新到本頁，並 push `feat/h3-e1-accuracy`。
5. 實際量 5 種常用容器的重量，補記功能會用到（記在 `experiments/`）。
