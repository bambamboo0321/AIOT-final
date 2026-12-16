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

## Worker 相容性驗證（2026-12-16）

[逐項輸出](worker-results.txt) 使用 [Worker f186359](https://github.com/bambamboo0321/AIOT-final/tree/f186359caa0c9a5948b96cad1cb3340173655bd9/hardware/water_worker) 的同一套 12 個情境。FakeServer 通過 12/12，FastAPI TestClient 搭配暫存 PostgreSQL 通過 12/12。另跑 H4 自有測試 20/20 通過，1 項 Starlette／AnyIO 棄用警告。

安裝本頁開頭的依賴後，在 repo 根目錄執行以下指令。若本機已有指定 commit，可略過 fetch。腳本從 Git 讀取固定版本到暫存目錄，無須切換分支。

```sh
git fetch origin feat/h4-water-worker
.venv/bin/python -m experiments.h4_v2.worker_compat
.venv/bin/python -m pytest -q experiments/h4_v2
```

第二輪只替換測試中的 FakeServer 建構方式，保留原 Worker 狀態機與斷言。Bridge 將 U1–U3 映射至 T1–T3，將事件代號換成 UUID，透過本機 API 執行切換及量測，再查詢紀錄與通知佇列。跨日、基準遺失、解除綁定由測試直接在暫存庫模擬。這些測試不驗證正式排程、網路、Discord 送達或 GPIO。

**尚待對齊**　FakeServer 將差值四捨五入到小數兩位後檢查 10 g 下限，未設上限。H4 直接以原始差值 ≥ 10 g 判斷，亦無上限。這 12 個情境未涵蓋 9.999 g 等近門檻的小數差異。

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

未指定執行檔會跳過 HTTP 整合案例，不能當作完整驗收。這次 76 項全通過，含 14 項 test_postgrest.py 測試，1 項 Starlette／AnyIO 棄用警告。這組測試用 legacy_fixture.sql 模擬既有資料表與角色，套用待審 migration，使用非超級使用者切至 service_role。PostgREST 只聽 loopback，資料庫只聽私有 Unix socket。本機 gateway 模擬 Supabase 的路徑前綴與 apikey 轉角色，HTTP 測試使用實際 app.db_request，依序驗證四個換人／查詢和五個感測端點。新 RPC 從拿起觀測時間 observed_at 起算十分鐘。

未連正式 Supabase、Pi 或 Discord，未建置 Docker 映像。上線前仍需驗證正式 DDL、既有權限、代理、排程與通知送達。
