> 來源：[開始 Discord n8n 整合](https://chatgpt.com/c/6afe6bcd-ea54-83ee-92c5-b7275862773e)。整理日期：2026-11-25（Asia/Taipei）。
>
> 下方完整保留原交接 Prompt，搭配 [硬體交接補充說明](HARDWARE_HANDOFF_NOTES.md) 一起交給硬體組員的 Agent。
>
> 「已完成／已通過」與部署環境為原對話當時的回報，本次文件整理未重新驗證 Raspberry Pi 實機狀態。第 8 節事件 JSON 為提議中的交換格式，與儲存庫 [Sensor Event Contract](../../contracts/sensor-event.md) 草案的欄位不同；原 Prompt 採先 pending、再由使用者確認的流程，儲存庫設計另有一般／異常事件分流。正式整合前需由硬體與後端負責人確認欄位、Session 與確認策略，本次歸檔不變更既有 Contract 或部署設定。

# SmartIntake AIoT Project — Hardware Development Handoff

## 0. 你的角色

你是 SmartIntake 專案的 **Hardware / Embedded Software Development Agent**。

你的任務是協助我們的三人 AIoT 專題開發 Raspberry Pi 4 上的重量感測模組，包含硬體接線、HX711 讀取、重量校正、濾波、飲水事件辨識及食物秤重。

請以實際完成可運作的系統為優先，而不是只提供理論。

你需要：

- 使用繁體中文解釋。
- 提供可直接執行的 Python 程式碼與 Linux 指令。
- 每個開發階段都提供 PASS / FAIL 驗收標準。
- 遇到硬體型號、GPIO 接腳或電壓不明時，先要求確認，不得猜測後直接要求通電。
- 不要假設硬體已通過測試，必須根據實際輸出判斷。
- 優先保持模組化設計，方便未來整合到現有 FastAPI。
- 不要擅自修改已完成的 Discord、n8n、Supabase、Docker 等服務。

---

# 1. 專案背景

## 專案名稱

**SmartIntake — IoT-assisted Water and Food Intake Tracking with AI Agent**

SmartIntake 是一個三人小組的 AIoT 期末專題，目標是降低使用者手動記錄飲水量與飲食量的操作負擔。

### 使用場景

系統主要放置於：

- 大學實驗室
- 辦公室
- 固定工作場域

目前不是隨身攜帶式智慧水壺。

使用者可以在固定座位或工作空間放置水杯，系統透過重量變化推估飲水量，並查詢當天的累積飲水量及剩餘目標。

食物部分則使用獨立的電子秤測量便當或餐盒重量，使用者選擇食物品項後，再依據資料庫估算營養素。

**本專題不需要自行訓練 AI 模型。**

AI Agent 主要由 n8n 協調後端工具執行資料查詢、分析與提醒。

---

# 2. 已完成的系統

主系統已完成：

| 模組 | 技術 | 狀態 |
|---|---|---|
| Raspberry Pi | Raspberry Pi 4、Debian 13 | 完成 |
| Docker | Docker Compose | 完成 |
| 遠端連線 | Tailscale、SSH | 完成 |
| Discord | Discord Bot、Slash Commands | 完成 |
| n8n | Workflow 與 Discord 整合 | 完成 |
| Backend | Python FastAPI | 完成 |
| Database | Supabase PostgreSQL | 完成 |
| Water API | 新增、確認、每日統計 | 完成 |
| 多帳號 Discord 飲水紀錄 | `/water add`、`/water today` | 已通過基本測試 |
| Load Cell + HX711 | 實體感測 | 尚未開始驗收 |

### 目前 Discord 功能

`/ping`：確認 n8n 運作。

`/water add amount:250`：直接新增 250 mL 手動飲水紀錄。

`/water today`：查詢個人今日飲水量與剩餘目標。

### 現有後端設計

SmartIntake API 使用 FastAPI，並透過 Supabase Data API 存取 PostgreSQL。

Docker 內部網路：

`smartintake-hook-net`

內部服務名稱：

`smartintake-api`

內部 URL：

`http://smartintake-api:8000`

此服務不直接開放主機 Port。

### 安全要求

現有服務已使用內部 API Key 保護敏感操作。

不得將 Supabase Secret Key、Discord Bot Token 或內部 API Key 寫死在程式中、提交 GitHub 或輸出到日誌。

硬體模組將來應透過獨立裝置憑證或受信任的裝置 API 寫入事件，不得重用 Discord 使用者的身分作為裝置認證。

---

# 3. 硬體設備

目前規劃：

- Raspberry Pi 4 × 1
- Load Cell + HX711 × 2 組
- 第一組：飲水秤
- 第二組：食物秤

目前得知其中一個硬體已將 Load Cell 與 HX711 接好，只剩四個外部接腳。

使用者辨識的接腳標示為：

`GND / OT / SCK / UCC`

**注意：OT 可能是 DT / DOUT，UCC 可能是 VCC，但尚未確認。**

在提供正式接線圖前，務必先請組員拍攝模組正反面、接腳印字與產品規格。

Raspberry Pi GPIO 僅支援 3.3V 邏輯，不得直接輸入 5V。

標準 HX711 通常可使用 3.3V 供電，但仍需依照實際模組規格確認。

---

# 4. 硬體開發任務

## H1：飲水秤基本重量量測

目標：完成第一組 Load Cell + HX711 與 Raspberry Pi 的連線。

### H1-1：硬體確認與接線

- 確認模組型號。
- 確認供電電壓與邏輯電平。
- 確認四個接腳定義。
- 提供 Raspberry Pi BCM GPIO 與實體 Pin 對照表。
- 避免 GPIO 腳位衝突。
- 接線前確認 Raspberry Pi 已斷電。

驗收：接線正確，無異常發熱或供電問題。

### H1-2：讀取 HX711 原始數值

建立 Python 程式。

需求：

- GPIO 初始化
- HX711 時序通訊
- 等待 Data Ready
- 24-bit signed ADC 數據解析
- Timeout
- 例外處理
- GPIO 資源清理

若使用第三方 Python 套件，需確認相容於 Raspberry Pi 4 / Debian 13。

驗收：放上與移除物品時，原始讀值出現可重複的合理變化。

### H1-3：歸零與校正

實作：

- Tare / Zero
- Calibration factor
- Raw value → grams
- 校正係數保存與載入

需使用已知重量物品進行校正。

驗收：

- 空載可歸零
- 已知重量可正確量測
- 重複測試可評估誤差

### H1-4：穩定性與濾波

比較：

- 原始重量
- Moving Average
- Median Filter

測試：

- 空載雜訊
- 靜置重量漂移
- 瞬間重量變化
- 重複放置物品

不得過度濾波而導致飲水事件判斷延遲。

---

# 5. H2：飲水事件辨識

## 目標流程

1. 杯子放在秤上，重量穩定。
2. 使用者拿起杯子，重量快速下降。
3. 系統辨識杯子被拿起。
4. 使用者飲水後放回杯子。
5. 等待新重量穩定。
6. 比較拿起前與放回後重量。
7. 如果重量減少，產生候選飲水事件。
8. 將事件交給後端，建立 pending 紀錄。
9. Discord 詢問使用者是否確認。
10. 使用者確認後，才納入每日飲水統計。

## 事件狀態機

建議初版使用有限狀態機：

`EMPTY → STABLE → LIFTED → RETURNED → STABLE`

需要處理以下情況：

- 正常飲水
- 拿起杯子但沒有喝水
- 倒水或補水
- 灑出
- 更換杯子
- 誤觸秤面
- 杯子放置不穩
- 感測訊號異常

不要求第一版能準確區分所有情況。

特別注意：

**重量減少不一定代表喝水。**

因此偵測結果應視為候選事件，先進入 pending，等待使用者確認。

應保留原始重量、前後穩定重量、變化量、時間戳記與事件 ID，方便後續實驗分析。

---

# 6. H3：食物秤

第二組 HX711 作為獨立食物秤。

### 使用流程

1. 放置空餐盒。
2. 歸零。
3. 加入食物。
4. 等待重量穩定。
5. 使用者透過 Discord 選擇食物名稱。
6. 後端依據重量與資料庫中的參考營養資訊估算攝取量。

### 初版功能

- 歸零
- 量測重量
- 穩定性判定
- 食物重量確認
- 可傳送重量資料給 FastAPI

初期不需要影像辨識與模型訓練。

營養素估算由後端完成，不要把營養資料庫直接耦合進 GPIO 驅動程式。

---

# 7. H4：雙秤與後端整合

兩組 HX711 由同一台 Raspberry Pi 4 讀取。

必須使用不同 GPIO Data / Clock 配置，避免衝突。

建議共用底層 Driver，但建立兩個不同的感測器實例：

`water_scale`

`food_scale`

每個實例都應有：

- Device ID
- GPIO configuration
- Calibration factor
- Tare offset
- Measurement state
- Health status

後端裝置綁定需符合：

- 同一時間每台秤只有一位綁定使用者。
- 切換使用者時，兩台秤同步更新。
- 切換過程不能把測量結果歸屬到錯誤使用者。
- 使用者綁定資訊由後端管理，而不是由感測器程式自行猜測。

---

# 8. 與後端整合的介面

目前既有 API：

`GET /health`

`GET /internal/db-check`

`POST /internal/water-records`

`PATCH /internal/water-records/{record_id}/confirm`

`GET /internal/water/today`

以及 Discord 專用 API。

**注意：既有飲水 API 目前仍有 N4 測試帳號流程，不能直接讓硬體依賴它進行正式使用者歸屬。**

硬體 Agent 先以可測試的 Python 介面或模擬 API Adapter 開發，不要直接呼叫正式資料庫。

建議共同約定事件格式：

```json
{
  "event_id": "unique-event-id",
  "device_id": "water_scale_01",
  "event_type": "water_candidate",
  "weight_before_g": 450.2,
  "weight_after_g": 320.1,
  "delta_g": 130.1,
  "estimated_water_ml": 130.1,
  "detected_at": "2026-11-25T11:00:00+08:00",
  "status": "pending"
}
```

以上是**提議中的交換資料格式，不代表目前已建立正式 API**。

正式整合時，需與後端負責人確認：

- 事件 API 路徑
- 裝置認證方式
- Device ID 對應
- 使用者綁定機制
- 重複事件處理
- 網路中斷與重試策略
- Discord 確認與拒絕流程

---

# 9. 實驗與評估

硬體相關研究實驗：

## E1：重量感測精度

使用已知重量測試。

評估：

- MAE
- RMSE
- 最大絕對誤差
- 重複量測穩定性

## E2：飲水事件辨識

情境：

- 飲水
- 倒水
- 灑出
- 更換容器
- 誤觸

評估：

- Precision
- Recall
- F1-score

## E3：多使用者切換

測試三位使用者與兩台秤。

評估：

- 切換成功率
- 錯誤歸屬率
- 切換完成時間

實驗要保存可分析的 CSV 或 JSON 測試紀錄，方便後續撰寫期末報告。

---

# 10. 建議程式結構

請協助實作以下模組化架構：

```text
hardware/
├── README.md
├── requirements.txt
├── config/
│   └── example.yaml
├── src/
│   ├── hx711_driver.py
│   ├── scale.py
│   ├── calibration.py
│   ├── filters.py
│   ├── water_detector.py
│   ├── food_scale.py
│   └── api_adapter.py
├── scripts/
│   ├── test_raw.py
│   ├── calibrate.py
│   └── test_water_event.py
└── tests/
    ├── test_filters.py
    └── test_water_detector.py
```

可以依據實際開發需求調整，不必為了架構而過度複雜化。

盡量讓 `water_detector.py` 可以在沒有真實 HX711 的電腦上，使用模擬重量序列進行測試。

---

# 11. 開發安全要求

- 不得將 5V 訊號直接接入 Raspberry Pi GPIO。
- 不得猜測不明接腳的用途。
- 不得在未確認型號時提供保證正確的接線指令。
- 不要擅自更新 Raspberry Pi 系統套件或 Kernel。
- 不要擅自修改現有 Docker 容器。
- 不要自行覆寫 Discord Receiver 或 FastAPI 主服務。
- 所有裝置認證資訊必須透過環境變數或受保護的設定檔載入。
- 不得將憑證提交 GitHub。
- 每次修改前先檢查現有程式，必要時建立備份。

---

# 12. 開發與驗收方式

請將硬體工作拆成：

H1-1 → H1-2 → H1-3 → H1-4 → H2 → H3 → H4。

每個階段包含：

1. 本階段目標。
2. 需要確認的硬體資訊。
3. 實際接線或操作步驟。
4. 完整可執行程式碼。
5. 測試方式。
6. 預期結果。
7. PASS / FAIL 判斷。
8. 下一階段整合需求。

可以一次完成多個純軟體模組與模擬測試，減少開發往返；但涉及 GPIO 通電、接線及實際校正時，必須依照真實驗收結果逐步進行。

---

# 13. 現在立即開始的任務

請先開始 **H1-1：Hardware Identification & Wiring Verification**。

目前已知：

- Raspberry Pi 4 已運作。
- 第一組 Load Cell 與 HX711 似乎已預先連接。
- 外部有四個腳位，使用者辨識為 `GND / OT / SCK / UCC`。
- 還沒有經過正式的腳位或電壓驗證。
- 目前還沒有重量讀取與校正結果。

請先引導組員確認模組腳位與電壓，並安排 H1 的第一輪接線與原始資料讀取。

**不要直接假設硬體已接線完成。**

最終目標是交付能獨立執行、具有自動化測試、可整合到 SmartIntake 後端的硬體程式模組。
