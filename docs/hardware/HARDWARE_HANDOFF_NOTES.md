# SmartIntake — Hardware Handoff Notes

> 來源：[開始 Discord n8n 整合](https://chatgpt.com/c/6afe6bcd-ea54-83ee-92c5-b7275862773e)。整理日期：2026-11-25（Asia/Taipei）。
>
> 先閱讀 [完整 Hardware Development Handoff](HARDWARE_DEVELOPMENT_HANDOFF.md)，再將下方補充 Prompt 一起交給組員的 Agent。補充 Prompt 原文完整保留；文末另外收錄同一段對話中的安全關機與設備交接操作。
>
> 既有服務狀態與自動重啟設定為原對話當時的回報，接手後仍需現場確認。原廠說明書連結隨原文保留；原對話曾回報網站讀取遭遇 403，尚未確認實際模組型號、接腳與電壓，本次整理也未驗證說明書內容。

## SmartIntake 硬體交接補充說明

目前主開發者準備將 Raspberry Pi 4 實體設備交給硬體組員，進行 HX711 + Load Cell 接線、重量讀取與校正。

### 硬體資料來源

原廠參考說明書：

https://www.xinlucity.com/?s=resourcedetail/index/id/81.html

請優先閱讀原廠說明書，並確認實際模組型號、供電電壓、接腳位置及接線方式。

若無法讀取網址，請要求組員提供 PDF 或模組照片，不得憑猜測接線。

### Raspberry Pi 已有的環境

- Raspberry Pi 4
- Debian GNU/Linux 13
- Docker Compose
- Tailscale
- n8n
- Cloudflare Tunnel
- Discord Receiver
- SmartIntake FastAPI
- Supabase 雲端資料庫

這台 Raspberry Pi 不是全新安裝的設備。

請保留現有 Docker 容器、設定、資料與網路環境。

不要隨意執行：

- `docker compose down -v`
- `docker system prune --volumes`
- 重灌作業系統
- 格式化 SD 卡
- 修改現有服務使用的密鑰
- 未經確認的大範圍系統升級

### 硬體工作

負責完成：

1. HX711 與 Load Cell 型號確認。
2. Raspberry Pi GPIO 接線。
3. Python 讀取重量。
4. 歸零與砝碼校正。
5. 重量濾波與穩定度測試。
6. 飲水事件辨識。
7. 第二台食物秤的重量讀取。

請建立獨立的 `hardware/` 開發目錄，不直接修改原有 FastAPI 或 Discord 程式。

### 重新開機

主開發者會先執行 `sudo shutdown -h now`，關機後才移交設備。

組員取得 Raspberry Pi 後，在未確認硬體接線前，不要將 HX711 接入 GPIO 並通電。

重新啟動後先確認：

`sudo docker ps`

以及：

`sudo docker network inspect smartintake-hook-net`

如果任何既有容器異常，先回報主開發者，不要擅自刪除或重建。

### 每個階段的交付

請提供：

- 接線圖與 GPIO 對照表
- Python 原始程式
- 測試結果
- 校正係數
- 問題紀錄
- 與 SmartIntake 後端整合所需的事件資料格式

實作時保留可模擬測試的介面，讓主開發者即使沒有實體 Raspberry Pi，也能繼續完成後端整合。

---

## 附錄：原對話中的安全關機與設備交接操作

## 一、把 Raspberry Pi 交給組員，原本的服務會怎樣？

| 項目 | 關機後的影響 |
|--------|--------|
| Raspberry Pi 內的程式碼 | 保留 |
| Docker 容器與設定 | 保留 |
| n8n Workflow | 保留 |
| Discord Bot `/water`、`/ping` | 暫時無法回應 |
| Supabase 雲端資料庫 | 繼續存在，不受影響 |
| Tailscale 遠端連線 | 暫時中斷 |
| Cloudflare Tunnel | 暫時離線 |

**關機不等於刪除 Docker 容器。** 你目前使用的容器都有自動重啟設定，因此重新開機後，正常情況下會自動啟動。

不過，先前手動將 n8n 加入 `smartintake-hook-net` 的設定，在容器被重新建立時可能消失。一般單純重開機不會造成這個問題。

## 二、交接前：安全關機流程

### Step 1：最後確認目前服務狀態

在你的 Mac SSH 連線中執行：

```bash
sudo docker ps \
  --format "table {{.Names}}\t{{.Status}}"
```

確認目前各容器正常即可。

建議再檢查儲存空間：

```bash
df -h /
```

### Step 2：正常關閉 Raspberry Pi

執行：

```bash
sudo shutdown -h now
```

SSH 連線隨後會中斷，這是正常的。

**不要立即拔除電源**

等待系統完成關機，通常可觀察 ACT 活動指示燈停止閃爍。若 LED 狀態不容易判斷，請參考 Raspberry Pi 4 的關機指示，確認已完成關機再拔電。

接著就可以把 Raspberry Pi、電源供應器、兩組重量感測器與杜邦線交給組員。

### GPIO 操作與遠端協作

我另外建議你和硬體組員約定：**接線、搬動 GPIO 或調整模組供電時先關機；完成接線檢查後再開機測試**。他們平常寫 Python、執行校正及讀取數據時，當然可以保持 Raspberry Pi 開機，你也可以在它連上網路後透過 Tailscale 遠端協作。
