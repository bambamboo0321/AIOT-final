> 歷史 v0.1 模擬。量測中禁止切換及 120 秒作廢已失效，勿用於新版驗收。參見 [新版規格](../../contracts/h4-session.md)。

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
