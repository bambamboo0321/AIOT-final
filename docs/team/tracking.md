# 組員追蹤與審查（給負責「審查／追蹤進度」的 AI 對話與 pi）

> 建立：2026-12-16｜由 `pi` 指定。本檔是追蹤工作的起點；**狀態以各人的 `docs/status/<帳號>.md` 與 GitHub PR 為準**，本檔只記錄已送出的要求與審查。

## 1. 分工（AI 對話之間）

| 對話 | 負責 | 不碰 |
|---|---|---|
| **組員追蹤**（讀本檔的你） | 審查 `pi-an`、`pi-57` 的 PR；追進度；草擬給組員的訊息；更新本檔 | 不部署、不改 Pi 正式環境、不改 n8n、不改 `backend/api` 正式程式 |
| Web App／部署 | `frontend/web`、`backend/api/webapp.py`、`live.py`、Pi 部署（`deploy/web-app/`） | — |
| P1-7 | AI Agent 測試、prompt、n8n workflow | — |

## 2. 必讀

| 文件 | 內容 |
|---|---|
| [`docs/team/README.md`](README.md)、[`onboarding.md`](onboarding.md) | 人員、帳號、規範 |
| [`h4-decisions.md`](h4-decisions.md) | **H4 換人決議與 Worker API 介面**（以此為準） |
| [`H3-pi-an.md`](H3-pi-an.md) 第 8 節 | Web App 需要 H3 交付的項目 |
| `contracts/h4-session.md`（PR #5／#11 分支） | pi-57 的 API 規格 |
| [`../../contracts/scale-live.md`](../../contracts/scale-live.md) | 即時重量（Worker → API）格式 |
| [`../status/`](../status/README.md) | 三人狀態；開工前執行 `scripts/team-status.sh` |

人員：`pi`（負責人）、`pi-an`（GitHub AngJeng，H3 食物秤＝硬體 B）、`pi-57`（GitHub wujin57／武晉宋，H4 換人 API）。硬體 A＝水秤（GPIO 5/6），硬體 B＝食物秤（GPIO 17/27，pi-an 只能用 17/27）。

## 3. 已送出的要求（2026-12-16）

### pi-57 — PR #11 審查（審查範圍 aea85cb、9843642、58ed0d6）

| # | 要求 | 類別 | 狀態 |
|---|---|---|---|
| 1 | 差值 ≥ 10 g 才建紀錄，拿掉 500 上限 | 修改 | ⬜ |
| 2 | Sensor Key 錯誤回 403（原 401） | 修改 | ⬜ |
| 3 | 改用 PostgREST 呼叫 RPC（正式 api 只有 Supabase REST，沒有資料庫密碼） | 上線需要 | ⬜ |
| 4 | 附 migration（`database/migrations/`），只 GRANT RPC 需要的，不要 DELETE／TRUNCATE | 上線需要 | ⬜ |
| 5 | 「換成我」API：actor 由伺服器決定（app_users.id），寫進 `contracts/h4-session.md` | 上線需要 | ⬜ |
| 6 | 「秤現在是誰的」唯讀 RPC：輸入 device_id，回傳 owner app_users.id 與 session 狀態（Web App 即時重量卡片用） | 上線需要 | ⬜ |

不用做：食物秤白名單（等 D3）；不要動現行 `/internal/sensor/water-event-for-discord`。

### pi-an — H3 待辦

| # | 要求 | 狀態 |
|---|---|---|
| 0 | 登入 Web App（https://smartintake.bambamboo.xyz）完成註冊 | ⬜ |
| 1 | 決定 D3：歸零後多久算失敗；被換人時暫停或取消 | ⬜ |
| 2 | 讀 `contracts/h4-session.md` 與決議：開始秤之前先向 API 登記取得 session（會改 `food_scale.py`） | ⬜ |
| 3 | 把 main 合併進 `feat/h3-second-scale`，unittest 全過 | ⬜ |
| 4 | pi-57 API 出來後接上：開始秤 → 登記 → 完成 → 送出 | ⬜ |
| 5 | Web App 飲食頁需要：食品資料庫、食物紀錄、即時淨重（`H3-pi-an.md` §8、`scale-live.md` kind=food） | ⬜ |
| 6 | E1 食物秤精度：4–5 個已知重量，每個 5 次，MAE／RMSE／最大誤差，原始資料 `/srv/smartintake/shared/h3/` | ⬜ |
| 7 | 校正砝碼 233.5 g 或 233.7 g，實測確認 | ⬜ |

PR #2（H3）已看過：GPIO guard 擋 5/6、測試完整 👍。

## 4. 審查原則

- 標明審查的 commit（短 SHA＋時間）；只讀程式時要寫「未實際執行測試」。
- 對照 `h4-decisions.md`、contracts；與決議不一致就列出，不自行改決議。
- 不要求、也不接受把 Key／Token／密碼貼進 PR 或聊天。
- 寫給組員的訊息：不寫日期時程，依優先順序列出，「做完一項就推上來」。
- 每次審查或組員回報後，更新本檔第 3 節的狀態欄（✅／🟡／⬜）並註明日期。
