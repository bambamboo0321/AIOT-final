# pi-an 狀態

更新：2026-12-16 21:20
任務：H3 第二台食物秤（硬體 B）與食物紀錄
Branch：`docs/h3-food-contract`（PR #15）、`feat/h3-food-live`（PR #17），皆等 review；`feat/h3-e1-accuracy`（僅本機，尚未 push）

## 完成

- 2026-12-14 H3 驗收（第 2 節）全部通過：`id` 含 `gpio`、`smartintake-dev`；`shared/` 可寫；GPIO 5／6 為 `consumer="lg"`，17／27 空閒。
- 2026-12-14 硬體 B raw 測試兩次（`shared/h3/raw_20261214_*.log`）。第二次：空載 478926.9 → 放 145 g 物品 536826.5 → 移除 478853.0 counts，以現有校正檔換算約 145.7 g。
- **PR #2 已合併**：`[H3] feat(hardware): 食物秤 Tare 與穩定淨重`（`hardware/smartintake_hw`、`food_scale_cli.py`）。Mac（Python 3.9）與 Pi（Python 3.13）31 個 unittest 皆通過。
- 2026-12-16 Review PR #5，提出 D3 提案；`pi` 改以「食物秤流程」定案（`docs/team/h4-decisions.md`）。
- 2026-12-16 Discord `/water today` 完成註冊。
- **PR #14 已合併**：`food_catalog`＋衛福部 TFDA 匯入腳本（`database/`，10 個 unittest）。
  - 經 `pi` 同意，已在 `smartintake-dev` 建表並匯入 **2,213 筆**（97 筆平均值；1,140 筆有參考份量；90 筆帶 `quality_flags`）。
  - 收回 Supabase 預設給 `service_role` 的 TRUNCATE／TRIGGER／REFERENCES，現在只有 SELECT／INSERT／UPDATE；`anon`／`authenticated` 無權限。
  - 驗算「熱量 − 修正熱量 ≈ 2 × 膳食纖維」：1,428 筆可驗算，90% 差值在 1 kcal 內（寫在 PR #14）。
  - 匯入用 `pi` 另外建立的 secret key，只放在本機 `backend/api/.env`（已被 git 忽略）。
- 2026-12-16 Web App 用 Discord 登入，「我的」頁填好身高體重並儲存，重新整理後資料都在，沒有問題。
- **PR #15 已開**：`contracts/food.md` v0.2，依定案的吃前／吃後流程改寫（擷取規則、9 支 API、補記四種方式、AI 估算接法、3 張表草案、錯誤碼、13 個驗收案例）。

- **PR #17 已開**：食物秤即時重量推送（`hardware/smartintake_hw/live.py`、`scripts/food_scale_live.py`）。依 `scale-live.md` 送 `EMPTY`／`SETTLING`／`LOADED`，每 5 秒查 H4 綁定版本，送出失敗就丟掉。Mac、Pi 43 個 unittest 通過；模擬模式對本機假 API 實際推送過；Pi 真秤 `--dry-run` 讀值正常。**尚未對正式 API 推送**。

## 進行中

- **PR #15、#17 等 review**：請 `pi`、`pi-57` 確認 PR 說明中的問題。#15 已補上與 #17 一致的空秤定義。
- **E1 食物秤精度測試**：腳本已完成（`feat/h3-e1-accuracy`，本機 commit，38 個 unittest 通過）。依 `pi` 指示，參考物改用校正砝碼和硬幣，校正不必再確認。**尚未實測**，要到 Pi 旁邊操作。

## 卡住／需要誰幫忙

- **`pi`**（PR #15）
  - **F5**：提議把吃後記錄截止時間從午夜改成隔天 **04:00**（宵夜常跨過午夜）；紀錄算在哪天不變。
  - F9：食物秤狀態 `EMPTY`／`SETTLING`／`LOADED` 的中文顯示要補進 `scale-live.md`。
  - `contracts/interactions.md`「Food (MVP)」仍是舊流程，要不要改成連到 `food.md`？
  - PR #14 留下的兩個問題：「每單位重」能不能當參考份量；舊有 4 張表的 `anon`／`authenticated` 仍有 TRUNCATE 等權限，要不要收回。
- **`pi-57`**
  - PR #15 F10：H4 查詢 API 能不能多回傳綁定開始時間（如 `session_started_at`）？不提供也能運作。
  - PR #17：正式的 `GET /internal/sensor/devices/{id}/binding` 只接受 `water_scale_01`，查 `food_scale_01` 回 403。請開放，或確認食物秤先查 `water_scale_01`。
- **`pi`**（PR #17）：正式推送需要 Sensor Key；常駐執行（systemd 等）請決定。
- **`pi`**：`https://smartintake.bambamboo.xyz/` 會 302 轉到 `http://…:8080/app/`（沒有 HTTPS，且 8080 對外開放）；`/app/` 直接用 HTTPS 開是正常的。

## 改了共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）

- **Schema**：`smartintake-dev` 新增 `food_catalog` 資料表與資料（PR #14，已合併）。沒有動其他表。
- **Contract**：`contracts/food.md` v0.2（PR #15，未合併）。
- 沒有 Nginx、Docker、n8n、Pi 服務的變更。Pi 上的 `~/AIOT-final` 切到 `feat/h3-food-live`；食物秤推送只手動執行過，沒有常駐。

## 下一步

1. 食物秤重新量零點：空秤目前讀到約 −6.5 g，只更新 offset，砝碼換算比例不動。
2. 用校正砝碼和硬幣做 E1 精度實測，原始資料存 `shared/h3/`，結果更新本頁並 push `feat/h3-e1-accuracy`。
3. 實測 5 種常用容器的重量（補記功能需要，記在 `experiments/`）。
4. PR #15 確認後：`food_records`／`food_ai_estimates` migration PR → `/app/api/food/*`（含 AI 估算接法）→ 接 Web App 飲食頁（12/17–19 對接）。
