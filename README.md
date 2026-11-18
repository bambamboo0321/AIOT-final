# SmartIntake — AIOT Final Project

> **IoT + Domain AI Agent for Hydration and Dietary Monitoring**  
> 開發狀態：系統設計與協作文件已建立；實作與實驗結果請以各模組及 GitHub PR 為準。

## 專題簡介

SmartIntake 是面向**實驗室與辦公室固定工作場域**的半自動化飲水與飲食紀錄系統。利用 Raspberry Pi 4、兩組 Load Cell + HX711、FastAPI、Supabase PostgreSQL、Discord Bot 與 n8n Tool-Grounded AI Agent，降低記錄操作負擔並保留事件與營養數值的依據、修正與追溯能力。

**非可攜式智慧水壺**。重量減少只代表候選飲水事件，不能直接證明使用者飲用；一般事件可撤銷，異常事件由使用者確認。食品單品以歸零淨重換算，混合餐點使用明確標示的參考營養估算。

## Team & Ownership

| 成員 | 職責 | 主要目錄 |
|---|---|---|
| A | Raspberry Pi、Load Cell、HX711、校正、飲水 FSM、感測事件 | [hardware/](hardware/) |
| B | DB、食品資料、FastAPI、營養分析、Agent Tool 與 E5 測試 | [backend/](backend/)、[database/](database/)、[agent/](agent/) |
| C | Discord／LINE、n8n Workflow、Dashboard、多人互動與整合 | [integrations/](integrations/)、[frontend/](frontend/) |

三位組員共同維護 [contracts/](contracts/) 和 [DESIGN.md](DESIGN.md)，跨模組欄位修改須 review。

## Architecture

```mermaid
flowchart LR
  S["Raspberry Pi + 2 Load Cells"] --> W["Sensor Worker + FSM"]
  W --> A["FastAPI"]
  A <--> D[("Supabase PostgreSQL")]
  U["Discord（MVP） / LINE（規劃）"] <--> N["n8n Domain AI Agent"]
  N -->|Authorized Read-only Tools| A
  U -->|Confirmation / Selection| A
  A --> F["Dashboard（規劃）"]
```

## Documentation

| 文件 | 內容 |
|---|---|
| [DESIGN.md](DESIGN.md) | 架構、資料流、核心演算法、Agent、實驗與安全 |
| [Development Plan](docs/DEVELOPMENT_PLAN.md) | 四個 Phase、三人工作項目與驗收 |
| [Contributing](docs/CONTRIBUTING.md) | Feature Branch、PR、跨組溝通與修改規範 |
| [Sensor Event Contract](contracts/sensor-event.md) | 裝置事件、Session 歸屬、冪等、錯誤處理 |
| [Agent Tool Contract](contracts/agent-tools.md) | 六個唯讀工具、授權與輸出語意 |
| [Interaction Contract](contracts/interactions.md) | Discord／LINE、飲水確認、食物與多人切換 |
| [Experiments](experiments/README.md) | E1–E5 Ground Truth 與驗證計畫 |
| [Future Work](docs/FUTURE_WORK.md) | Apple Health、InBody、Personal Wellness Score |

## Repository Structure

```text
hardware/              Raspberry Pi sensor, calibration, FSM [A]
backend/               FastAPI and Analytics [B]
database/              PostgreSQL migrations and food data mapping [B]
agent/                 Tool schema, domain knowledge, E5 tests [B]
integrations/n8n/       Workflow exports [C]
integrations/discord/   Discord Bot [C]
integrations/line/      LINE API integration [C, planned]
frontend/              Dashboard [C, planned]
contracts/             Cross-team interface drafts [A+B+C]
experiments/           E1–E5 reproducible evaluation
docs/                  Planning, collaboration, future research
```

## Getting Started（現階段）

1. 先讀 [開發計畫](docs/DEVELOPMENT_PLAN.md)，確認各自的 Phase 1。
2. 先 review [三份 Contracts](contracts/)，決定 JSON Schema／認證／Session／錯誤格式，再實作。
3. 使用各目錄 README 開發獨立模組與 Mock Data，不要等待所有硬體到齊。
4. 每個功能建立 Feature Branch 與 PR，依 [協作規範](docs/CONTRIBUTING.md) 合併。
5. 實際 Installation、How to Run、Demo 指令在模組可運作、驗證後補齊；**目前不宣稱專案可一鍵執行**。

## Evaluation & Final Handover

E1 重量精度、E2 事件偵測、E3 三人歸屬、E4 手動 vs 半自動效率、E5 至少 30 個 Agent 測試案例。完整交付需有可執行程式碼、資料來源、重現流程、真實結果、超過 20 頁簡報、超過 10 分鐘影片。

## Safety & Scope

禁止將 `.env`、私鑰、Bot Token、Supabase service-role key、真實健康紀錄與含機密的 n8n Workflow 匯出提交 GitHub。最小化收集個人資料，查詢授權由 FastAPI 強制執行。

Apple Health、InBody、睡眠／身體組成趨勢、Personal Wellness Score 和食物影像辨識列為 **Future Work**，不增加當前 MVP 的實作承諾。
