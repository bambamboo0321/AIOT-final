# SmartIntake — Web App 規劃

> 建立：2026-12-14｜負責：`pi`（與 Claude 共同撰寫）
> 狀態：架構與範圍已確認；**尚未撰寫程式**。
> 本文件是 Web App 規劃的正本。修改前先 `git pull --rebase`。

## 1. 已確認決策（2026-12-14）

| ID | 決策 |
|---|---|
| W1 | **後端**：Web App 不以 n8n 當後端。瀏覽器 → Cloudflare Tunnel → Nginx（新增 `/app` 路由）→ FastAPI（新增 `/app/*`，需登入）→ Supabase。 |
| W2 | **n8n 角色**：保留 AI Agent、主動提醒／排程、Discord 互動流程。Web 版 AI 問答由 FastAPI 在伺服器端轉呼叫 P1-6 Agent，瀏覽器不接觸 n8n 與 Agent Key。既有 n8n Workflow 不遷移、不重寫（P1-7 Baseline 建立在 P1-6 上）。 |
| W3 | **協作**：程式碼在 `feat/web-app` branch，透過 PR 合併；`pi` 在 VS Code pull 後測試。 |
| W4 | **登入**：Discord OAuth，身分直接對應 `discord_user_id`，與 H4 使用者綁定共用。 |
| W5 | **前端**：Vite + React，視覺沿用 canvas 版設計稿。 |
| W6 | **即時重量**：所有已登入的使用者都能看到兩台秤的即時重量。 |
| W7 | **資料庫**：`pi-an` 直接取得 Supabase 存取權（以 Dashboard 邀請成員的方式；Key 只放在本人的 `.env`）。 |
| W8 | **定位**：Web App 是主要介面；Discord 保留為輔助（傳送資料、確認、通知）。 |
| W9 | **網址（12-15）**：新子網域 `smartintake.bambamboo.xyz`（Cloudflare Public Hostname → Nginx），與 Webhook 網域分開。 |
| W10 | **開發方式（12-15）**：Mac 本機同時跑 FastAPI（`./dev.sh`）與 Vite，連同一個 Supabase；正式環境不受影響。 |
| W12 | **未來功能顯示（12-15）**：拍照估算、InBody 保留在畫面上，灰階並標「未來功能」；H3 相關區塊標「開發中」。 |
| W13 | **飲水目標（12-15）**：依體重建議 30～35 ml/kg（一般估算），使用者可修改並儲存；目標從設定日起沿用。身高、體重存 `app_users` 既有欄位。 |
| W11 | **Session（12-15）**：HMAC 簽章的 HttpOnly Cookie（SameSite=Lax、7 天），內含 app_user id 與 discord_user_id；Web App 路由只在 WEBAPP_* 變數齊全時掛載。 |

## 2. 職責分工：n8n vs FastAPI

| 交給 n8n | 交給 FastAPI |
|---|---|
| LLM Agent、工具選擇 | 所有資料讀寫、授權、統計、營養計算 |
| 定時提醒、主動推送到 Discord | Web App API、即時重量串流 |
| 跨平台通知（Discord，未來 LINE） | 輸入驗證、飲水事件確認規則 |

## 3. 即時重量顯示（W6）草案

```
Sensor Worker（host，systemd）
  → 非阻塞 POST 最新濾波值（約 2 Hz）到 FastAPI internal endpoint（Internal Key）
    → FastAPI 記憶體保存每台秤最新值
      → SSE /app/scales/live（兩台秤，所有登入者）→ 瀏覽器（備援：1 秒 polling）
```

- 只是顯示，**不產生任何紀錄**；重量下降不等於喝水。
- 推送失敗不得影響 `hx711_auto.py` 的讀值與事件偵測；只做增量修改。
- 只送濾波後數值＋stable 旗標；被過濾的異常樣本不顯示為讀值。
- Nginx 的 SSE 路由需關閉 buffering；Cloudflare Tunnel 相容性需實測。
- 待確認：host 上的 worker 如何連到 api 容器。
- 硬體 B 目前沒有常駐程式；食物秤串流需配合 H3（`pi-an`）。

## 4. 開發順序

1. 把 Pi 上現行的 FastAPI（`api`）程式同步進 repo（`backend/`），不改行為。
2. 開 `feat/web-app`：Discord OAuth 登入、Session。
3. `/app/*` 查詢 API：今日飲水、趨勢、飲食紀錄（食物欄位與 H3 在 `contracts/` 對齊）。
4. 前端頁面（依 canvas 設計稿）。
5. 即時重量（水秤先做，食物秤待 H3）。
6. Web 版 AI 問答（FastAPI → P1-6）。
7. Nginx `/app` 路由上線。

## 5. 進度

| 步驟 | 狀態 |
|---|---|
| 1. 同步 Pi 程式 | ✅ PR #3（2026-12-15） |
| 2. Discord OAuth 登入 | ✅ Mac 本機實測登入成功（2026-12-15 10:42，`feat/web-app`） |
| 5. 部署到 Pi | ✅ 2026-12-16 上線：https://smartintake.bambamboo.xyz（api 重建、Nginx 8080、Cloudflare hostname、Discord Redirect；Discord 回歸通過）。回滾 TS=`20261215_173251`，步驟見 `deploy/web-app/README.md` |
| 9. 飲食頁（吃前／吃後／標記／AI 估算／補記／刪除；今日卡片共用 totals） | 🟡 2026-12-16 程式完成（mock 全流程通過），待部署前端後以真實食物秤實測 |
| 8. H4「換成我」 | ✅ 2026-12-16 21:24 上線（PR #16）：秤的使用者卡片、換成我；`H4_ENABLED=true`；即時重量使用者改由 H4 綁定決定 |
| 6. 即時重量（顯示用） | ✅ 2026-12-16 14:23 部署（API＋SSE＋卡片）；等 Worker 送資料（`contracts/scale-live.md`） |
| 4. 問 AI（FastAPI → P1-6） | ✅ Mac 連 Pi n8n 實測回答正確（2026-12-15 17:02）。已知：Agent 不知道個人目標（statistics 未回傳），部署時一併修正 |
| 3. 三分頁介面＋今日飲水＋杯墊確認＋個人資料／飲水目標 | ✅ Mac 本機以真實資料實測通過（2026-12-15 11:54；模擬杯墊事件、目標儲存；service_role 權限見 `database/migrations/20261215_webapp_profile_grants.sql`） |

### 部署時一併處理

- `statistics` 回傳 `water_goal_ml` 與目標來源，讓 Agent 依個人目標回答；部署後重跑 P1-7 相關題目（A02 等）確認沒有退步。
- `/internal/discord/water/today` 的目標規則（最近一次設定）隨新版 api 生效。

## 6. 待確認

- ~~Pi 上 `api` 容器的對外 Port~~ → `127.0.0.1:18081`，host 上的 Sensor Worker 可直接呼叫。
- `food_records` 欄位（H3）與使用者綁定／Session（H4）的 Contract。
