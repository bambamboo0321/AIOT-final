# H4 v0.2 水秤 API 本機驗證

2026-12-16。依 [契約](https://github.com/bambamboo0321/AIOT-final/blob/f377e928c730456eb4bff05c488df0437dc330a8/contracts/h4-session.md) 及 [實機 E3 計畫](https://github.com/bambamboo0321/AIOT-final/blob/f377e928c730456eb4bff05c488df0437dc330a8/experiments/E3-field.md)。測試建立自己專用的原生 PostgreSQL，使用私有 Unix socket，完成後關閉並清除。不讀正式 secrets。schema.sql 只用於空白暫存庫，固定一個場域、八組合成身分與測試 Discord ID。

在 repo 根目錄以 Python 3.12 執行

```sh
.venv/bin/python -m pip install -r backend/api/requirements.txt pytest httpx pgserver==0.1.4 'psycopg[binary]==3.3.10'
.venv/bin/python -m pytest -sv experiments/h4_v2
```

初版水秤測試使用本機 PostgreSQL 16.2，20 項通過，1 項 Starlette／AnyIO 棄用警告。案例涵蓋兩種鎖順序、換人通知佇列、恢復、補水、十分鐘提醒、跨日、確認權限、重送與 H4-26。這是本機 API 測試，未跑實機 E3。舊 experiments/h4_mock、#6 展示及 #8 接入仍採用舊行為，不能直接切換上線。

## 組長對接

- sensor.py 提供契約的五個 /internal/sensor 端點，api.create_app 注入本機連線工廠、合成身分與 Worker 金鑰。測試用 /h4 指令只模擬已驗證的身分。正式 Receiver、身分映射、排程與派送尚待對接。沒有修改現行 water-event-for-discord。
- 本機白名單暫用 water_scale_01。Worker 需每 5 秒讀 binding。切換時若還有杯子，先等舊杯移走；已空秤則等穩定放杯。只送第一個可信穩定值至 baseline。若拿起前還沒有 baseline，API 會回 409 NO_BASELINE。完整範例見 test_water.py 的 test_worker_resume 和 test_h4_26_worker_trace。
- 成功回應與已保存的衝突均使用原操作、ID、相同內容重送。回覆保留原始 recipient_discord_id，Worker 須用 record_id 去重確認私訊。暫停事件由 baseline 唯一恢復，舊 complete 即使延遲也不寫新讀值。換人通知與提醒意圖保存在 outbox，Worker 以 GET event 核對再通知，不可由兩個派送者重複送。實驗庫提醒以伺服器接受 start 的時間為基準，observed_at 另存供核對。
- 依審查決議，原始差值 ≥ 10 g 建立 pending，取消 500 mL 上限。Sensor Key 缺漏或無效統一回 403。水秤日界為台北時間 04:00。本機 tick 只提醒仍在拿起中的事件。食物秤僅共用綁定。部署前需驗證正式 device_id、成員對照、RPC 權限、Worker 自動重送、跨日排程及通知送達。

## H4 v0.2 三人雙秤展示

直接用瀏覽器開啟 [11 步離線回放](replay/H4-Demo.html)，可用方向鍵、上一步、下一步或自動播放。回放內嵌本機操作取得的合成快照，不需要服務或網路。

若要改重量、拒絕飲水或測試跨人代填，在 repo 根目錄執行 `.venv/bin/python -m experiments.h4_v2.demo`，開啟 [本機互動頁](http://127.0.0.1:18089/)。單人單分頁操作。重新開始會重設本次暫存庫，Ctrl+C 結束清除。

1. T1 連餐盒記錄 612 g，從 450 g 基準拿起水杯。T2 接手後只暫停水事件，T1 的餐點仍為 open。
2. T2 建立 620 g 水杯基準，T3 再換成自己。比較兩卡的目前綁定與原始歸屬。第 6 步可按「測試 T3 代填」，H3 food_after 回 404 NOT_FOUND，資料不變。
3. T1 換回並移除舊杯。放回 300 g 恢復原事件，再由本人確認 150 mL 或拒絕。也可輸入 441 g、450 g 或 500 g 示範未達 10 g、未減重或補水。
4. T1 在原餐點記錄吃後連容器 212 g，可修改為 5–612 g 的整數。預設結果為 400 g，餐點編號保持不變，吃前與吃後的綁定版本為 v1 與 v4。

本機展示使用 H4 lab station，以 SQL view 對應同一份綁定給 H3 food_before、food_after RPC。合成秤重直接由展示端點輸入，未驗證實體感測、正式 App 登入、即時讀值新鮮度、營養標記或真實 Discord 送達。展示者可查看三個測試身分的紀錄，只供本機教學，不能部署。這些結果不列入實機 E3。

### 重建與驗證

需本機展示已啟動，且已安裝 Node.js、Google Chrome 與 playwright-core。capture 會重設 18089 的暫存資料，跑 6 組情境並保存第一組快照。build 覆寫離線頁。verify 在斷網下驗證 11 步、版面與播放控制。

```sh
cd experiments/h4_v2/replay
npm install --no-save --no-package-lock playwright-core
node capture.cjs
python3 build.py
node verify.cjs
```

## Discord 私訊模擬與 Worker 相容性（2026-12-16）

在 repo 根目錄依本頁開頭安裝測試依賴後執行。已取得指定 Worker 提交時可略過 fetch。最後一行需將路徑換成本機 PostgREST 執行檔，並確保可載入 libpq。

```sh
.venv/bin/python -m experiments.h4_v2.discord_sim
git fetch origin feat/h4-water-worker
.venv/bin/python -m experiments.h4_v2.worker_compat
POSTGREST_BIN=/path/to/postgrest .venv/bin/python -m pytest -v --tb=short experiments/h4_v2
```

### 示範流程

1. T1 在 14:02 拿起 450 g 的杯子。模擬時鐘前進十分鐘，T1 收到「還在使用／取消這次」，選擇繼續。
2. 14:13 T2 換成自己，T1 收到換人者、時間和暫停事件 ID。T2 的 600 g 只作自己的基準。
3. 15:10 T1 換回，T2 收到通知。T1 放回 300 g，只有 T1 收到 150 mL 待確認私訊。程式模擬本人確認並印出 confirmed。

展示採用合成 Discord ID，畫面只印末三碼。它會自動模擬按鈕，不需輸入 Token。Receiver 模擬讀取 h4_lab.outbox，Worker 確認私訊模擬從 pending 紀錄取得收件人，以 record_id 去重。點擊僅信任模擬的互動發送者，互動 ID 以 UUID5 重送。換人後舊提醒按鈕失效，未送達的過期提醒會略過。此處的訊息去重只保證在同一個記憶體收件匣有效。沒有驗證真實 Discord 簽章、網路送達、程序重啟或正式排程。

### 本機結果（2026-12-17）

- [完整回歸輸出](receiver-local-results.txt) 共 124 項通過，沒有跳過。Starlette 使用 AnyIO 舊別名，出現一項棄用警告。測試涵蓋舊回執升級、按鈕授權、重送、換人後按鈕失效與取消／放回兩種先後順序。
- [Worker 8f6efaa 逐項結果](worker-8f6efaa-results.txt) 包含 FakeServer 和實驗 FastAPI＋PostgreSQL 各 16/16 個 FSM 情境，以及 22 項上游執行、模擬讀值、即時傳輸與實驗 API 測試。完整回歸中的 test_upstream_rpc 另用 PostgREST＋PostgreSQL 通過同一組 16 個情境，不重複加總。
- test_cancel_then_worker_reestablishes_baseline 透過本機 FastAPI、PostgREST、暫存 PostgreSQL 與 Worker 磁碟佇列驗證[取消契約](../../contracts/h4-notifications.md)。450 g 拿起後取消，放回 300 g 的舊事件被拒，重新建立 300 g 基準後再放回 200 g，只產生一筆 100 mL 待確認紀錄及一則模擬私訊。
- 需有 Git 物件 8f6efaa 和本機 POSTGREST_BIN 才能完整重跑。只從 Git 讀取固定版本到暫存目錄。GPIO、Discord 與即時傳輸使用模擬，不連正式服務。舊版結果可參考 [97dce67](worker-results.txt) 及[早期回歸](discord-results.txt)。

## App／Discord 共用切換與狀態（2026-12-16 本機提案）

[共用介面契約](../../contracts/h4-scales.md) 的四個路徑已採用。兩台秤共用一份綁定。查詢為唯讀且不鎖列；省略 device_id 查場域，指定 water_scale_01 或 food_scale_01 查共用綁定，其他值回 422。沒有更改舊版 /internal/discord/h4、正式 Web App、Receiver、Worker 契約或舊展示。

| 入口 | 方法與路徑 | 身分及輸入 |
| --- | --- | --- |
| App 查詢 | GET /app/api/scales/status | 已簽章的 si_session Cookie，query 可帶 device_id |
| App 換成我 | POST /app/api/scales/switch | 同一 Cookie，JSON 傳 request_id (UUID)、expected_version (非負整數) |
| Discord 查詢 | POST /internal/discord/h4/scales/status | X-SmartIntake-Internal-Key，JSON 傳 discord_user_id，可帶 device_id |
| Discord 換成我 | POST /internal/discord/h4/scales/switch | 同一 Receiver 金鑰與身分，另傳 request_id、expected_version |

Web 只用已驗證 Cookie 內的 uid 對應 app_users.id。Discord 只信任已驗簽的 Receiver，必須由 Receiver 取互動本人的 Discord ID，不能用使用者輸入的 ID。本機以合成 UUID 或受信任的 Discord ID 對應同一份成員白名單。前端不可取得 Receiver 或 Worker 金鑰。正式上線前需核對 app_users、反向代理 Origin、Receiver 驗簽與成員管理。

四個入口共用 200 回應。以下為 T2 接手、T1 查詢的範例。

```json
{
  "outcome": "status", "state": "active", "owner": {"id":"00000000-0000-4000-8000-000000000002", "name":"測試使用者 2"}, "is_mine": false,
  "version": 2, "session_id": "323ec727-2864-4838-9518-4b874b2fbf9f",
  "ready": false, "water_state": "idle", "my_water_state": "suspended"
}
```

- owner.id 與 owner.name 分別來自 app_users.id 和 display_name，未綁定為 null。實驗以 h4_lab.app_users 合成資料模擬正式欄位，保留 T1 等代號供測試內部使用。
- outcome 為 status、changed 或 unchanged。同人重選不改版本、不清基準、不重發通知。未綁定時 owner 與 session_id 為 null，初始 version 為 0。
- water_state 對應目前綁定者，my_water_state 只對應查詢者。idle 閒置、lifted 拿起中、suspended 暫停中。閒置且已綁定但 ready=false 表示等待穩定基準。換回本人後仍為 suspended，直至第一個有效基準恢復量測。待確認紀錄不算進行中事件。沒有回傳體重、杯重、他人事件編號或 Discord ID。
- 按下「換成我」時，傳入畫面顯示的 version 作為 expected_version，每次新操作產生一個 UUID。若 Discord 使用數字 interaction ID，Receiver 需為同一互動保留相同 UUID。503 或斷線以相同 ID 和內容重試。重送回原快照，之後重新查詢最新狀態。
- 錯誤以 HTTP 狀態及 detail 表示。401 認證失敗，403 非成員或來源不符，422 輸入不符。409 VERSION_CONFLICT 需重讀後由本人重新操作，409 IDEMPOTENCY_CONFLICT 表示請求 ID 已綁定其他內容或成員。503 暫時無法服務。

### 本機重現

安裝本頁開頭依賴。在 repo 根目錄執行以下指令，服務只監聽 127.0.0.1:18088，文件位於 /docs。使用新建的私有暫存庫，與 18089 展示頁分開。Ctrl+C 結束清除。

```sh
.venv/bin/python -m experiments.h4_v2.scales_lab
```

本機 Web 換人預設只接受 Origin 為 `http://127.0.0.1:18088`。若設定 WEBAPP_ORIGIN，請同步調整 curl 的 Origin。

將啟動時印出的四行測試變數貼到第二個終端機。Cookie 一小時有效，服務重啟後憑證重建。只使用合成資料。以下從未綁定開始，先由 T1 在 App 接手，再由 T2 在 Discord 接手。

```sh
base=http://127.0.0.1:18088
curl -s -b "si_session=$T1" "$base/app/api/scales/status?device_id=water_scale_01"
curl -s -b "si_session=$T1" -H "Origin: $base" -H 'Content-Type: application/json' \
  -d "{\"request_id\":\"$(uuidgen)\",\"expected_version\":0}" "$base/app/api/scales/switch"
curl -s -H "X-SmartIntake-Internal-Key: $RECEIVER" -H 'Content-Type: application/json' \
  -d "{\"discord_user_id\":\"$DID_T2\"}" "$base/internal/discord/h4/scales/status"
curl -s -H "X-SmartIntake-Internal-Key: $RECEIVER" -H 'Content-Type: application/json' \
  -d "{\"discord_user_id\":\"$DID_T2\",\"request_id\":\"$(uuidgen)\",\"expected_version\":1}" "$base/internal/discord/h4/scales/switch"
curl -s -b "si_session=$T1" "$base/app/api/scales/status?device_id=water_scale_01"
```

[前一輪本機驗證結果](scales-results.txt) 通過 62 項（另有 1 項 Starlette／AnyIO 棄用警告）。涵蓋並發、重送、非成員、代選、多人暫停、恢復及鎖逾時。Worker 原 12 個情境在 FakeServer 與 FastAPI＋PostgreSQL 各通過 12 項。另以本機 HTTP 呼叫四個入口，確認 T1 能讀到 T2 接手後的 v2。沒有執行實機 E3。

## PostgREST 與正式欄位相容性

[欄位核對表](../../database/h4-fields.md) · [逐項輸出](postgrest-results.txt)。依本頁開頭安裝測試依賴，另準備本機可執行的 PostgREST 16.8 和 libpq。從 repo 根目錄執行

```sh
POSTGREST_BIN=/path/to/postgrest .venv/bin/python -m pytest -v --tb=short experiments/h4_v2
```

未指定執行檔會跳過 HTTP 整合案例，不能當作完整驗收。前一輪 76 項全通過，含 14 項 test_postgrest.py 測試，1 項 Starlette／AnyIO 棄用警告。這組測試用 legacy_fixture.sql 模擬既有資料表與角色，套用待審 migration，使用非超級使用者切至 service_role。PostgREST 只聽 loopback，資料庫只聽私有 Unix socket。本機 gateway 模擬 Supabase 的路徑前綴與 apikey 轉角色，HTTP 測試使用實際 app.db_request，依序驗證四個換人／查詢和五個感測端點。新 RPC 從拿起觀測時間 observed_at 起算十分鐘。

未連正式 Supabase、Pi 或 Discord，未建置 Docker 映像。上線前仍需驗證正式 DDL、既有權限、代理、排程與通知送達。

## 部分唯一索引與兩位小數相容性

[本機回歸輸出](migration-results.txt) 共 102 項通過，未跳過，1 項 Starlette／AnyIO 棄用警告。依上一節指令執行，需先取得上文指定的 Worker 提交。使用合成資料，未連線正式服務。

- 本機替身以 `WHERE sensor_event_id IS NOT NULL` 建立部分唯一索引。驗證 migration 保留索引，允許多筆 NULL，阻擋相同非空事件 ID。另測完整唯一約束。沒有索引、非唯一、複合鍵、其他欄位、只涵蓋 NULL 或只涵蓋 pending 時，預檢都會失敗並回滾。
- 一般放回與暫停恢復皆使用原始重量計算。9.999 g 不寫入，10 g 寫入。450.006 − 300.004 = 150.002，紀錄保存 450.01、300.00 和 150.00 mL。900.005 − 300.000 入庫後為 600.01 mL。事件與新基準保留原始精度。

## E3 本機模擬（H4 v0.2）

[圖表](e3_results/e3.png) ｜ [逐步操作](e3_results/operations.csv) ｜ [紀錄稽核](e3_results/records.csv) ｜ [統計](e3_results/summary.csv) ｜ [實驗說明](e3_results/README.md)

在 repo 根目錄使用本頁開頭的 Python 環境和 matplotlib。重跑時預設會覆寫本版的輸出，改用其他種子時請指定不同的 --out。只重畫圖表可使用第二行指令。第三行稽核預設輸出。

```sh
.venv/bin/python -m experiments.h4_v2.e3 --seed 20261215
.venv/bin/python -m experiments.h4_v2.e3_plot
.venv/bin/python -m pytest -q experiments/h4_v2/test_e3.py
```

預設圖表使用 macOS 蘋方，其他平台請備妥 Noto Sans CJK TC。舊版 E3 模擬（in-memory mock）保留在 feat/h4-e3-simulation。實機實驗另見 [E3-field.md](../E3-field.md)。

## C6 本機驗證（2026-12-17）

[增量 SQL](../../database/migrations/20261218_h4_binding_owner_day.sql) 依序接在 h4_sessions、h4_food_binding_read 之後。兩秤 binding 回傳目前主人的 owner_id，未綁定為 null。[邊界測試](test_c6.py) 只在隔離交易替換時鐘，以 UTC 連線驗證台北時間跨午夜、03:59:59.999999、04:00 及新日第一筆暫停事件。分別測試先跑 tick 和直接換回，並核對唯讀查詢、紀錄歸屬及重套 SQL 後的權限。

- 設定本機 POSTGREST_BIN 後，在專案根目錄執行 `python -m pytest -q experiments/h4_v2`。173 項通過，Starlette／AnyIO 棄用警告 1 項。
- 另取 PR #52 的 e2720a1 獨立執行 test_own_cup.py，9 項及 2 個子測試通過。這組測試使用模擬重量。
- E3 本機 PostgreSQL 模擬（種子 20261215）共 1,000 次操作，186 次換人，51 次恢復皆符合預期，10 件跨日未完成。189 筆可比對紀錄中錯誤歸屬 0 筆。沿用歷史操作代碼 midnight，模擬時間推進至次日 04:01。保留原有 CSV，本次結果不列入實機驗收。
