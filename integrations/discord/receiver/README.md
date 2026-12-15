# Discord Interactions Receiver（`smartintake-discord`）

> 來源：Raspberry Pi `~/smartintake/discord-receiver`（`scripts/register_water_command.py` 來自 `~/smartintake/`），2026-12-14 同步。
> 已確認磁碟上的程式與執行中的容器內容一致（`diff -rq`）。這次只搬進 repo，**沒有修改任何行為**。

## 部署（Pi 現況）

| 項目 | 值 |
|---|---|
| 容器 | `smartintake-discord`（compose service `discord-receiver`） |
| 啟動 | `docker compose -f compose.yaml -f compose.p1-6.yaml up -d`（兩個 compose 檔疊加） |
| Port | 不對外；只在 `smartintake-hook-net` 內提供 `smartintake-discord:8000` |
| 公開入口 | Nginx `/discord/interactions` → 本容器 |
| 安全設定 | `read_only`、`no-new-privileges`、`tmpfs /tmp`、非 root（uid 10001） |
| Secrets | `env_file`：`secrets/n3-webhook.env`、`api.env`、`agent-webhook.env`（Pi 上，不進 repo） |

**不要從 repo 直接部署到 Pi 而覆蓋現行容器**，先備份再變更。

## 檔案

| 檔案 | 用途 |
|---|---|
| `app.py` | `/discord/interactions`：PyNaCl 簽章驗證、`/water`、`/ping` 指令分派；`/health` |
| `water_ui.py` | `/water` 指令的按鈕／互動，呼叫 `smartintake-api` 的 `/internal/discord/water/*` |
| `discord_ai.py` | AI 問答：呼叫 n8n P1-6 Agent Webhook，PATCH Discord 原始訊息 |
| `scripts/register_water_command.py` | 註冊 `/water` Guild Command（在 Pi 主機上手動執行，讀取 `secrets/discord.env`） |

## 環境變數（名稱見 `.env.example`）

| 變數 | 用途 |
|---|---|
| `DISCORD_PUBLIC_KEY` | Discord 簽章驗證用的**公開**金鑰（非機密，寫在 `compose.yaml`） |
| `SMARTINTAKE_N3_KEY` | 呼叫 n8n N3 Webhook |
| `SMARTINTAKE_API_KEY` | 呼叫 `smartintake-api` 的 internal 路由 |
| `SMARTINTAKE_AGENT_WEBHOOK_KEY` | 呼叫 n8n P1-6 Agent Webhook |
| `DISCORD_BOT_TOKEN` | 只給 `register_water_command.py` 使用 |
