# H4 v0.2 水秤 API 本機驗證

2026-12-16。依 [契約](https://github.com/bambamboo0321/AIOT-final/blob/f377e928c730456eb4bff05c488df0437dc330a8/contracts/h4-session.md) 及 [實機 E3 計畫](https://github.com/bambamboo0321/AIOT-final/blob/f377e928c730456eb4bff05c488df0437dc330a8/experiments/E3-field.md)。測試建立自己專用的原生 PostgreSQL，使用私有 Unix socket，完成後關閉並清除。不讀正式 secrets。schema.sql 只用於空白暫存庫，固定一個場域、八組合成身分與測試 Discord ID。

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

## H4 v0.2 互動展示

在 repo 根目錄執行 `.venv/bin/python -m experiments.h4_v2.demo`，開啟
[本機展示頁](http://127.0.0.1:18087/)。Ctrl+C 結束時清除該次暫存庫。
這是單人操作的展示頁，兩個測試身分和 Worker 都用公開的合成憑證，僅限本機。
請使用單一分頁。重新開始會清空這次展示的事件與通知。

依序按藍色按鈕。T1 從 450 g 拿起，T2 換成自己，放上 620 g。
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

**尚待對齊**　FakeServer 將差值四捨五入到小數兩位後檢查 10 g 下限，未設上限。H4 使用原始差值及 10–500 mL 閉區間。這 12 個情境未涵蓋上限與近門檻的小數差異。
