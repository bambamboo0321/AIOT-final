# H4 v0.2 水秤 API 本機驗證

2026-12-16。依 [契約](../../contracts/h4-session.md) 及 [實機 E3 計畫](../E3-field.md)。測試建立自己專用的原生 PostgreSQL，使用私有 Unix socket，完成後關閉並清除。不讀正式 secrets。schema.sql 只用於空白暫存庫，固定一個場域、八組合成身分與測試 Discord ID。

在 repo 根目錄以 Python 3.12 執行

```sh
.venv/bin/python -m pip install -r backend/api/requirements.txt pytest httpx pgserver==0.1.4 'psycopg[binary]==3.3.10'
.venv/bin/python -m pytest -sv experiments/h4_v2
```

本機 PostgreSQL 16.2，20 項通過，1 項 Starlette／AnyIO 棄用警告。案例涵蓋兩種鎖順序、換人通知佇列、恢復、補水、十分鐘提醒、跨日、確認權限、重送與 H4-26。這是本機 API 測試，未跑實機 E3。舊 experiments/h4_mock、#6 展示及 #8 接入仍採用舊行為，不能直接切換上線。

## 組長對接

- sensor.py 提供契約的五個 /internal/sensor 端點，api.create_app 注入本機連線工廠、合成身分與 Worker 金鑰。測試用 /h4 指令只模擬已驗證的身分。正式 Receiver、身分映射、排程與派送尚待對接。沒有修改現行 water-event-for-discord。
- 本機白名單暫用 water_scale_01。Worker 需每 5 秒讀 binding。切換時若還有杯子，先等舊杯移走；已空秤則等穩定放杯。只送第一個可信穩定值至 baseline。若拿起前還沒有 baseline，API 會回 409 NO_BASELINE。完整範例見 test_water.py 的 test_worker_resume 和 test_h4_26_worker_trace。
- 成功回應與已保存的衝突均使用原操作、ID、相同內容重送。回覆保留原始 recipient_discord_id，Worker 須用 record_id 去重確認私訊。暫停事件由 baseline 唯一恢復，舊 complete 即使延遲也不寫新讀值。換人通知與提醒意圖保存在 outbox，Worker 以 GET event 核對再通知，不可由兩個派送者重複送。提醒以伺服器接受 start 的時間為基準，observed_at 另存供核對。
- 待 pi 確認的測試值為 10–500 mL（含端點）、Asia/Taipei 日界、暫停時亦於滿十分鐘提醒一次。D3 食物端點仍待 pi-an。部署前需驗證正式 device_id、成員對照、RPC 權限、Worker 自動重送、跨日排程及通知送達。
