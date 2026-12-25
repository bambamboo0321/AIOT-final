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
  WS["水杯秤（HX711）"] --> PI["Raspberry Pi 4<br/>sensor workers"]
  FS["食物秤（HX711）"] --> PI
  PI --> API["FastAPI"]
  API <--> DB[("Supabase PostgreSQL")]
  WEB["Web App<br/>（Discord 登入）"] <--> API
  DC["Discord Bot"] <--> API
  WEB --> N8N["n8n AI 助理<br/>（Groq LLM）"]
  DC --> N8N
  N8N -->|唯讀工具，身分由流程固定| API
```

- **換人**：兩台秤共用一份「目前使用者＋版本號」；量測中換人會暫停，換回後記給原主人。
- **本人確認**：重量下降只是候選事件，本人在 Web App 或 Discord 確認後才寫入。
- **AI 助理**：只有一個唯讀工具，不直接連資料庫；查誰由流程決定，LLM 無法改。

## Repository Structure

```text
hardware/               感測器驅動、校正、食物秤 live（smartintake_hw）與水杯秤 worker（water_worker）
backend/api/            FastAPI：飲水、換人（H4）、食物記錄與照片辨識、Web App API
database/               PostgreSQL migrations、營養資料匯入腳本與測試
frontend/web/           Web App（React + Vite）：今日、飲食、我的
integrations/discord/   Discord Bot（確認、換人指令、通知）
integrations/n8n/       AI 助理 workflow 說明
contracts/              模組之間的介面規格（感測事件、換人、食物、Agent 工具）
experiments/            E1–E5 與照片辨識的資料、腳本和結果
deploy/                 Pi 上的 systemd 與 nginx 設定
docs/                   報告（論文、講稿、Demo 流程）、設計稿、計畫與組員進度
```

## Documentation

| 文件 | 內容 |
|---|---|
| [H3 報告](docs/report/h3.md)、[H4 報告](docs/report/h4.md) | 食物秤與雙秤換人的實作、決定與實測 |
| [contracts/](contracts/) | 感測事件、換人、食物、Agent 工具等介面規格 |
| [experiments/](experiments/README.md) | 各實驗的真值、步驟與結果 |
| [deploy/](deploy/) | Pi 與 Web App 的部署設定 |
| [docs/report/](docs/report/) | 論文、講稿、Demo 流程 |
| [DESIGN.md](DESIGN.md) | 原始設計文件（部分內容為規劃階段，與實作不同處以各報告為準） |

## Running Tests

```bash
# 硬體（不需安裝套件，不碰 GPIO）
cd hardware && python3 -m unittest discover -s tests
cd hardware && python3 -m unittest discover -s water_worker/tests -t .

# 後端與資料庫（需要 .venv 與臨時 PostgreSQL，不連正式庫）
.venv/bin/python -m pytest -v backend/api/tests
.venv/bin/python -m pytest -v database/tests
```

## Safety & Scope

禁止將 `.env`、私鑰、Bot Token、Supabase service-role key、Groq 金鑰、真實健康紀錄與含機密的 n8n Workflow 匯出提交 GitHub。最小化收集個人資料，查詢授權由 FastAPI 強制執行。

未完成與未來工作：三人同時在場的實機輪換、E4 記錄效率、AI 助理查詢飲食紀錄、LINE 與 Apple Health 串接。
