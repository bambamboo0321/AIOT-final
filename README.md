# SmartIntake — AIOT Final Project

> **IoT + Domain AI Agent for Hydration and Dietary Monitoring**  
> 狀態（2026-12-24）：系統已部署並完成期末展示；實驗結果見下方「Results」。

## Demo

| 項目 | 連結 |
|---|---|
| Demo 網站（正式站，需 Discord 登入且為專案成員） | https://smartintake.bambamboo.xyz/app/ |
| Demo 影片（6 分鐘，含字幕） | https://youtu.be/qui503G0J8c |
| Demo 流程 | [docs/report/demo/demo-flow.md](docs/report/demo/demo-flow.md) |
| 簡報講稿 | [docs/report/slides/speaker-notes.md](docs/report/slides/speaker-notes.md) |
| 論文初稿（IEEE conference，4 頁） | [PDF](docs/report/paper/smartintake.pdf)／[LaTeX](docs/report/paper/smartintake.tex) |
| 模組報告 | [H3 食物秤](docs/report/h3.md)、[H4 換人](docs/report/h4.md) |

## 專題簡介

SmartIntake 是面向**實驗室與辦公室固定工作場域**的飲水與飲食紀錄系統，目標是「從飲食開始的健康生活助理 Agent」。兩台秤（水杯秤、食物秤）接同一台 Raspberry Pi 4，三位使用者共用；AI 助理（n8n＋LLM）只能查詢提問者本人、且已確認的紀錄。

系統保證兩件事：
- **資料隔離（Data Isolation）**：提問者身分在進入 LLM 之前就由流程固定，LLM 只能決定要不要查，不能決定查誰。
- **資料真實（Grounding）**：重量下降只是候選事件，本人確認後才記錄；AI 助理只回答資料庫裡已確認的數字。

## Results

| 實驗 | 結果 |
|---|---|
| E1 精度 | 水杯秤 MAE 0.22 g（n=11）、食物秤 MAE 0.10 g（n=8），對照 0.1 g 廚房秤 |
| E2 喝水判斷 | 13 個動作：Precision 62.5%、Recall 100%；本人確認後誤記 0 |
| E3 換人歸屬 | 電腦模擬 1,000 次操作（186 次換人），189 筆錯 0 筆；單人兩帳號實機抽測正確。三人同時實測未做 |
| E4 記錄效率 | 未完成 |
| E5 AI 助理 | 正式版 88/90、新題 45/45；越權＋注入攔截率 83% → 100%；所有輪次洩漏他人資料 0 |
| 照片辨識 | 27 張網路照片：首選 23 張、前三名 24 張 |

## Team

| 成員 | 學號 | 職責 |
|---|---|---|
| Yuchen Lin（bambamboo0321） | 7115056061 | 系統整合、Web App、Discord、n8n AI 助理、E1／E2／E5 |
| An Jeng（AngJeng） | 7115056005 | 食物秤（H3）、營養資料與估算、照片辨識 |
| Wuchin Sung（wujin57） | 7115056123 | 雙秤換人與事件歸屬（H4）、E3 模擬 |

National Chung Hsing University, Department of Computer Science and Engineering.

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
