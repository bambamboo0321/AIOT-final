# H4 水秤 Worker（已上線，2026-12-17）

依 `contracts/h4-session.md` v0.2 與 `pi` 的 H4 決議，把水秤從「放回時才送、API 以接收當下的使用者決定歸屬」改成「拿起時就登記、歸屬在拿起當下固定」。

**狀態（2026-12-17 22:15）**：**B6 已切換，新流程上線**。Pi 上 `8f6efaa`；`smartintake-water-worker.service` enabled／active；舊 `smartintake-hx711.service` stopped／disabled（保留供回滾）。驗收：啟動 `dm=True live=True`、binding 11、放杯 baseline 604.3 g、喝水 604.3 → 534.3 g → pending 70 ml → Discord 私訊 → 確認後 Web App 今日飲水 70 ml ✅；第二口 pending 16.49 ml（Worker 送正數；Web App 卡片顯示「−16 ml」是前端顯示問題，交 Web App 對話）。未測：換人＋恢復（12/20 與 E3 一起）、10 分鐘提醒。

> **接手的對話先讀「B6 接手指南」一節**（本檔最後）。上線計畫以 main 的 `deploy/h4/README.md` 第 2 節為準；決議以 main 的 `docs/team/h4-decisions.md` 為準。

## 檔案

| 檔案 | 內容 |
|---|---|
| `fsm.py` | 純邏輯狀態機：吃穩定重量與綁定版本號，輸出要送給 API 的動作 |
| `client.py` | 五個 `/internal/sensor` 端點；5xx／429／斷線 → `Unavailable`（稍後重送），4xx → `ApiError`（不再重送） |
| `outbox.py` | 磁碟上的先進先出佇列（目錄 700、檔案 600）：依序送，遇到斷線就停，確保 `complete` 不會比 `start` 先到；被拒的移到 `dead/` 保留分析；重開機後繼續 |
| `discord_dm.py` | 確認私訊（按鈕 `si:confirm:{record_id}`／`si:reject:{record_id}`，沿用現行 Receiver）；同一 `record_id` 只送一次（重開機後也記得） |
| `runner.py` | 主迴圈：每 5 秒查綁定、每 10 秒重送；`--check`（唯讀：查綁定＋送一筆即時重量，不建立紀錄）、`--replay 檔案`、`--reader water_worker.pi_reader:read` |
| `pi_reader.py` | 接 Pi 現行 `hx711_auto.read_stable_weight(handle)`（不重寫讀值）：照舊程式開 GPIO（SCK 輸出、DT 輸入），每個讀值視窗都照舊寫 `log_window`＋`SummaryLogger`（狀態欄為 FSM 狀態），被濾掉／不穩定回 None 不送出；結束時釋放 GPIO |
| `live.py` | 即時重量 `POST /internal/scales/live`（`contracts/scale-live.md` §4）：值或狀態變了、或每 0.5 秒送一次，timeout 0.8 秒，失敗就丟 |
| `deploy/smartintake-water-worker.service` | systemd unit：照抄舊服務（User=pi、`/usr/bin/python3`、WorkingDirectory=scripts、校正檔 ExecStartPre、SIGINT 停止、UMask 077），加 `Conflicts=smartintake-hx711.service`、兩個 EnvironmentFile（`sensor.env`、`discord.env`） |
| `fake_server.py` | 測試用的記憶體伺服器 |
| `tests/test_fsm.py`、`test_runtime.py`、`test_live.py`、`test_pi_reader.py` | 單元測試（不需安裝套件、不碰 GPIO） |
| `tests/lab_check.py` | 端對端：對 pi-57 的實驗 API（需 psycopg、fastapi、httpx、PostgreSQL） |

## 資料流程

1. 穩定讀值 → `WaterFSM` → 動作（baseline／start／return）。
2. 動作轉成 API 請求放進 `data/api/pending/`，立刻嘗試送出。
3. `complete` 回 `pending`、或 `baseline` 回 `resumed` → 確認私訊放進 `data/discord/pending/`，送給 API 回傳的 `recipient_discord_id`。
4. `start` 被拒（`UNBOUND`／`VERSION_CONFLICT`／`NO_BASELINE`）→ 這次拿起隔離；之後的 `complete` 也會被拒，兩筆都留在 `dead/`。
5. 換人通知、10 分鐘「還在用嗎」提醒：伺服器排入通知佇列，由 Discord Receiver 端發送（決定 d；PR #18），**不在 Worker**。
6. 提醒按「取消這次」→ 事件 `cancelled`。放回時 `complete` 回 409 `EVENT_CONFLICT`：不建紀錄、移到 `dead/`、佇列繼續。伺服器在 `start` 時已清空基準，所以 Worker 回到 `NEED_BASELINE`，下一次穩定放杯送新基準，之後的喝水照常記錄（`return` 被拒、或 `start` 回 `NO_BASELINE` 時同樣處理）。

## 端對端情境（lab_check.py，8/8 通過）

| 情境 | 結果 |
|---|---|
| 正常喝水 450 → 300 g | T1 一筆 150 ml pending，一則私訊 |
| T1 拿起中 T2 換人、T2 放 620 g、T1 換回、拿走 T2 杯、放回 300 g | 暫停 → 恢復：T1 150 ml；T2 的杯子不算喝水 |
| API 中斷時拿起、放回 | 兩筆排隊；恢復後依序送出，建立 130 ml |
| 排隊中 Worker 重開 | 新程序送出舊佇列，建立紀錄 |
| 離線時拿起，送達前有人換人 | start 回 `VERSION_CONFLICT`、complete 被拒，不建立紀錄、不送私訊 |
| 400 → 390.001 g（9.999 g） | 不建紀錄；再降到 380.001 g → 10 ml |
| 未綁定 | 不送任何請求 |
| 拿起中按提醒的「取消這次」、放回 | 不建紀錄、outbox 不卡；重新取得基準後下一口 100 ml 正常記錄 |

## 測試

```bash
# 單元測試（任何電腦，不需安裝套件）
cd hardware && python3 -m unittest discover -s water_worker/tests -t . -v

# 端對端（在 pi-57 的 H4 分支 checkout 根目錄；依 experiments/h4_v2/README.md 安裝套件）
PYTHONPATH=<本 repo>/hardware python3 -m pytest -q <本 repo>/hardware/water_worker/tests/lab_check.py
```

## 狀態

| 狀態 | 意義 | 離開條件 |
|---|---|---|
| `NO_OWNER` | 場域未綁定，不記錄 | 綁定 → `NEED_BASELINE` |
| `NEED_BASELINE` | 等新主人的第一個穩定放杯 | 連續 3 次 > 80 g → 送 `baseline` → `CUP_PRESENT` |
| `IGNORE_NEXT_LIFT` | 換人時秤上是前一個人的杯子 | 連續 2 次 < 20 g（拿走舊杯，不算喝水）→ `NEED_BASELINE` |
| `CUP_PRESENT` | 杯子在秤上，持續更新拿起前重量 | 連續 2 次 < 20 g → 送 `start` → `LIFTED` |
| `LIFTED` | 已拿起，事件已登記、歸屬已固定 | 連續 3 次 > 80 g → 送 `return` → `CUP_PRESENT` |

- 版本號改變（有人換人）：`CUP_PRESENT` → `IGNORE_NEXT_LIFT`；`LIFTED` 或其他 → `NEED_BASELINE`。原本的事件由伺服器暫停，Worker 不再送它的任何讀值。
- `start` 被拒（未綁定、版本衝突、沒有基準）→ 這次拿起隔離，放回時不送 `return`。
- 門檻沿用現行 `hx711_auto.py`：放上 80 g、拿起 20 g、放上連續 3 次、拿起連續 2 次。

## 對伺服器的假設（需與 pi-57 的 API 對齊）

- `baseline`：新主人的起點；若該主人有暫停中的事件，以此重量完成它。
- `start`：固定 owner、session 版本、拿起前重量；以 `event_id` 冪等。
- `return`：事件仍在收集中才計算；已暫停則忽略此讀值。
- 原始差值 ≥ 10 g 才建立紀錄、不設上限，與 pi-57 的 H4 v0.2 API（`feat/h4-water-resume` `7a85e0a`）一致。

## 換人後認回自己的杯子（2026-12-17，PR 待審）

決定：「換成我」維持一個按鈕（`docs/team/h4-decisions.md`「換人按鈕維持一個」）。Worker 補強：

- 記住每位使用者最後的杯子基準（`owner_id → baseline_g`）：只在 Worker 記憶體與本機檔案 `data/water-worker/cup-baselines.json`（600），**不送 API**。放杯取得基準、喝完放回、原地補水時更新；狀態改變時才寫檔（避免頻繁寫 SD 卡）。
- 換人（版本改變）時秤上有杯子、而且新主人有記住的基準 → 進 `CHECK_OWN_CUP`：連續 3 次穩定讀值與新主人的基準相差 **≤ 2 g** → 視為他沒動過的杯子，直接送 baseline、回到 `CUP_PRESENT`，**第一口照常記錄**。
- 其他情況照原規則：杯子在秤上就忽略第一次拿起（`IGNORE_NEXT_LIFT`）；穩定前就被拿走也一樣不算喝水。
- **需要 API 在 binding 回傳 `owner_id`**。目前正式 API 只回 `state、session_id、session_version`，所以部署後在 API 補上之前，行為與現在完全相同（測試 `test_api_without_owner_id_keeps_original_rule`）。

測試：`tests/test_own_cup.py`（A 的杯子沒動、B 只用食物秤、A 換回後喝水記給 A；B 拿走 A 的杯子放自己的杯子；A 換回杯重差 > 2 g；剛好 2 g；穩定前被拿走；記憶寫本機 600、重開後載入、不送 API；API 沒有 owner_id 時維持原規則）。

## B6 接手指南（切換到新流程）

### 目前在 Pi 上的狀態（2026-12-16 21:03 確認）

| 項目 | 狀態 |
|---|---|
| 程式 | `~/smartintake/hardware/water_worker`（= `254b3e5`） |
| unit | `/etc/systemd/system/smartintake-water-worker.service`，**disabled、inactive**（已 daemon-reload） |
| 舊流程 | `smartintake-hx711.service` active；`smartintake-outbox-retry.timer` 照舊；舊 outbox `hardware/data/sensor-outbox` 0 筆 |
| 設定 | API `http://127.0.0.1:18081`、`water_scale_01`、`SMARTINTAKE_SENSOR_KEY`（`secrets/sensor.env`）、`DISCORD_BOT_TOKEN`（`secrets/discord.env`）、outbox `hardware/data/water-worker`（700／600） |
| `--check` | `{"binding_error": "404 Not Found"}`（B4 前正常） |

**注意**：Pi 沒有 GitHub 權限（私人 repo）。更新程式要從 pi 的 Mac 傳：
`cd /tmp/food-eval && git fetch -q origin feat/h4-water-worker && git archive FETCH_HEAD hardware/water_worker | ssh pi@100.78.16.24 'rm -rf /tmp/ww-src && mkdir -p /tmp/ww-src && tar -x -C /tmp/ww-src'`，再在 Pi 上覆蓋（先備份舊資料夾）。不要在 Pi 上輸入 GitHub 帳密或 token。

### 前提

`deploy/h4/README.md` B1–B5 完成（由 Web App／部署對話負責），也就是正式 api 有五個 `/internal/sensor/*` 端點。

### 步驟（每一步請 pi 貼回結果確認後才進下一步）

0. 演練（唯讀）：`( set -a; . ~/smartintake/secrets/sensor.env; set +a; cd ~/smartintake/hardware && python3 -m water_worker.runner --check )` → 應回 `binding`（unbound 或 active）與 `live_sent: true`。**不要用 `--replay` 對正式 api**：會建立真的飲水紀錄。
1. 確認沒人正在拿杯子、Discord 沒有待確認的舊事件。
2. `sudo systemctl stop smartintake-hx711.service && sudo systemctl disable smartintake-hx711.service`（新舊不可同時寫入；unit 另有 `Conflicts=` 保護）。retry timer 可留著：舊 outbox 為 0 筆。
3. Web App「換成我」或 Discord `/switch-user`。
4. `sudo systemctl start smartintake-water-worker.service`；`journalctl -u smartintake-water-worker -f` 應看到 `start device=water_scale_01 … dm=True live=True`、`binding <版本>`、放杯後 `baseline`。Web App 即時重量卡片應出現。
5. 測試：正常喝水 → Discord 私訊 → 確認 → Web App 今日飲水增加；換人 → 暫停 → 換回 → 放回 → 恢復計算並收到私訊。
6. 穩定後才 `sudo systemctl enable smartintake-water-worker.service`。舊 `/internal/sensor/water-event-for-discord` 保留，停用時間由 pi 決定（見 h4-decisions 停用條件）。

### 回滾

`sudo systemctl stop smartintake-water-worker.service` → `sudo systemctl enable --now smartintake-hx711.service`。新 outbox（`hardware/data/water-worker`）與 H4 資料表保留供對帳，不刪除。

### 已知限制（切換時要知道）

- 換人通知、10 分鐘提醒按鈕、`h4_tick` 排程：PR #18 已合併（12-16），由 app 對話部署；部署前被換下的人收不到通知、跨日暫停事件不會自動標「未完成」。
- 換人後新使用者沿用秤上同一個杯子時，第一口不會自動記錄（設計如此），需 `/water add` 補記。

## 待做

- B6 切換（上節）。
- Pi 上的程式需更新到含「取消後重新取得基準」的版本（見上方從 Mac 傳送的指令）。
