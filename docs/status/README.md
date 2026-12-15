# Team Status

每人一個狀態檔，**只改自己的檔案**，所以可以直接 commit 到 `main`，不需要發 PR，也不會互相衝突。

| 檔案 | 帳號 |
|---|---|
| [pi.md](pi.md) | `pi` |
| [pi-an.md](pi-an.md) | `pi-an` |
| [pi-57.md](pi-57.md) | `pi-57` |

## 什麼時候更新

- 每次收工前（花 1 分鐘）。
- 改到**共用的東西**時立刻更新：資料庫 schema、`contracts/`、Nginx／Docker／n8n 設定、Pi 上的服務。

## 怎麼更新

```bash
git checkout main && git pull --rebase
# 編輯 docs/status/<你的帳號>.md
git add docs/status/<你的帳號>.md
git commit -m "docs(status): <帳號> YYYY-MM-DD"
git push
# 回到自己的 feature branch 繼續開發
```

## 怎麼看別人的狀況

```bash
scripts/team-status.sh
```

會顯示三人的狀態檔、各 branch 最新 commit，以及 `main` 上你還沒合進來的變更（特別標出 `contracts/`、`database/`）。

## 格式（照抄即可）

```markdown
# <帳號> 狀態

更新：YYYY-MM-DD HH:MM
任務：<任務編號與名稱>
Branch：<目前開發的 branch>

## 完成

## 進行中

## 卡住／需要誰幫忙

## 改了共用的東西（schema、contract、Nginx、Docker、n8n、Pi 服務）

## 下一步
```

不要寫入任何 Key、Token、密碼、私鑰或真實健康紀錄。
