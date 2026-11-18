# SmartIntake — System Design

> 狀態：設計草案 v0.1；本文件描述規劃，**不代表功能已實作或驗證**。實作更新後請同步修訂。

## 1. Problem & Goals

固定實驗室／辦公室的飲水與飲食紀錄常需手動輸入，容易遺漏；重量感測雖減少輸入，卻無法從重量差單獨證實「喝下多少」。SmartIntake 以低成本重量感測、可修正事件、可信營養資料與 Tool-Grounded Domain AI Agent 降低紀錄負擔，並保留來源追溯。

**MVP 範圍**：三名測試使用者、兩台分離的 Load Cell + HX711（飲水杯墊／食物秤）、固定工作場域、Python Sensor Worker、FastAPI、Supabase PostgreSQL、Discord Bot（優先驗證）、n8n Agent。LINE 與 Dashboard 由成員 C 規劃，依時程決定展示深度。

**明確排除 MVP**：吸管模式、IMU、相機辨識、自訓 AI 模型、Apple Health／InBody 匯入、身體健康分數與醫療診斷。

## 2. Components & Ownership

| 模組 | 功能 | 主要維護 |
|---|---|---|
| hardware/ | Raspberry Pi 4、HX711、校正、穩定重量、飲水 FSM、緩衝 | A |
| backend/ | FastAPI、驗證與授權、統計與營養計算、事件歸屬 | B（A/C 協作） |
| database/ | PostgreSQL schema / migrations / seed | B |
| agent/ | 工具定義、Prompt、領域知識與 E5 測試 | B |
| integrations/n8n/ | Workflow 編排、Webhook、Agent 工具連線 | C（B 協作） |
| integrations/discord/、integrations/line/ | Bot、身份、互動確認 | C |
| frontend/ | Dashboard（依期末時程） | C |
| contracts/ | 跨模組資料與互動規格 | A/B/C 共同確認 |
| experiments/ | E1–E5 Ground Truth、測試腳本、分析 | 三人 |

## 3. Data Flow

```mermaid
flowchart TD
  W["① 飲水杯墊 / 食物秤"] --> S["② Raspberry Pi Sensor Worker + FSM"]
  S --> API["③ FastAPI：驗證、事件處理與計算"]
  DB[("④ Supabase PostgreSQL")] <--> API
  U["⑤ Discord Bot（MVP） / LINE（規劃）"] --> N["⑥ n8n Tool-Grounded Agent"]
  N --> T["⑦ FastAPI read-only tools"]
  T --> API
  N --> U
  API --> U
  API -. "已授權彙整資料" .-> F["⑧ Dashboard（規劃）"]
```

> n8n 可部署於 Raspberry Pi，既有服務需先盤點並備份，不預設重新安裝。部署詳細方式以實測結果補充。

## 4. Hydration & Dietary Events

### Hydration

1. 量測杯子放置時的穩定重量；偵測拿起、離開、放回。
2. 根據前後穩定重量差產生 **drink_candidate**，不是直接證實飲水。
3. 一般候選事件自動記錄但允許撤銷；歧義事件要求使用者確認。
4. 保留 raw observation、candidate、confirmation/correction 及 final record 的關係。
5. 倒水／灑出／換杯等須納入 E2；實際閾值需校正實驗決定，10 g／120 s 僅為假設參數。
6. 場域外飲水靠手動補登。

### Food

- **單一食物**：先選食物 → 容器歸零 → 量淨重 → 依資料庫每 100 g 數值換算 → 使用者確認。
- **便當／混合餐**：若無可靠淨重與拆分資料，使用有標記的參考份量／餐點營養估算；不得把未知餐盒毛重當食物淨重。
- 食物來源優先台灣食品營養成分資料，再考慮 USDA FoodData Central；LLM 不得捏造營養成分。

## 5. Multi-User Rules

三人共用兩台秤與一個 active device session。切換時同步更新兩台設備的有效 Session Version；事件在開始時記錄 session 版本，後續切換不可重新歸屬舊事件。後端必須以可信 Session、裝置認證及交易機制驗證身分。Discord/LINE 問答身分獨立於目前秤的 active session。

## 6. AI Agent & Domain Analytics

n8n 負責意圖理解、工具選擇與回覆整合；FastAPI 負責使用者授權、日期與時區、運算與資料來源。第一階段只有六個**唯讀**工具：

- `get_daily_hydration`
- `get_hydration_history`
- `get_food_history`
- `get_nutrition_summary`
- `get_goal_progress`
- `get_record_sources`

LLM 不得自行決定其他 user_id、越權查詢、直接修改 DB，或將缺失紀錄當作零攝取。固定排程提醒不等於 Agent 推理。

## 7. API & Implementation Mapping

權威介面請參閱 [Sensor Event Contract](contracts/sensor-event.md)、[Agent Tools](contracts/agent-tools.md)、[Interactions](contracts/interactions.md)。所有新 endpoint 以這些契約及測試對齊，再合併 PR。

## 8. Evaluation

| 實驗 | 主題 | 指標 |
|---|---|---|
| E1 | 重量準確度、漂移、穩定時間 | MAE、RMSE、最大絕對誤差 |
| E2 | 飲水／倒水／灑出／換杯／誤觸；A 重量差、B FSM、C FSM+人工確認 | Precision、Recall、F1、確認負擔 |
| E3 | 三人 × 兩台秤切換 | 錯誤歸屬率、切換成功率／時間 |
| E4 | 手動表單 vs 半自動紀錄；交叉平衡順序 | 操作時間、次數、遺漏率、完成率 |
| E5 | ≥30 固定 Agent 測試案例 | 工具選擇、數值、來源、授權、安全 |

**目前無正式 E1–E5 結果；不可虛構數據。**

## 9. Security & Deployment

- `.env`、Token、n8n Credentials、Supabase service-role keys、真實個人健康資料不得提交 Git。
- n8n Workflow 匯出 JSON 前檢查是否含 secrets、真實 Webhook Token 或個資；公開 Webhook 必須驗證，管理入口限制存取。
- 感測器至 API 需裝置驗證、事件唯一 ID、防重放／冪等；資料庫最小權限，個人資料依授權隔離。
- `.env.example` 僅放空白或假的設定名稱。
- 部署、How to Run 及實際測試結果應隨功能逐步補齊，不能先宣稱可執行。

## 10. Future Work

見 [Future Work](docs/FUTURE_WORK.md)：Apple Health 匯出資料、InBody、睡眠與運動趨勢、可解釋且經驗證的 Wellness Score；均不屬於當前 MVP。

## 11. Project Handover Status

目前以文件／契約定義與模組開發為主。最終交付需含 Source Code、README（Installation / How to Run / Demo）、設計架構、資料來源、實驗結果、>20 頁簡報及 >10 分鐘影片。OpenSpec 非此階段必須項目。
