# pi-an 狀態

更新：2026-12-16 11:30
任務：H3 第二台食物秤（硬體 B）
Branch：`feat/h3-second-scale`（PR #2）；`feat/h3-e1-accuracy`、`docs/h3-food-contract`（僅本機，尚未 push）

## 完成

- 2026-12-14 H3 驗收（第 2 節）全部通過：`id` 含 `gpio`、`smartintake-dev`；`shared/` 可寫；GPIO 5／6 為 `consumer="lg"`，17／27 空閒。
- 2026-12-14 硬體 B raw 測試兩次（`shared/h3/raw_20261214_*.log`）。第二次：空載 478926.9 → 放 145 g 物品 536826.5 → 移除 478853.0 counts，以現有校正檔換算約 145.7 g。145 g 是否以其他秤確認過，尚未記錄。
- PR #2 `[H3] feat(hardware): 食物秤 Tare 與穩定淨重`：`hardware/smartintake_hw`（HX711 讀取、校正、MAD 濾波、穩定判定、Tare／淨重流程、GPIO 佔用檢查）、`food_scale_cli.py`（含 `--simulate`）。真秤一次：tare 244.72 g、淨重 145.85 g，無警告。
- 2026-12-16 依 `pi` 的 review：main 已合併進 `feat/h3-second-scale`（`cbbc64a`），Mac（Python 3.9）與 Pi（Python 3.13）31 個 unittest 皆通過，PR #2 無衝突。
- 2026-12-16 Review PR #5（`contracts/h4-session.md`），以留言提出 **D3 提案**：單一食物（Tare → 淨重）換人時取消、重新 Tare；吃前／吃後（便當）換人時暫停、原主人換回後繼續；Asia/Taipei 午夜前沒量吃後的標 incomplete。
- 2026-12-16 Discord `/water today` 完成註冊。

## 進行中

- **E1 食物秤精度測試**：腳本 `hardware/scripts/food_scale_accuracy.py` 已完成（`feat/h3-e1-accuracy`，本機 commit，模擬模式在 Mac／Pi 驗證過，38 個 unittest 通過）。4–5 個物品 × 5 次，算 MAE、RMSE、最大誤差，原始資料存 `shared/h3/`。**尚未實測**：要先準備以其他可信的秤確認過重量的物品。
- **`contracts/food.md` 草案**（`docs/h3-food-contract`，本機）：即時重量推送、後端虛擬 Tare、吃前／吃後流程、`food_catalog`／`food_records` 欄位、錯誤碼，以及 D3。等 PR #5 對 D3 的回覆後開 PR 給 `pi` 確認。

## 卡住／需要誰幫忙

- **校正砝碼 233.5 g 或 233.7 g**：用這台秤量砝碼無法確認（校正就是用它做的，而且差 0.2 g 接近雜訊）。需要另一台可信的秤或砝碼本身的標示。`pi` 手邊是否有其他秤？
- **`pi-57`／`pi`**：D3 提案請在 PR #5 回覆，`food.md` 與 E3 的食物部分要依此定案。
- **`pi`**：Web App 的食物秤擷取，提議「登入者必須是食物秤目前的綁定者，否則提示先 `/switch-user`」（見 PR #5 review 第 4 點），請確認。

## 改了共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）

- 無。`contracts/food.md` 尚未提交；沒有 schema、Docker、Pi 服務的變更。Pi 上只使用 `~/AIOT-final`、`~/h3-hardware-b`、`/srv/smartintake/shared/h3/`。

## 下一步

1. 準備參考物品後執行 E1 精度測試，結果回報並更新本頁。
2. PR #5 回覆 D3 後，開 `contracts/food.md` 的 PR。
3. 依 contract：`food_catalog`（衛福部食品營養成分資料庫）＋匯入腳本 → `food_records` migration → 食物秤常駐推送 → `/app/api/food/*` → 接 Web App 飲食頁（依 PR #5 時程，12/17–19 對接）。
