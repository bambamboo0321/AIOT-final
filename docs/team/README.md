# SmartIntake Team Docs

組員工作文件的集中處，位於 `main`，由專案負責人 `pi` 維護，組員以 `git pull` 取得最新版本。

> 本資料夾只放規則、路徑、步驟與公開資訊。**不放任何 Key、Token、密碼、私鑰或真實健康紀錄。**

## 文件

| 文件 | 對象 | 內容 |
|---|---|---|
| [onboarding.md](onboarding.md) | 所有組員 | 連線方式、帳號權限、Pi 上的目錄、硬體使用規則 |
| [H3-pi-an.md](H3-pi-an.md) | `pi-an` | H3 硬體 B（食物秤）工具、驗收與開發步驟 |
| H4-pi-57.md | `pi-57` | 待建立 |

## 命名規則

| 類別 | 用法 | 範例 |
|---|---|---|
| 人員 | Pi Linux 帳號（永久身分） | `pi`、`pi-an`、`pi-57` |
| 硬體 | A、B 只指硬體 | 硬體 A = 水秤、硬體 B = 食物秤 |
| 任務 | 任務編號（可調整） | P1-7、H3、H4 |

`docs/CONTRIBUTING.md` 已改用帳號名稱；人員與任務以本資料夾為準。

## 目前分工（2026-12-14）

| 帳號 | 任務 |
|---|---|
| `pi` | P1-7 AI Agent 安全性、三人資料隔離、≥30 組 Agent 測試；Pi 管理 |
| `pi-an` | H3 第二台食物秤（硬體 B） |
| `pi-57` | H4 雙秤同步使用者切換 |

## 回報方式

每人在 [`docs/status/`](../status/README.md) 維護自己的狀態檔（可直接 commit 到 `main`）；開工前執行 `scripts/team-status.sh` 查看其他人的狀況。

測試結果、問題與阻塞，請以 GitHub Issue 回報（標題以任務編號開頭，例如 `[H3] hx711_raw 讀值逾時`），或直接告知 `pi`。附上的輸出請先移除任何長字串金鑰。

## 追蹤與決議

- [`h4-decisions.md`](h4-decisions.md)：H4 換人決議與 Worker API 介面（以此為準）
- [`tracking.md`](tracking.md)：已送出給組員的要求與 PR 審查狀態
