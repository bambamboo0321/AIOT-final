# Web App 部署紀錄與回滾（Raspberry Pi）

> 首次上線：2026-12-16｜網址：https://smartintake.bambamboo.xyz

## 架構

```
smartintake.bambamboo.xyz（Cloudflare Tunnel）
  → smartintake-webhook-proxy:8080（Nginx，只轉 /app/）
    → smartintake-api:8000
        /app/api/*  Web App API（Session 登入）
        /app/*      前端（~/smartintake/web-dist 唯讀掛載）
```

port 80（`smartintake-hook.bambamboo.xyz`：N2 webhook、Discord interactions）不變。

## 更新流程（之後改版）

1. Mac：`git checkout main && git pull`；`cd frontend/web && npm run build`
2. Mac：`tar czf /tmp/si-web-deploy.tgz -C backend/api app.py webapp.py Dockerfile requirements.txt compose.yaml -C ../../frontend/web dist` → `scp` 到 Pi `/tmp/`
3. Pi：備份 `tar czf ~/smartintake/backups/api-pre-<版本>-$TS.tar.gz -C ~/smartintake api`、`docker tag api-smartintake-api:latest api-smartintake-api:pre-<版本>-$TS`
4. Pi：解壓到 `~/smartintake/deploy-web`，`diff` 確認後複製到 `~/smartintake/api`、`web-dist`
5. Pi：`cd ~/smartintake/api && docker compose up -d --build`；檢查 `/health`、`/app/`、Discord `/water`
6. 只改前端時：只需更新 `~/smartintake/web-dist`，不必重建容器。**一定要用 `rsync -a --delete <新 dist>/ ~/smartintake/web-dist/` 就地同步**，不可 `rm -rf web-dist && cp -r …`：`web-dist` 是 bind mount，刪掉重建後容器仍掛著舊（已刪除）目錄，`/app/` 會變 500。若不小心這樣做，`docker restart smartintake-api` 即可恢復。

## 秘密與設定（Pi，不進 git）

- `~/smartintake/secrets/webapp.env`：`DISCORD_CLIENT_ID`、`DISCORD_CLIENT_SECRET`、`WEBAPP_SESSION_SECRET`、`WEBAPP_BASE_URL`、`N8N_AGENT_WEBHOOK_URL`、`SMARTINTAKE_AGENT_WEBHOOK_KEY`
- Discord OAuth2 Redirects：`https://smartintake.bambamboo.xyz/app/api/auth/callback`（另保留 localhost 開發用）
- Nginx 新增區塊：[`nginx-webapp.conf`](nginx-webapp.conf)

## 回滾到上線前（TS=20261215_173251）

```bash
# api 程式與 image
cd ~/smartintake && rm -rf api && tar xzf backups/api-pre-web-20261215_173251.tar.gz
docker tag api-smartintake-api:pre-web-20261215_173251 api-smartintake-api:latest
cd api && docker compose up -d --no-build
# Nginx（以 cat 覆寫，保留單檔掛載的 inode）
cat ~/smartintake-webhook-proxy/default.conf.pre-web-20261215_173251 > ~/smartintake-webhook-proxy/default.conf
docker exec smartintake-webhook-proxy nginx -s reload
```
Cloudflare 的 `smartintake` hostname 可在後台刪除。

## 上線驗證紀錄（2026-12-16）

| 項目 | 結果 |
|---|---|
| api `/health`、`/app/`、`/app/api/me`（401）、login（302）、internal 無 Key（403） | ✅ |
| 8080：`/app/` 200、`/internal/*` 404、`/health` 404；port 80 `/app/` 404 | ✅ |
| Discord `/water` 今日目標 2,250（新目標規則）、30 天統計不變 | ✅ |
| Discord 問 AI 使用個人目標 2,250 ml | ✅ |
| https://smartintake.bambamboo.xyz 登入 | ✅ |

## 2026-12-16 14:20 即時重量＋Nginx 轉址修正（TS=20261216_142009）

- api 重建：新增 `live.py`（`/internal/scales/live`、`/app/api/scales`、SSE）；前端加「秤的即時狀態」卡片。
- Nginx 8080：加 `absolute_redirect off;`（原本 `/` 會轉到 `http://…:8080/app/`）。
- 驗證：`/health` 200、`/app/api/scales` 401、`/internal/scales/live` 無 Key 403、`https://smartintake.bambamboo.xyz/` → `location: /app/` ✅
- 回滾：`backups/api-pre-live-20261216_142009.tar.gz`（含 api、web-dist）、image `api-smartintake-api:pre-live-20261216_142009`、`default.conf.pre-live-20261216_142009`。

## 2026-12-16 14:47 強制 HTTPS（Cloudflare Redirect Rule）

- 問題：Cloudflare 代理接受 `http://smartintake.bambamboo.xyz`（:80、:8080），明碼 HTTP 也能開啟 Web App（Cookie 為 Secure，不會在 HTTP 送出）。
- 處理：Cloudflare `bambamboo.xyz` → Rules → Redirect Rules：`smartintake force https`
  - 條件：`(http.host eq "smartintake.bambamboo.xyz" and not ssl)`
  - 動作：Dynamic `concat("https://smartintake.bambamboo.xyz", http.request.uri.path)`，301，保留 query string
  - 只作用於 Web App 網域；`smartintake-hook`（N2、Discord）不受影響。未開啟全網域的 Always Use HTTPS。
- 驗證：`:80` 與 `:8080` 皆 `301 → https://smartintake.bambamboo.xyz/app/` ✅

## 2026-12-16 23:21 飲食頁（PR #30，只更新前端，TS=20261216_232130）

- 內容：飲食頁改版（記錄吃前／吃完、標記：資料庫／AI 估算／手動、補記、取消）；今日頁加飲食卡片。後端 food API 已於 TS=20261216_230723 上線。
- 事故：以 `rm -rf web-dist && cp -r` 更新 → bind mount 指向已刪除目錄，`/app/` 500。`docker restart smartintake-api` 後恢復。更新流程第 6 步已改為 `rsync -a --delete`。
- 驗證：`/app/` 200；遠端按「記錄吃前重量」（空秤）→「秤上沒有東西（小於 5 g）」✅（登入、秤使用者檢查、食物秤即時讀值、正式庫 RPC 皆通，未建立紀錄）。
- 待測：實體食物秤完整流程（吃前 → 標記 → 吃完 → 刪除測試紀錄），需有人在秤旁。
- 回滾：`backups/web-dist-pre-food-20261216_232130.tar.gz`（解壓到暫存目錄後以 `rsync -a --delete` 同步回 `web-dist/`）。

## 2026-12-17 17:32 食物秤中文狀態＋飲食頁權限／取消標記（PR #26、#39，TS=20261217_173158）

- api：只更新 `live.py`（PR #26：`EMPTY` 空秤、`SETTLING` 等待穩定、`LOADED` 秤上有東西）。上次 api 部署（`20261216_230723`）後 `backend/api` 只有這個變更。
- 前端（PR #39，以 `rsync -a --delete` 同步）：「記錄吃前重量」「記錄吃完」只有綁定者、食物秤在線且讀值穩定時可按，否則停用並顯示原因（`web-food-ui.md` 2.1）；已標記紀錄加「取消標記」（`DELETE …/food`，`food.md` 4.3）。
- 驗證：`/health` 200、`/app/` 200、`/app/api/scales` 401、容器內 `live.py` 含 `EMPTY`、log 四組 routes＋static 皆在、`web-dist` 含新字串 ✅；網頁確認食物秤顯示「空秤」、非綁定者「記錄吃前重量」停用 ✅（pi 12-17 18:22）。
- 註：檢查前端版本不能 grep 函式名稱（build 會壓縮掉），改 grep 畫面文字，例如 `grep -l '已取消標記' web-dist/assets/*.js`。
- 回滾：`backups/api-pre-food2-20261217_173158.tar.gz`（api、web-dist）、image `api-smartintake-api:pre-food2-20261217_173158`。

## 2026-12-17 22:24 杯墊待確認卡片負號（PR #49，只更新前端，TS=20261217_222357）

- 問題：今日頁待確認卡片寫死「−」，Worker 送 +16.49 ml 時顯示「−16 ml」，與按鈕「記錄 16 ml」不一致（資料本身正確）。
- 修正：改為「杯墊偵測到杯子少了 N ml」，數值取絕對值。`rsync -a --delete` 同步 `web-dist`。
- 驗證：`web-dist` 含「杯子少了」、`/app/` 200 ✅。
- 回滾：`backups/web-dist-pre-pr49-20261217_222357.tar.gz`。
