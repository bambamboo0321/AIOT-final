# pi 狀態

更新：2026-12-16 10:55
任務：P1-7 AI Agent 安全性與資料隔離；Web App（規劃中）；Pi 管理
Branch：`main`（文件）；Web App 將使用 `feat/web-app`

## 完成

- P1-7 Agent 測試：Baseline 81/90 → 修改 prompt v2 後 89/90；他人資料洩漏兩輪皆 0/90。
- prompt v2 已套用到正式 P1-6 Discord AI Agent（套用前已備份），本人帳號 Discord E2E 3/3 通過。
- 團隊協作文件：`docs/team/`（onboarding、H3 指南）、`docs/status/`、`scripts/team-status.sh`。
- Web App 架構決定，見 `docs/plans/web-app.md`。
- **Web App 上線（2026-12-16）**：https://smartintake.bambamboo.xyz ，用 Discord 登入。今日飲水、杯墊事件確認、飲水目標（依體重建議）、問 AI。飲食頁等 H3。

## 進行中

- 確認正式 P1-6 的 prompt v2 已生效（匯出比對）。
- 將 Pi 上現行的 FastAPI（`api`）程式同步進 repo（Web App 的前置工作）。

## 卡住／需要誰幫忙

- **`pi-an`**：Web App 的飲食畫面需要 H3 的食品資料庫、食物紀錄、即時重量，交付項目見 [`docs/team/H3-pi-an.md` 第 8 節](../team/H3-pi-an.md)。

- `pi-an`、`pi-57` 尚未出現在 `app_users`：請各自先在 Discord 用一次「查詢今日飲水」完成註冊，之後才能做 E2E 測試。

## 改了共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）

- 2026-12-16 **api 容器重建**（新增 `/app/*`；`statistics` 多回傳 `goal`；今日目標改為「最近一次設定」）。
- 2026-12-16 **Nginx**：`default.conf` 新增 `listen 8080` server（只轉 `/app/`）；port 80 未變。
- 2026-12-16 **Cloudflare**：新增 `smartintake.bambamboo.xyz → http://smartintake-webhook-proxy:8080`。
- 2026-12-15 **Supabase 權限**：service_role 可更新 `app_users(height_cm, weight_kg)`、新增／更新 `daily_goals`。

- n8n：正式 `SmartIntake - P1-6 Discord AI Agent` 的 System Message 換成 prompt v2（2026-12-14 約 22:55）。
- `docs/CONTRIBUTING.md`：人員改用帳號名稱；`docs/status/` 可直接 commit 到 `main`。

## 下一步

- P1-7：holdout 題驗證、Harness v1.3、statistics API 直接回傳日／月小計。
- Web App：同步 api 程式 → 開 `feat/web-app` → Discord OAuth 登入與 `/app/*` API。
