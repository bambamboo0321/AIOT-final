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
- 依審查決議，原始差值 ≥ 10 g 建立 pending，取消 500 mL 上限。Sensor Key 缺漏或無效統一回 403。日界為台北午夜。本機 tick 只提醒仍在拿起中的事件。食物秤僅共用綁定。部署前需驗證正式 device_id、成員對照、RPC 權限、Worker 自動重送、跨日排程及通知送達。

## H4 v0.2 互動展示

在 repo 根目錄執行 `.venv/bin/python -m experiments.h4_v2.demo`，開啟
[本機展示頁](http://127.0.0.1:18087/)。Ctrl+C 結束時清除該次暫存庫。
這是單人操作的展示頁，兩個測試身分和 Worker 都用公開的合成憑證，僅限本機。
請使用單一分頁。重新開始會清空這次展示的事件與通知。

依序按藍色主按鈕。T1 從 450 g 拿起，T2 換成自己，放上 620 g。
T1 換回，移走 T2 的舊杯，再放回 300 g。核對原事件編號及主人，
確認前應為 0 mL，T1 確認後應為 150 mL。另可拒絕或放回 500 g 測試補水。
移走舊杯由頁面以 session_id 記住，這次拿起不呼叫 start。
食物秤只顯示共用綁定，換人通知讀取本機 outbox。未連接硬體或 Discord。

## 2026-12-16 本機展示驗收

下載 [八步離線回放](replay/H4-Demo.html) 後用瀏覽器開啟，支援方向鍵與自動播放。
截圖中的事件編號與時間來自同一輪合成測試。每次重跑會重新產生。

| 放回重量 | 操作 | 驗證結果 |
| --- | --- | --- |
| 300 g | T1 確認 | 先 pending，確認後 150 mL 歸 T1 |
| 320 g | T1 拒絕 | 130 mL 候選紀錄標為 rejected |
| 450 g | 差值為零 | 無紀錄，基準更新為 450 g |
| 500 g | 補水 | 無紀錄，基準更新為 500 g |

四組都核對事件 ID、原主人、暫停通知、放回後的新基準。
Chrome 桌面 1024 × 920、手機視窗 390 × 844 無橫向溢位，離線回放八張截圖、方向鍵與自動播放均通過。
手機視窗測試僅檢查排版及按鈕流程。

需重建回放時，先啟動上述本機展示。下列操作會重設該展示的暫存資料並覆寫回放。
使用 Node.js 及已安裝的 Google Chrome，從 repo 根目錄執行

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

### 本機結果

- [完整回歸輸出](discord-results.txt) 共 87 項通過，含 9 項 Discord 模擬、1 項包裝整套 Worker RPC 情境的測試，以及 1 項實際 Worker 經 PostgREST 恢復量測的測試。沒有跳過，另有一項 Starlette／AnyIO 棄用警告。涵蓋傳送前斷線、已送達但回執遺失、超時提醒、他人操作、按鈕重送、拒絕與補水。
- [Worker 逐項結果](worker-results.txt) 採用 [97dce67](https://github.com/bambamboo0321/AIOT-final/tree/97dce67456189cf6ef0893fee63bc80e3e6025aa/hardware/water_worker) 原有 14 個 FSM 情境。FakeServer、本機實驗 FastAPI＋PostgreSQL、FastAPI＋PostgREST 16.8＋PostgreSQL 各通過 14/14。三輪使用同一組案例，不能加總為不同測試。新版已驗證 9.999 g 不記、10 g 記錄與 600 g 無上限。
- 另跑上游 test_runtime.py 和 lab_check.py，16/16 通過。新增的 RPC 測試使用 Worker 真實用戶端與磁碟佇列，模擬換回 T1 後斷線、重啟與重送。只產生一筆 150 mL pending 和一則給 T1 的模擬私訊。此案例包含在上述 87 項內。
- 只從 Git 取出固定提交的 FSM、FakeServer、執行模組和測試到暫存目錄。後兩輪替換 FakeServer 的建構方式，保留原狀態機和斷言。轉接器把測試代號映射到 UUID，使用本機時間，並在暫存庫模擬跨日、基準遺失和解除綁定。未測 GPIO、真實網路 Worker 或正式 Supabase。未提供 POSTGREST_BIN 時會跳過三項 HTTP 整合測試。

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

安裝本頁開頭依賴。在 repo 根目錄執行以下指令，服務只監聽 127.0.0.1:18088，文件位於 /docs。使用新建的私有暫存庫，與 18087 展示頁分開。Ctrl+C 結束清除。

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
