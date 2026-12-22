# 組員追蹤與審查（給負責「審查／追蹤進度」的 AI 對話與 pi）

> 建立：2026-12-16｜由 `pi` 指定。本檔是追蹤工作的起點；**狀態以各人的 `docs/status/<帳號>.md` 與 GitHub PR 為準**，本檔只記錄已送出的要求與審查。

## 1. 分工（AI 對話之間）

| 對話 | 負責 | 不碰 |
|---|---|---|
| **組員追蹤**（讀本檔的你） | 審查 `pi-an`、`pi-57` 的 PR；追進度；草擬給組員的訊息；更新本檔 | 不部署、不改 Pi 正式環境、不改 n8n、不改 `backend/api` 正式程式 |
| Web App／部署 | `frontend/web`、`backend/api/webapp.py`、`live.py`、Pi 部署（`deploy/web-app/`） | — |
| P1-7 | AI Agent 測試、prompt、n8n workflow | — |

## 2. 必讀

| 文件 | 內容 |
|---|---|
| [`docs/team/README.md`](README.md)、[`onboarding.md`](onboarding.md) | 人員、帳號、規範 |
| [`h4-decisions.md`](h4-decisions.md) | **H4 換人決議與 Worker API 介面**（以此為準） |
| [`H3-pi-an.md`](H3-pi-an.md) 第 8 節 | Web App 需要 H3 交付的項目 |
| `contracts/h4-session.md`（PR #5／#11 分支） | pi-57 的 API 規格 |
| [`../../contracts/scale-live.md`](../../contracts/scale-live.md) | 即時重量（Worker → API）格式 |
| [`../status/`](../status/README.md) | 三人狀態；開工前執行 `scripts/team-status.sh` |

人員：`pi`（負責人）、`pi-an`（GitHub AngJeng，H3 食物秤＝硬體 B）、`pi-57`（GitHub wujin57／武晉宋，H4 換人 API）。硬體 A＝水秤（GPIO 5/6），硬體 B＝食物秤（GPIO 17/27，pi-an 只能用 17/27）。

## 3. 已送出的要求（2026-12-16）

### pi-57 — PR #11 審查（審查範圍 aea85cb、9843642、58ed0d6）

| # | 要求 | 類別 | 狀態 |
|---|---|---|---|
| 1 | 差值 ≥ 10 g 才建紀錄，拿掉 500 上限 | 修改 | ✅ 12/16 `7a85e0a`：complete 與恢復都用原始差值 ≥ 10 g，`limits` 表移除 |
| 2 | Sensor Key 錯誤回 403（原 401） | 修改 | ✅ 12/16 `7a85e0a`：五個 sensor 端點缺漏／空值／錯誤皆 403 |
| 3 | 改用 PostgREST 呼叫 RPC（正式 api 只有 Supabase REST，沒有資料庫密碼） | 上線需要 | ✅ 12/16 `7b95da8`：`backend/api/h4_rpc.py` 經 db_request 呼叫 RPC（本機 75 項通過，PostgREST live 測試未跑） |
| 4 | 附 migration（`database/migrations/`），只 GRANT RPC 需要的，不要 DELETE／TRUNCATE | 上線需要 | ✅ 12/16 pi 已在正式庫執行 `20261216_h4_sessions.sql`（Success）；`h4.members` 已加入 pi 與兩位組員帳號（T 帳號待測試時再加） |
| 5 | 「換成我」API：actor 由伺服器決定（app_users.id），寫進 `contracts/h4-session.md` | 上線需要 | ✅ 12/16 `9b5e01b`／`9cae5ba`：owner 回 {id=app_users.id, name}、Origin 比對 `WEBAPP_ORIGIN`（本機 62 項測試通過） |
| 6 | 「秤現在是誰的」唯讀 RPC：輸入 device_id，回傳 owner app_users.id 與 session 狀態（Web App 即時重量卡片用） | 上線需要 | ✅ 12/16 `fc0aa66`：status 加 `device_id`（水／食物秤），唯讀交易、不鎖列 |

12/16 pi 決定：#5 已合併（`bddd82d`）；#6／#7／#8 請 pi-57 關閉，有用部分依新規則重開；pi-57 已獲 Supabase Developer（遵守 Supabase 五條規則）；搬進 `backend/api` 由 pi-57 開 PR，部署由 pi 負責。`7b95da8` 審查通過；PR #11 因 `docs/status/pi-57.md` 衝突待 pi-57 解掉後合併。未接上：outbox 通知派送、`h4_tick` 排程、水秤 Worker 改呼叫新端點。

#### pi-57 — 追加（12/16 送出，PR #11 留言）

| # | 要求 | 狀態 |
|---|---|---|
| B0 | 放寬 migration 預檢，接受 `WHERE sensor_event_id IS NOT NULL` 部分唯一索引；解 `pi-57.md` 衝突 | ✅ 12/16 `5e4d2e8`／`bfa39c7`，本機 102 項通過；PR #11 已合併 |
| B1 | 正式版維持 Worker 5 個端點的路徑、回傳欄位、409 代碼與冪等 | ✅ 12/17 正式版照介面上線，Worker 端對端通過 |
| B2 | 換人通知＋10 分鐘提醒按鈕方案（outbox 派送、`custom_id`、取消呼叫的 API），開新 PR | ✅ 12/16 PR #18 合併並上線 |
| B3 | `h4_tick` 排程方式提案 | ✅ 12/16 PR #18／#29 tick timer 上線 |
| B4 | Discord `/water today` 註冊，準備端對端測試 4 組 | ⬜ 期末後（未做） |
| B5 | 依新規則處理 #6／#7／#8 | ✅ 12/16 已關閉 |
| B6 | binding 唯讀端點也接受 `food_scale_01`（新 migration PR）；優先於 B2 | ✅ 12/16 PR #19 合併、正式庫 migration 已套用、api 重建；Pi 上 food_scale_01 binding 200 |

H4 已上線（12/16 21:24，`deploy/h4/README.md` B1–B5）；B6 Worker 切換 ✅ 12/17 22:15（`8f6efaa`，喝水 70 ml 端對端通過；換人＋恢復單人兩帳號通過；未測 10 分鐘提醒、三人 E3）；Worker 程式已併入 main，先讀 `feat/h4-water-worker` 分支的 `hardware/water_worker/README.md`「B6 接手指南」（感測器已接好）。
水秤 Worker：✅ 12/16 `97dce67`（`feat/h4-water-worker`）接 pi-57 五個端點，對 `7b95da8` 本機 API 端對端 7 情境通過；接感測器與部署待正式 API 上線（交接見 `hardware/water_worker/README.md`）。pi-57 `252feb2` 另以本機 PostgREST 驗證此 Worker 與 Discord 通知模擬。

pi 自己進行中（不交代）：E5 報告加食物 AI 估算、刪 Groq food-eval 金鑰；Supabase Developer 權限：pi-an、pi-57 皆於 12/16 開通（確切時間未記錄）；`feat/food-ai-estimate` 已審（`176c389`，20 項測試通過）並合併進 main（PR #13）。

不用做：食物秤事件（食物秤只共用綁定，見 `h4-decisions.md`「食物秤流程」）；不要動現行 `/internal/sensor/water-event-for-discord`。

### pi-an — H3 待辦

| # | 要求 | 狀態 |
|---|---|---|
| 0 | 登入 Web App（https://smartintake.bambamboo.xyz）完成註冊 | 🟡 12/16 回報 Discord `/water today` 已註冊；Web App 登入未明說 |
| 1 | 決定 D3：歸零後多久算失敗；被換人時暫停或取消 | ✅ 12/16 pi 定案：改為「吃前記錄／吃後記錄」流程，取代 D3（`h4-decisions.md`「食物秤流程」），待通知 |
| 2 | 讀 `contracts/h4-session.md` 與決議：開始秤之前先向 API 登記取得 session（會改 `food_scale.py`） | ✅ 改由後端擷取（#17／#25） |
| 3 | 把 main 合併進 `feat/h3-second-scale`，unittest 全過 | ✅ 12/15 `cbbc64a`；12/16 本對話在 `cbbc64a` 實跑 31 個 unittest 通過（之後 main 有新 commit，PR 仍無衝突） |
| 4 | pi-57 API 出來後接上：開始秤 → 登記 → 完成 → 送出 | ✅ #25／#27 上線 |
| 5 | Web App 飲食頁需要：食品資料庫、食物紀錄、即時淨重（`H3-pi-an.md` §8、`scale-live.md` kind=food） | ✅ #23／#25／#27／#30 上線 |
| 6 | E1 食物秤精度：4–5 個已知重量，每個 5 次，MAE／RMSE／最大誤差，原始資料 `/srv/smartintake/shared/h3/` | 🟡 12/17 最低版 #56（n=8，MAE 0.10 g）；完整版未做 |
| 7 | 校正砝碼 233.5 g 或 233.7 g，實測確認 | ✅ 12/16 pi：差 0.2 g 在可接受的 1 g 內，不需再確認（E1 仍要量，參考物可用砝碼與硬幣） |


#### pi-an — 食物 AI 估算（12/16 送出，PR #5 留言；來源：P1-7／食物估算對話）

| # | 要求 | 狀態 |
|---|---|---|
| A1 | 接 `feat/food-ai-estimate` 的 `nutrition_estimate.py`，只在資料庫查不到時用 | ✅ #27 |
| A2 | 估算前選「生／熟／乾燥」接在名稱後 | ✅ #27 |
| A3 | `needs_review` 為 True → 可編輯欄位、確認後才存；high 也標示並可撤銷 | ✅ #27 |
| A4 | `nutrition_source` 三種＋AI 估算的 model／prompt_version／estimated_at／response_sha256；快取表 `food_ai_estimates`（migration PR） | ✅ #23／#27 |
| A5 | Groq 金鑰不進程式／GitHub，由 pi 放 Pi secrets | ✅ Pi secrets |
| A6 | 酒類走手動輸入 | ✅ #27 |

12/16 PR #14 `food_catalog`（2,213 筆）已在 Supabase 建立並合併；待：`contracts/food.md` 依食物秤流程開 PR、舊 4 表 anon／authenticated 權限收回 PR。

12/16 PR #15 `food.md` v0.2 已合併（F5 吃後截止改隔天 04:00）。待：`interactions.md` Food 改連 `food.md` 小 PR、權限收回 PR、food 三表 migration PR。PR #17 即時推送：等 pi-57 B6，用本機 API 測後合併；正式 sensor key 由 pi 在 Pi 設定，不給 pi-an。

12/16 食物秤即時推送已上線：Pi `smartintake-food-live`（`~/smartintake/food-live`），手動測試 binding=3、送出 200；空秤 -6.9 g，零點待 pi-an 檢查。

12/16 合併：#21（interactions Food 改連 food.md）、#22（收回舊 4 表 anon／authenticated 權限；n8n P1-6／P1-7 皆走 FastAPI＋Internal API，12/16 pi 已執行，Discord `/water today` 與 Agent 查詢正常）、#23（food 三表，已在正式庫套用：RLS 開、service_role 權限與 migration 一致）；pi-57 #20 Discord `/switch-user`、`/scale-status` 已合併，待部署與註冊。

12/16 #25（經 #28）、#27 已合併；`food_rpc`、`food_tagging`、`h4_notifications` 已在正式庫執行；食物 API 一＋二階段、飲食頁（#30）、H4 通知與 tick timer（#18／#29）已上線（`deploy/h4/README.md`）。#22 已查證套用。pi-57 #18（B2／B3）待解 Dockerfile 衝突。

12/17 pi-57 #31（提醒授權強化、取消後重新取基準驗證）已合併，`h4_notification_guards` 已在正式庫執行；Receiver 待 app 對話重新部署。

12/17 pi-57 #33（三人雙秤展示＋離線回放，合成資料）已合併。


#### 12/17 不需硬體的任務

| 誰 | # | 要求 | 狀態 |
|---|---|---|---|
| pi-57 | C1 | B4 Discord `/water today` 註冊 | ⬜ 期末後（未做） |
| pi-57 | C2 | 更新 `experiments/E3-field.md` 為現行規則（食物吃前／吃後、D3、`/switch-user`、三人成員） | ✅ 12/17 #32 |
| pi-57 | C3 | E3 計算腳本（錯歸率、切換成功率、延遲、缺失／重複／越權） | ✅ 12/17 #32 |
| pi-57 | C4 | `experiments/E4.md` 實驗設計與記錄表 | ✅ 12/17 #40 |
| pi-57 | C5 | 報告素材 `docs/report/h4.md` | ✅ 12/22 由追蹤對話依 repo 整理 `docs/report/h4.md` |
| pi-57 | C6 | 新 migration：binding 回傳 `owner_id`＋水秤日界改 04:00（含邊界測試） | ✅ 12/17 #53 合併，待 pi 執行 |
| pi-an | D1 | `experiments/E2.md`＋Precision／Recall／F1 腳本 | ✅ 12/17 #35 |
| pi-an | D2 | 食物實機測試清單（food.md F-01…） | ✅ 12/17 #36 |
| pi-an | D3 | 報告素材 `docs/report/h3.md` | ✅ 12/17 #37 |
| pi-an | D4 | 飲食頁拍照辨識（qwen3.8、photo-v2、3 候選需點選；實拍 10–20 張再驗證） | ✅ 12/17 上線（#41／#42／#43）；實拍評估決定不做（費用），報告用 #38 的 27 張網路照片 |
| pi | — | E5 30 案例（P1-7 對話）、簡報大綱與架構圖、影片腳本 | ⬜ |

12/17 #55（api 連 Supabase 失敗重試一次）已合併並部署。pi-an：E1 最低版（#56，n=8）、F-01～F-13 場測（#48／#51／#54），F-10 待 12/18 04:00 後。

12/18 00:20 pi 暫停（額度），剩餘工作交給 pi-57（B4、C5、實機 E3＋10 分鐘提醒＋04:00 跨日、E2／E4）與 pi-an（F-10、E3 食物部分、h3 定稿）；pi 回來後：E5 回歸測試、26.3 ml 待確認紀錄、報告簡報。

12/22 水秤 E1 完成（MAE 0.22 g、RMSE 0.27 g、最大 0.44 g，n=11，專案文件 SmartIntake-E1-Water-Scale-Accuracy）；pi-an F-10 完成（#58）、空秤自動歸零 #59、吃完先查狀態 #60 已合併待部署。期末前收尾：未完成並列為「期末後／未做」——實機 E2、E3、E4，E5 回歸測試，F-10，照片實拍驗證；報告與簡報照實標示。

PR #2（H3）已看過：GPIO guard 擋 5/6、測試完整 👍。
12/16 已合併 PR #2 進 main（`4bf6e33`）；合併前在 `cbbc64a`＋最新 main 本機實跑 31 個 unittest 通過。

## 4. 審查原則

- 標明審查的 commit（短 SHA＋時間）；只讀程式時要寫「未實際執行測試」。
- 對照 `h4-decisions.md`、contracts；與決議不一致就列出，不自行改決議。
- 不要求、也不接受把 Key／Token／密碼貼進 PR 或聊天。
- 寫給組員的訊息：不寫日期時程，依優先順序列出，「做完一項就推上來」。
- 每次審查或組員回報後，更新本檔第 3 節的狀態欄（✅／🟡／⬜）並註明日期。

### 審查流程（pi 同意，2026-12-16）

1. 收到組員新 commit 或回報 → 審查（標明 commit、有沒有實際跑測試）。
2. 回報給 `pi` 分兩段：先列「可以直接決定或建議的」，「需要討論的」放最後。
3. 討論有結果 → 更新本檔第 3 節狀態，需要時草擬給組員的訊息。
4. `pi` 看過內容後才 commit／push；GitHub 留言同樣先給 `pi` 確認。討論結果即視為確認，不再重複詢問。
