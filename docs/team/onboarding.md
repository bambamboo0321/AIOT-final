# Onboarding — 遠端存取 Raspberry Pi

> 更新：2026-12-14

## 1. 連線

1. 接受 `pi` 寄出的 Tailscale **裝置分享邀請**（只分享 Pi 這一台）。
2. SSH 登入：

   ```bash
   ssh <你的帳號>@100.78.16.24
   ```

3. 第一次連線請比對 Pi 的主機金鑰指紋，一致才輸入 `yes`：

   ```
   ED25519 SHA256:ZgcRA8TXYI8HPVpFfxvnEw0r2t0TrIvA8QfYdzawWNY
   ```

- 只能用自己的 SSH 公鑰登入，不支援密碼登入。
- Tailscale 只開放 Pi 的 SSH（tcp/22）；其他 Port 從外部連不到。
- SSH Port Forwarding、X11、Agent Forwarding 皆已關閉。

## 2. 帳號權限

| 權限 | `pi-an` | `pi-57` |
|---|---|---|
| SSH 登入 | ✅ | 待建立 |
| `smartintake-dev` 群組 | ✅ | 待建立 |
| `/srv/smartintake/` 讀寫 | ✅ | 待建立 |
| `gpio`（硬體 B） | ✅ | ❌（初期使用 Mock Data） |
| sudo、docker | ❌ | ❌ |
| `/home/pi`（正式環境） | ❌ | ❌ |

需要額外權限（資料庫、API 測試等），請開 Issue 說明用途，由 `pi` 依需求開放。

## 3. Pi 上的目錄

| 路徑 | 用途 | 權限 |
|---|---|---|
| `~`（你的家目錄） | 自己的程式與 git clone | 只有自己 |
| `/srv/smartintake/shared/` | 實驗資料、交換檔案（組員可互相修改） | `smartintake-dev` 讀寫 |
| `/srv/smartintake/h3-hardware-b-20261214/` | H3 工具快照（唯讀） | `smartintake-dev` 唯讀 |

在 `/srv/smartintake/shared/` 請依任務建立子目錄，例如 `shared/h3/`、`shared/h4/`。

## 4. 硬體使用規則（必須遵守）

Pi 上有兩台秤：

| 硬體 | 用途 | BCM GPIO（DT / SCK） | 實體 Pin | 狀態 |
|---|---|---|---|---|
| A | 水秤 | 5 / 6 | 29 / 31（3.3V Pin 17、GND Pin 20） | **正式運作中**（`smartintake-hx711.service`） |
| B | 食物秤 | 17 / 27 | 11 / 13（3.3V Pin 1、GND Pin 9） | H3 開發用 |

1. 只能使用 **GPIO 17、27**（硬體 B）。
2. **絕對不可使用 GPIO 5、6**（硬體 A，正式水秤）。
3. 執行任何 GPIO 程式前先確認：

   ```bash
   gpioinfo | grep -E '"GPIO(5|6|17|27)"'
   ```

   GPIO 5、6 應顯示 `consumer="lg"`（水秤使用中），17、27 不應有 consumer。
4. 出現 busy／resource 錯誤時，**不要重試、不要強制釋放**，停止並回報 `pi`。
5. 測試完結束程式；需要常駐執行的程式，先告知 `pi`。

`gpioinfo` 只列出狀態，不會佔用任何腳位。

## 5. 禁止事項

- 不要把 Key、Token、密碼、私鑰、`.env`、真實健康紀錄 commit 到 GitHub。
- 不要嘗試存取 `/home/pi` 或其他組員的家目錄。
- 不要在 Pi 上執行會寫入正式資料庫的測試；需要時先與 `pi` 確認資料隔離與清理方式。
