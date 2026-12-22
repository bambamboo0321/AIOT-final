# H4（兩台秤換人）正式上線計畫

> 2026-12-16｜負責：Web App／部署對話（`pi` 操作）｜協調：水秤 Worker 對話、組員追蹤對話
> 狀態：B1–B5 完成（2026-12-16 21:24）；B6（Worker 切換）待水秤 Worker 對話。
> 依據：[`docs/team/h4-decisions.md`](../../docs/team/h4-decisions.md)、`contracts/h4-scales.md`、`database/h4-fields.md`（PR #11）、`hardware/water_worker/README.md`（`feat/h4-water-worker`）。

## 0. 誰負責哪一段

| 段落 | 負責對話 | 內容 |
|---|---|---|
| 資料庫 migration、成員、api 重建、Web App「換成我」 | **Web App／部署** | 本檔 B1–B5 |
| 水秤 Worker 上機、停用舊流程 | **水秤 Worker** | 本檔 B6 |
| PR 審查、通知派送（Discord Receiver）、`h4_tick` 排程方案 | 組員追蹤（pi-57 實作） | 不在本檔 |

**原則**：每一步先備份或準備回滾、貼回結果確認後才進下一步。**新舊流程不可同時寫入**（舊：`hx711_auto.py` → `/internal/sensor/water-event-for-discord`；新：Worker → 五個 `/internal/sensor/*` H4 端點）。

## 1. 步驟

| 步驟 | 內容 | 影響 | 回滾 |
|---|---|---|---|
| **B1** 預檢 | Supabase 唯讀查詢，照 `database/h4-fields.md` 核對表（欄位型別、`sensor_event_id` 部分唯一索引、`water_scale_01`、成員的 `discord_user_id`） | 無 | — |
| **B2** migration | SQL Editor 執行 `database/migrations/20261216_h4_sessions.sql`（單一交易，失敗整筆回滾）。只新增 `h4` schema、`public.h4_*` RPC、`water_records.source_event_id` 欄位；不動舊資料 | 資料庫（新增欄位會短暫鎖 `water_records`） | 事先準備：`DROP` 新 RPC、`DROP SCHEMA h4 CASCADE`、`ALTER TABLE water_records DROP COLUMN source_event_id` |
| **B3** 成員 | `INSERT INTO h4.members` ：pi、pi-an、pi-57（＋需要時 T1–T5） | 資料庫 | `DELETE` 該列（綁定中的人先換下） |
| **B4** api 重建 | 接上 H4 路由（`h4_rpc.create_router`，四個使用者入口＋五個 sensor 端點）、設定 `WEBAPP_ORIGIN=https://smartintake.bambamboo.xyz`；同時部署 Web App「換成我」卡片 | api 中斷約 30 秒 | 既有 image tag／備份（`deploy/web-app/README.md` 流程） |
| **B5** 驗證 | Web App 查狀態、「換成我」、版本衝突；Discord `/water`、N2、N3 回歸；`/internal/sensor/*` 無 Key 403 | — | — |
| **B6** Worker 切換 | 見第 2 節 | 水秤記錄流程 | 停新 Worker、啟回舊服務 |

B1–B5 完成時，**舊流程照常運作**（新端點存在但沒人呼叫）。真正切換只發生在 B6。

## 2. B6：水秤 Worker 切換（給水秤 Worker 對話）

> **狀態：✅ 已切換（12-17 22:15）**。Pi 執行 `hardware/water_worker`（`8f6efaa`，已併入 main），舊 `smartintake-hx711.service` stop＋disable，新 `smartintake-water-worker.service` start＋enable。驗收：喝水 70 ml → Discord 確認 → Web App 今日 70 ml ✅。換人＋恢復 ✅（12-17 22:12 單人兩帳號：拿起 534.1 g → 換人暫停 → 換回 → 放回 517.6 g → 恢復 16.49 ml 記給原主人）。**未測**：10 分鐘提醒、三人實機 E3。回滾見 `hardware/water_worker/README.md`。**12-17 23:11 更新**：部署 PR #52（換人後認回自己沒動過的杯子，±2 g），見 1b 執行紀錄。

### 切換前要準備好

| 項目 | 說明 |
|---|---|
| 讀值來源 | `runner.py --reader 模組:函式` 接現行 HX711 讀值（`hx711_raw`／`read_stable_weight`），**不重寫讀值程式**；被濾掉的異常樣本不得送出 |
| 設定 | API base `http://127.0.0.1:18081`、`X-SmartIntake-Sensor-Key`（Pi `secrets/sensor.env`）、`device_id=water_scale_01`、outbox 目錄（700／600） |
| Discord 私訊 | 確認私訊用 Bot Token（Pi secrets），按鈕沿用 `si:confirm:{record_id}`／`si:reject:{record_id}` |
| 即時重量 | 依 `contracts/scale-live.md` 第 4 節推送 `POST /internal/scales/live`（`kind: "water"`、`state` 用 FSM 狀態、失敗就丟，timeout ≤ 1 秒） |
| systemd | 新 unit（例如 `smartintake-water-worker.service`，User=pi、Restart=on-failure）；**先建立、不 enable** |
| 演練 | 用 `--replay` 對正式 api（B4 之後）跑一次，或至少確認 `GET /internal/sensor/devices/water_scale_01/binding` 回 200 |

### 切換順序

1. 確認沒有人正在拿杯子、沒有 pending 的舊事件需要處理。
2. `systemctl stop smartintake-hx711.service`（並 `disable`，避免重開機後雙寫）；必要時一起停 `smartintake-outbox-retry.timer`。
3. 在 Web App 或 Discord「換成我」→ 放杯取得基準。
4. `systemctl start smartintake-water-worker.service`，看 log；Web App 即時重量卡片應出現。
5. 測：正常喝水 → Discord 私訊 → 確認 → Web App 今日飲水增加；換人 → 暫停 → 換回 → 恢復。
6. 穩定後才 `enable` 新服務；舊 `/internal/sensor/water-event-for-discord` 保留不刪，由 `pi` 另行決定停用時間。

### 回滾

`stop` 新 Worker → `start`／`enable` 舊 `smartintake-hx711.service`。H4 資料表保留供對帳，不刪除。

## 1b. 執行紀錄

| 步驟 | 結果 |
|---|---|
| B1 預檢（12-16 20:58） | 部分唯一索引 `idx_water_sensor_event_id … WHERE (sensor_event_id IS NOT NULL)` ✅；`water_records` 無觸發器 ✅；`water_scale_01` 存在 ✅ |
| B2 migration | 預檢時發現**已套用**（`h4` schema、`source_event_id`、5 個 RPC 都在）。核對：綁定為初始狀態（version 0）、無成員、無事件、無 H4 寫入紀錄；5 個函式本體 md5 與 repo（`7b95da8`＝`5e4d2e8`）一致；`service_role` 可執行、`anon` 不可 ✅ |
| B4 api 重建（12-16 21:19，PR #16，TS=`20261216_211620`） | `webapp.env` 加 `H4_ENABLED=true`、`WEBAPP_ORIGIN=https://smartintake.bambamboo.xyz`；log `H4 scale routes enabled` ✅；`/health` 200、`/app/api/scales/status`／`switch` 未登入 401、`/internal/sensor/*` 無 Key 403、8080 走不到 `/internal/sensor/*`（404）✅。回滾：`backups/api-pre-h4-20261216_211620.tar.gz`、image `api-smartintake-api:pre-h4-20261216_211620`、`secrets/webapp.env.pre-h4-20261216_211620` |
| 成員清理（12-16 21:46） | 其他對話曾加入 P17-T1／T2／T3／T5，已移除（測試帳號的 Discord ID 是假的，綁到它們會讓正式秤的事件送不到人、干擾 E3）。需要模擬 E3 時再加。現在成員：bambamboo、波吉王子、Coffee__YA3 |
| PR #19 部署（12-16 21:55，TS=`20261216_215221`） | migration `20261216_h4_food_binding_read.sql` 已在正式庫（`h4_sensor_read` 本體 md5 `0d333cb1…` 一致）；api 只更新 `h4_http.py`。`binding` water／food → 200（同一 session、version 3）、其他裝置 403 `DEVICE_DENIED` ✅ |
| Discord 指令（12-16 22:27，PR #20＋#24，TS=`20261216_222239`） | Receiver 重建（PR #24 補上 Dockerfile 漏複製的 `h4_switch_ui.py`）；`register_h4_commands.py` 註冊 `/switch-user`、`/scale-status`。實測：`/scale-status` 顯示 bambamboo v3、`/switch-user` 本人重選維持 v3、pi-57 換人 → v4，Web App 同步顯示「波吉王子」✅。回滾：`backups/receiver-pre-h4cmd-20261216_222239.tar.gz`、image `discord-receiver-discord-receiver:pre-h4cmd-20261216_222239` |
| 食物三表 migration（PR #23） | 由其他對話執行（pi 告知 12-16 22:20）；本檔未另行核對 |
| 食物秤即時重量（12-16 22:28） | pi-an 的 food-live 服務已推送：Web App 卡片顯示食物秤（state `EMPTY`、−6 g、穩定）。水秤仍離線（B6 未切換） |
| 飲食 API 第一階段（12-16 23:02，PR #25→#28，TS=`20261216_225117`） | `FOOD_ENABLED=true`；PR #28 把 #25 從 `db/food-records` 帶進 main 並補 `Dockerfile` 的 `food.py`。登入後 `/app/api/food/today` 回 `{date, records, open, incomplete, untagged, totals}` ✅ |
| 飲食第二階段＋H4 通知＋tick（12-16 23:12，PR #27、#18、#29，TS=`20261216_230723`） | api：`food_tagging`、`h4_notifications` migration 由其他對話執行；`webapp.env` 加 `GROQ_API_KEY`（新建 `smartintake-api` 金鑰，於 Pi 以隱藏輸入寫入）；PR #29 補 `Dockerfile` 漏的 `nutrition_estimate.py`（缺少會讓 api 無法啟動）。Receiver：`h4_ui.py`、`h4_dispatch.py`。檢查：food search／h4 tick 無認證 401、8080 碰不到 `/internal/h4/tick`、Receiver 匯入 OK、無效簽章 401 ✅。**tick**：PR #29 改為執行 `h4_dispatch.py`（tick＋派送＋ack；原 unit 只入列不派送，且把內部金鑰放在 curl 參數、讀不存在的 `internal.env`），`EnvironmentFile`＝`api.env`、`discord.env`。安裝 `/etc/systemd/system/smartintake-h4-tick.{service,timer}`，`enable --now` timer；首次執行送出 3 則今日換人的積存通知 ✅。停用：`sudo systemctl disable --now smartintake-h4-tick.timer`。回滾：`backups/pre-notify-20261216_230723.tar.gz`（api、web-dist、discord-receiver）、兩個 image tag `pre-notify-20261216_230723`、`secrets/webapp.env.pre-notify-20261216_230723` |
| 通知防護（12-17 11:09，PR #31，TS=`20261217_110855`） | migration `20261217_h4_notification_guards` 由其他對話執行（api 不需更新：`h4_outbox_ack` 本來就回 `outcome: acked`）。Receiver 更新 `h4_ui.py`、`h4_dispatch.py`（DM 加 nonce 防重送、收件者／頻道 ID 格式檢查、ack 失敗算 failed、輸出只印筆數）並重建；tick 直接讀 `~/smartintake/discord-receiver/` 的同一份檔案，換檔期間先停 timer。檢查：容器與主機 `import` OK、無效簽章 401、手動跑 tick → `{"delivered": 0, "failed": 0}`（新格式）、timer 已重啟每 60 秒；Discord `/water`（0 / 2250 mL）、`/ping`（Pong）回歸 ✅。另：`TS=20261217_110515` 那次因 Mac 路徑錯誤沒拿到新檔，重建內容不變，可忽略。回滾：`backups/receiver-pre-pr31-20261217_110855.tar.gz`、image `discord-receiver-discord-receiver:pre-pr31-20261217_110855` |
| 照片辨識（12-17 20:45，PR #41＋#42，TS=`20261217_204406`） | api 更新 `food.py`、新增 `food_photo.py`、`Dockerfile`（COPY 補 `food_photo.py`）、`requirements.txt`（`opencc-python-reimplemented==0.1.7`）並重建；`GROQ_API_KEY` 沿用 `webapp.env`。前端以 `rsync -a --delete` 同步。**Nginx 8080**：原本全區塊 `client_max_body_size 16k` 會讓照片在 Nginx 就被擋（413），另加 `location = /app/api/food/photo-candidates`（只此路徑 5m，其他維持 16k；以 Python 就地改寫保留單檔掛載 inode，`nginx -t` 通過後 reload；repo 同步於 `deploy/web-app/nginx-webapp.conf`）。檢查：`/health`、`/app/` 200；容器 `import food_photo, opencc` OK；四組 routes＋static 在；2 MB POST 照片路徑 → 401（到得了 api）、其他路徑 → 413、port 80 `/app/` 404 ✅。手機實測拍照候選：待確認。回滾：`backups/api-pre-photo-20261217_204406.tar.gz`（api、web-dist）、image `api-smartintake-api:pre-photo-20261217_204406`、`~/smartintake-webhook-proxy/default.conf.pre-photo-20261217_204406`（用 `cat … > default.conf` 還原再 reload） |
| Groq 新金鑰＋PR #43（12-17 21:44） | pi-an 回報 21:30 `/ai-estimate` 503：容器仍用舊 Groq 金鑰。pi 於 `secrets/webapp.env` 換新金鑰；api 只更新 `food.py`（PR #43：`/ai-estimate` 每人每分鐘 6 次，與照片辨識共用計次函式）並重建（重建才會重讀 env_file）。檢查：`/health` 200、容器 `food.py` 含 `FOOD_ESTIMATE_RATE_PER_MIN`、四組 routes＋static 在；金鑰 sha256 前 8 碼 env file＝容器（不印金鑰）；容器內打 Groq：`openai/gpt-oss-20b`、`qwen/qwen3.8-27b` 皆存在，估算「雞腿便當」成功 ✅。已在 #27 通知 pi-an。TS=`20261217_214328`。回滾：`backups/api-pre-pr43-20261217_214328.tar.gz`、image `api-smartintake-api:pre-pr43-20261217_214328` |
| 收回公開表權限（12-16，PR #22，`20261216_revoke_public_table_grants.sql`） | 由 pi 在正式庫執行（本對話補記，**不要重跑**）；以 `information_schema.table_privileges` 確認 `water_records` 對 `anon`／`authenticated` 已無權限（見 `docs/team/tracking.md`） |
| 飲食頁說明卡（12-17 21:5x，PR #46，前端） | 移除舊的「拍照估算・未來功能」卡片，改為拍照辨識入口說明；`rsync -a --delete` 同步 `web-dist`，備份 `backups/web-dist-pre-pr46-*.tar.gz`。（同晚 `TS=20261217_215450` 那次在 #46 合併前打包，內容未變，可忽略） |
| 飲食頁實機全流程（12-17 21:58，pi） | 實體食物秤：吃前 → 拍照辨識／標記「披薩(夏威夷)」（資料庫）→ 吃完，吃掉 535 g、1422 kcal，今天合計同步；「改」「取消標記」「刪除」按鈕顯示 ✅ |
| Supabase 連線重試（12-17 23:50，PR #55，TS=`20261217_234959`） | 起因：12-17 22:58 起約 15 分鐘 api `Database connection error: URLError`、水秤 Worker 查 binding 逾時。容器內診斷：DNS 正常（只有 IPv4）、Supabase 兩個 Cloudflare IP 之一 TCP 連續逾時，數分鐘後兩個 IP、路由器、1.1.1.1 皆 60/60；Wi-Fi −49 dBm、無斷線、無 Tailscale exit node → Pi 對外／Cloudflare 那段短暫不通（Cloudflare 當天有「Asia Pacific 網路效能」事件，時間重疊，未證實）。修正：`db_request` 對 `URLError`（請求未送達）等 0.5 s 重試一次，讀取逾時與 HTTP 錯誤不重試；每次逾時 10 s → 6 s。只換 `app.py` 重建 api（`tests/` 不進 image）。檢查：`/health`、`/app/` 200、`/app/api/scales` 401、容器 `app.py` 含 `DB_CONNECT_ATTEMPTS`、四組 routes＋static、重建後 1 分鐘 17 筆 200 ✅。之後 log 出現 `URLError (retry 1)` 代表重試生效。回滾：`backups/api-pre-pr55-20261217_234959.tar.gz`、image `api-smartintake-api:pre-pr55-20261217_234959` |
| 吃完先查狀態再讀秤（12-22 17:16，PR #60，TS=`20261222_171345`） | 只換 `food.py` 重建 api：`/records/{id}/after` 先 `food_expire`＋查紀錄，不存在 404 `NOT_FOUND`、非 open 409 `INVALID_STATE`，之後才讀秤（`food.md` 4.2；RPC 仍會再檢查）。上次 api 部署後 `backend/api` 只有此執行檔變更。檢查：`/health`、`/app/` 200、容器 `food.py` 含 `require_open`、`app.py` 仍含 PR #55 重試（3）、四組 routes＋static ✅。回滾：`backups/api-pre-pr60-20261222_171345.tar.gz`、image `api-smartintake-api:pre-pr60-20261222_171345` |
| 照片可從相簿選（12-22 17:23，PR #62，前端，TS=`20261222_172328`） | 只更新前端：拿掉 `capture="environment"`，手機可選相機或相簿；按鈕改「拍照或選照片辨識」、說明卡標題改「照片辨識」。`rsync -a --delete` 同步 `web-dist`。檢查：`web-dist` 含新字串、`/app/` 200 ✅。回滾：`backups/web-dist-pre-pr62-20261222_172328.tar.gz` |
| B5 驗證（12-16 21:24） | 正式網址：組員換成自己 → pi 換回，`h4.binding` version 3、owner bambamboo ✅；Discord `/water` 回歸 ✅ |
| Mac 實測（12-16 21:14） | 正式庫第一次綁定 → pi（version 1）✅；Discord `/water` 回歸 ✅ |
| B3 成員（12-16 21:07） | `bambamboo`（pi）、`波吉王子`（pi-57）、`Coffee__YA3`（pi-an）。T1–T5 未加入（E3 需要時再加） |
| 水秤 Worker 認回自己的杯子（12-17 23:11，PR #52） | 前提：PR #53 的 `owner_id` migration 已在正式庫（pi 告知 12-17 22:52）。Mac `git archive` main（`65b731f`）→ Pi `/tmp/ww-src`（Pi 無 GitHub 權限）；Pi 上單元測試 OK；`~/smartintake/hardware/water_worker` 備份為 `water_worker.bak-8f6efaa` 後替換（`CHECK_OWN_CUP` 6 處）；`systemctl restart smartintake-water-worker` → active，`start … dm=True live=True`、`binding 14`、`baseline 517.6 g` ✅。部署前 22:58–23:10 api 間歇 `Database connection error: URLError`（3 分鐘 31 次），Worker 查 binding 偶爾逾時、outbox 0 筆未受影響；Pi 主機 DNS 正常、curl binding 10/10 成功，疑為 api 容器到 Supabase 的連線，已交 Web App／部署對話追查。**實測（12-17 23:34–23:38）**：v15 換 an、杯子被拿起放回 473.5 g（an 記憶；第一次拿起不算）→ v16 換人：秤上 473.5 g 與該人記憶 491.5 g 差 18 g → 照原規則 ✅ → v17 換回 an：473.6 g 與 an 記憶差 0.1 g → 2 秒內自動送 baseline ✅ → an 第一口 473.5 → 453.9 g，pending 19.63 ml 記給 an ✅。另：23:15 拿起、23:32 放回的事件 pending 26.3 ml（杯子離秤約 16.5 分鐘，10 分鐘提醒是否送達待 pi 確認）。回滾：`cd ~/smartintake/hardware && rm -rf water_worker && mv water_worker.bak-8f6efaa water_worker && sudo systemctl restart smartintake-water-worker.service` |

## 3. 通知派送與 tick（✅ 12-16 23:12 上線，見執行紀錄）

- 換人通知與 10 分鐘提醒的**派送**（outbox → Discord Receiver），以及提醒按鈕。pi 決定：等 pi-57 的 PR，先不上線也沒關係。
- `h4_tick` **排程**（跨日標記 incomplete、提醒入列）。

未完成時 B6 仍可上線，但被換下的人收不到通知、跨日暫停事件要靠下次 `h4_status` 查詢才會被忽略。
