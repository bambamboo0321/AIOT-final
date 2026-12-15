# H4 本機雙秤模擬

依 [H4 Draft v0.1](../../contracts/h4-session.md) 建立。從 repo 根目錄使用 Python 3.12 與既有 venv。新環境先執行 `.venv/bin/python -m pip install -r backend/api/requirements.txt pytest httpx`。

```sh
.venv/bin/python -m pytest -v experiments/h4_mock
.venv/bin/python -m uvicorn experiments.h4_mock.service:app --host 127.0.0.1 --port 18084 --workers 1
```

測試自行建立 TestClient，無需先啟動服務。手動操作時可在另一個終端機執行下列指令。全新程序從未綁定、版本 0 開始。預期 U1 接手後版本為 1，重送相同請求仍為 1。按 Ctrl+C 停止，所有資料隨程序清除。

```sh
station=http://127.0.0.1:18084/app/api/stations/00000000-0000-0000-0000-000000000001
curl -sS -H 'X-Mock-User: U1' "$station/binding"
curl -sS -H 'X-Mock-User: U1' -H 'Origin: http://127.0.0.1:18084' -H 'X-CSRF-Token: mock-U1' -H 'Content-Type: application/json' -d '{"request_id":"00000000-0000-4000-8000-000000000010","expected_version":0}' "$station/switch"
curl -sS -H 'X-Mock-User: U2' "$station/binding"
```

可在 http://127.0.0.1:18084/docs 查看模型。模擬身分可自行指定，只限本機。使用 U1、U2、U3，寫入時 Origin 須如上、CSRF 值為 mock- 加上使用者名稱。裝置請求用 X-Mock-Device 指定與場域 UUID 同格式、末位為 3（水）或 4（食物）的 UUID。事件類型分別為 drink_candidate、food_weight。start 需使用裝置剛查得的 session 與版本，重送保留原 ID 與時間。

Mock 暫用 measurement.net_g 表示水秤減重（10–500 g）或食物淨重（大於 0 至 10000 g）。僅模擬歸屬，不換算營養。場域下另有 GET /records 及 POST /records/{record_id}，只允許原主人查看與提交 confirm 或 reject。可參照 test_service.py 的 Lab 重現完整請求。

## 2026-12-15 本機結果

18 個 pytest 案例通過。案例與草案為多對多對應。以 Barrier 啟動併發，注入時鐘驗證 120／300 秒期限，用提交前注入錯誤驗證整筆回滾。

| 草案項次 | 覆蓋範圍 |
|---|---|
| 01–16 | 合成三人六筆、兩秤同步、版本衝突、忙碌、兩種操作先後、重播、取消及逾時。測到 API 行為，尚無實體 Worker。 |
| 17–18 | 單程序鎖與記憶體副本提交失敗、回應遺失重試。未驗 DB 多程序、重啟持久性與通知。 |
| 19–20 | 模擬身分、拒絕額外欄位、缺少 CSRF、本人紀錄隔離。尚未串接 OAuth、Discord 簽章、Agent。 |
| 21–22 | 舊版本與過期事件被拒。按鈕期限、UI 回應順序、實體重新去皮仍待整合。 |

服務不讀 secrets、不呼叫外部 API。不可多 worker 執行。未實作正式授權、持久儲存或裝置實體基準檢查。隔離樣本只存在記憶體。

## H4 本機展示分支

在專案根目錄執行以下指令，開啟 http://127.0.0.1:18085/ 。展示服務固定驗證此 Origin，與原本 18084 的純 API 程序各自獨立。

```sh
.venv/bin/python -m uvicorn experiments.h4_mock.demo:app --host 127.0.0.1 --port 18085 --workers 1
```

1. U1 按「切換為我」並確認，開始水秤與食物秤量測。
2. 改選 U2 並嘗試接手，應看到忙碌提示。回 U1 完成兩筆，保留待確認。
3. U2 再次接手，兩台秤都應顯示 U2，個人紀錄不含 U1 的兩筆。
4. 切回操作身分 U1，確認自己的紀錄。雙秤仍屬 U2。讓 U3 再接手驗證版本遞增。
5. 多分頁操作時按重新整理取得最新狀態。量測操作保留在發起的分頁，逾時後重新整理。重啟程序可清空所有模擬狀態。

本分支重跑 pytest 共 22 項通過，包含新增的同秤互斥、Origin 與 CSRF、查詢遺失的開始回應、同 ID 並發重送。這個數量與草案的 22 個驗收情境沒有一對一關係。Chrome 已驗證水秤忙碌、切換、紀錄隔離、原主人確認與 375px 寬度。

### PostgreSQL 提案

僅在全新拋棄式資料庫依序執行 draft.sql、check.sql。前者建立獨立 h4_demo schema，後者測試完回滾合成資料。重建時使用新的空資料庫。這兩份 SQL 不由展示程式載入。

以 PGlite 驗證首次綁定、過期版本、忙碌、事件逾時、換人後重送、歷史歸屬及釋放。用唯一的未結束 session 推導目前使用者，切換函式先鎖 station。函式回傳精簡結果，後續需由 API 對應 HTTP 狀態。尚未包含事件寫入 RPC、正式身分與權限、紀錄表整合、跨連線鎖驗證或正式 migration。不可直接套用至正式 Supabase。

## E3 三人雙秤隨機實驗

從 repo 根目錄執行。沿用前述 API 與測試依賴，另需 matplotlib（本次 3.11.2，圖表使用 macOS PingFang）。

```sh
.venv/bin/python -m experiments.h4_mock.e3 --seed 20261215 --out /private/tmp/h4-e3-repeat
```

預設寫入 e3_results，同目錄重跑會覆寫。固定種子可復現操作序列，服務生成的 UUID 與實測耗時會變動。每輪重新建立 TestClient 及記憶體服務，從未綁定開始，20 輪各 50 次。選擇不同於目前綁定的使用者嘗試切換，已綁定時每步約 30% 選切換，其餘隨機選秤依狀態開始或結束，遺失回應的下一步優先重送。輪末仍在量測的事件不計入已完成紀錄。

- operations.csv 每列一個寫入請求。actor 是切換申請者或量測起始人，expected_owner / actual_owner 是操作後場域綁定。雙秤查詢及輪末查帳不計次。dual_busy 是該步後兩秤皆在量測，請求依序執行。
- records.csv 從三人各自的讀取結果核對事件起始人、裝置、版本、session、淨重與唯一性。錯歸及重複率以實際紀錄數為分母，遺漏另計。只檢查成功完成後的 pending 紀錄，未模擬真人確認。
- summary.csv 的 switch_pct 為實際換人次數除以全部切換請求，含預期被拒的請求。unexpected 涵蓋回應或綁定不符，紀錄異常另列。e3.png 呈現操作、切換、紀錄與耗時。
- 斷線與延遲以推進虛擬時鐘模擬。遺失回應由測試端保留原回應作核對，再以同一事件與內容重送。latency_ms 用單調時鐘量測每次 TestClient 呼叫，包含框架開銷，不含虛擬時間及核對。P50、P95 採最近秩。結果無法推論實體秤、網路或 Supabase 的效能。

## Discord 離線切換與 PostgreSQL 多連線實驗

在專案根目錄執行。沿用上面的 Python 3.12、FastAPI、httpx、pytest 環境。另安裝以下依賴，無須 Docker 或 sudo。

```sh
.venv/bin/python -m pip install -r integrations/discord/receiver/requirements.txt --only-binary=:all: pgserver==0.1.4 'psycopg[binary]==3.3.10'
.venv/bin/python -m experiments.h4_mock.discord_sim
```

以終端機模擬 Discord 的發話者和按鈕。依序逐行輸入以下操作。

```text
U1 /scale-status
U1 /switch-user
U1 confirm
U2 /switch-user
U3 /switch-user
U3 confirm
U2 confirm
U1 /scale-status
exit
```

U1 先取得 v1。U2 和 U3 都看到 v1，U3 先確認後成為 v2 的使用者。U2 的舊按鈕應回 VERSION_CONFLICT，最後 U1 查到雙秤共用 U3。confirm 預設使用該人最新按鈕，也能在後面貼上特定按鈕 ID。按鈕有效期 60 秒，跨身分拒絕，重送已處理的按鈕會顯示原結果及目前狀態。量測中被拒後需重新發起操作。

每次開啟會產生臨時 Ed25519 金鑰，在記憶體驗證合成 interaction 的時間戳和原始內容。U1 至 U3 是合成身分，程式不使用 Discord Token，不註冊正式指令。CLI 使用獨立的記憶體服務，與瀏覽器展示、下列 PostgreSQL 實驗各自隔離。忙碌測試透過同一 TestClient 模擬水秤。

### 重跑測試

```sh
.venv/bin/python -m pytest -q experiments/h4_mock/test_service.py experiments/h4_mock/test_discord_sim.py
.venv/bin/python -m pytest -sv experiments/h4_mock/test_postgres.py
```

PostgreSQL 測試使用 pgserver 內附的原生執行檔，以一般帳號在 /tmp 新建臨時叢集，僅啟用私有 Unix socket。載入 draft.sql 與 check.sql，完成後停止程序並移除暫存目錄。需要允許本機共享記憶體。未安裝 pgserver 或 psycopg 時資料庫測試會跳過，請確認輸出為 7 passed。

每個案例由連線 A 持有場域列鎖，連線 B 發出競爭請求，連線 C 透過 pg_blocking_pids 驗證 B 被 A 阻擋，再讓 A 提交或回滾。若未看到阻擋，測試失敗。水秤與食物秤的 start 使用測試專用交易，尚未實作正式 start RPC。

| 2026-12-15 本機結果 | 通過 | 主要觀察 |
|---|---:|---|
| 既有 H4 Mock | 22 | 原有測試維持通過 |
| Discord 合成互動 | 4 | 三人切換、身分與簽章、過期和重送、量測忙碌與紀錄隔離 |
| PostgreSQL 16.2 切換競爭 | 3 | 不同人同版本僅一人成功、同請求只切一次、前一交易回滾後下一人成功 |
| PostgreSQL 開始量測與切換 | 4 | 兩種秤各測兩種順序。先量測則拒絕切換，先切換則拒絕舊版本量測 |

本次 PostgreSQL 後端 PID 分別為 96073、96074、96075，重跑會不同。以上只驗證本機資料庫鎖定與離線互動，尚未進行正式 Discord 到資料庫的端到端驗證。
