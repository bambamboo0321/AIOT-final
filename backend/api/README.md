# SmartIntake API（`smartintake-api`）

> 來源：Raspberry Pi `~/smartintake/api`，2026-12-14 同步。
> 已確認磁碟上的程式與執行中的容器內容一致（`diff -rq`）。這次只搬進 repo，**沒有修改任何行為**。

## 部署（Pi 現況）

| 項目 | 值 |
|---|---|
| 容器 | `smartintake-api`（compose service `smartintake-api`） |
| Port | `127.0.0.1:18081 → 8000`（只綁本機；Docker 網路 `smartintake-hook-net` 內為 `smartintake-api:8000`） |
| 啟動 | `uvicorn app:app --host 0.0.0.0 --port 8000` |
| 安全設定 | `read_only`、`no-new-privileges`、`tmpfs /tmp`、非 root（uid 10001） |
| Secrets | `env_file`：`secrets/supabase.env`、`api.env`、`sensor.env`（Pi 上，不進 repo） |

`compose.yaml` 中的 `/home/pi/smartintake/secrets/*.env` 是 Pi 上的實際路徑。repo 中的 `compose.yaml` 是部署紀錄；**不要從 repo 直接部署到 Pi 而覆蓋現行容器**，先備份再變更。

## 環境變數（名稱見 `.env.example`）

| 變數 | 用途 |
|---|---|
| `SUPABASE_URL` | Supabase 專案 URL |
| `SUPABASE_SECRET_KEY` | Supabase 伺服器端金鑰（只存在 Pi secrets） |
| `SMARTINTAKE_API_KEY` | 內部 API 驗證（`verify_internal_key`），Discord Receiver 與 n8n 使用 |
| `SMARTINTAKE_SENSOR_KEY` | Sensor Worker 上傳事件驗證（`verify_sensor_key`） |

## Endpoints（依 `app.py`）

| Method | Path | 驗證 | 說明 |
|---|---|---|---|
| GET | `/health` | 無 | 健康檢查 |
| GET | `/internal/db-check` | Internal Key | 資料庫連線檢查 |
| POST | `/internal/test-user/setup` | Internal Key | 建立測試使用者（`TEST_DISCORD_ID`，早期 N4） |
| POST | `/internal/water-records` | Internal Key | 建立飲水紀錄（早期 N4，使用測試使用者） |
| PATCH | `/internal/water-records/{id}/confirm` | Internal Key | 確認飲水紀錄（早期 N4） |
| GET | `/internal/water/today` | Internal Key | 今日飲水（早期 N4，使用測試使用者） |
| POST | `/internal/discord/water/add` | Internal Key | Discord 手動新增飲水（會自動建立使用者） |
| POST | `/internal/discord/water/today` | Internal Key | Discord 查詢今日飲水（會自動建立使用者） |
| POST | `/internal/sensor/water-event` | Sensor Key | Sensor Worker 上傳飲水事件 |
| POST | `/internal/discord/water/pending` | Internal Key | 待確認的飲水事件 |
| POST | `/internal/discord/water/resolve` | Internal Key | 確認／拒絕飲水事件 |
| POST | `/internal/scales/live` | Sensor Key | Worker 推送即時讀值（只存記憶體，不寫資料庫） |
| POST | `/internal/sensor/water-event-for-discord` | Sensor Key | 感測事件進入 Discord 確認流程 |
| POST | `/internal/discord/water/statistics` | Internal Key | 30 天內 confirmed 紀錄統計（P1-6 Agent Tool） |


## Web App 路由（`webapp.py`，`feat/web-app`）

只有 `DISCORD_CLIENT_ID`、`DISCORD_CLIENT_SECRET`、`WEBAPP_SESSION_SECRET`、`WEBAPP_BASE_URL` 都有值時才會掛載；Pi 上沒設定這些變數時，現行服務完全不受影響。

| Method | Path | 說明 |
|---|---|---|
| GET | `/app/api/auth/login` | 導向 Discord 授權（scope `identify`，附 state Cookie） |
| GET | `/app/api/auth/callback` | 驗證 state → 交換 token → 取得 Discord 使用者 → `get_or_create_discord_user` → 發 Session Cookie |
| POST | `/app/api/auth/logout` | 清除 Session |
| GET | `/app/api/me` | 目前登入者；未登入回 401 |
| GET | `/app/api/water/today` | 今日 confirmed 飲水合計、目標、最近紀錄 |
| GET | `/app/api/water/pending` | 待確認的杯墊事件（沿用 `discord_water_pending`） |
| POST | `/app/api/water/pending/{id}` | `{"action": "confirm"\|"reject"}`（沿用 `discord_water_resolve`） |
| GET | `/app/api/profile` | 身高、體重、目前飲水目標、依體重的建議範圍 |
| POST | `/app/api/ai/ask` | `{"question"}` → 轉呼叫 n8n P1-6 Agent（`discord_user_id` 取自 Session）；每人 5 秒 1 次、10 分鐘 20 次；未設定 `N8N_AGENT_WEBHOOK_URL` 時回 503 |
| GET | `/app/api/scales`、`/app/api/scales/live`（SSE） | 秤的即時讀值，只顯示（`live.py`，[`contracts/scale-live.md`](../../contracts/scale-live.md)） |
| PUT | `/app/api/profile` | 更新身高／體重（`app_users`），飲水目標寫入今天的 `daily_goals`（upsert） |

**飲水目標規則（2026-12-15）**：取 `goal_date <= 今天` 最近的一筆（設定後一直沿用到下次修改）；沒有設定時為 1500。`/internal/discord/water/today` 也改用同一規則（`get_current_water_goal`），部署後 Discord 與 Web App 顯示一致。

身分規則：`/app/api/*` 一律從簽章 Session Cookie（HttpOnly、SameSite=Lax、7 天）取得使用者，不接受前端傳入的 ID。

本機開發：`cp .env.example .env` 填值後執行 `./dev.sh`。

## H4 換人路由（`h4_http.py`、`h4_rpc.py`，pi-57）

`H4_ENABLED=true` 且設定 `WEBAPP_ORIGIN` 時掛載（必須先套用 `database/migrations/20261216_h4_sessions.sql`）：`GET /app/api/scales/status`、`POST /app/api/scales/switch`（需 Origin）、`/internal/discord/h4/scales/*`（Internal Key）、五個 `/internal/sensor/*`（Sensor Key）。規格見 `contracts/h4-scales.md`。啟用後 `live.py` 的秤使用者改由 `h4_status` 決定。直接整合進 `app.py`，不使用 `Dockerfile.h4`／`h4_entry.py`。

## 飲食紀錄路由（`food.py`，pi-an）

`H4_ENABLED=true` 且 `FOOD_ENABLED=true` 時掛載（必須先套用 `database/migrations/20261217_food_records.sql`、`20261217_food_rpc.sql`、`20261218_food_tagging.sql`）：`POST /app/api/food/records`（吃前）、`POST /app/api/food/records/{id}/after`（吃後）、`DELETE /app/api/food/records/{id}`（取消），三個寫入都需要 Origin；`GET /app/api/food/records/{id}`、`GET /app/api/food/today`。第二階段：`GET /search`、`GET /container-types`、`PUT`／`DELETE /records/{id}/food`（標記）、`POST /ai-estimate`（需要 `GROQ_API_KEY`，由 pi 放在 Pi 的 secrets）、`POST /records/{id}/complete-manually`（補記）。重量取自 `live.py` 記憶體中 `food_scale_01` 的最新讀值，綁定者由 `h4_status` 決定，前端只送 `request_id`。規格見 `contracts/food.md`。可調參數：`FOOD_READING_MAX_AGE_S`（2）、`FOOD_EMPTY_G`（5）、`FOOD_AFTER_DEADLINE_LOCAL`（04:00）、`FOOD_PENDING_DAYS`（7）、`FOOD_MAX_EATEN_G`（5000）。測試：`.venv/bin/python -m pytest -v backend/api/tests/test_food_api.py`（臨時 PostgreSQL，不連正式庫）。

## 已知事項

- 早期 N4 路由使用寫死的 `TEST_DISCORD_ID`，Agent 沒有呼叫。
- Web App 的 `/app/*` 路由將在 `feat/web-app` 新增，見 `docs/plans/web-app.md`。
