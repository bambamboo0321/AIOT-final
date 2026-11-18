# SmartIntake — 三人開發計畫

> 狀態：規劃中；請以 GitHub Issues／PR 更新進度。所有勾選項目初始為未驗收，**不代表尚未有人私下實作**。

## 專題目標與 MVP

固定實驗室／辦公室，兩組 Load Cell + HX711 分別量飲水及食物重量。透過 Raspberry Pi、FastAPI、Supabase、Discord、n8n Tool-Grounded Agent 建立低負擔、可修正及可追溯的飲水與營養紀錄。LINE、Dashboard 是成員 C 規劃的整合項目，但應以單一可完整操作的通訊平台優先完成 MVP。

## 成員分工

| 成員 | Owner | 交付 | 相關實驗 |
|---|---|---|---|
| A｜IoT 硬體與感測 | `hardware/`，Sensor Event | HX711 讀取、校正、穩定重量、拿起／放回 FSM、事件 API | E1、E2 |
| B｜資料分析與 Agent | `database/`、`backend/`、`agent/` | DB Schema、食物來源、營養換算、FastAPI 工具、Domain Knowledge、Agent 測試集 | E5 |
| C｜介面與整合 | `integrations/`、`frontend/` | n8n Workflow、Discord／LINE、使用者互動、Dashboard、整合測試 | E3、E4 |
| 全員 | `contracts/`、`DESIGN.md` | 接口審查、驗收、技術論證、Final Handover | E1–E5 |

## Phase 1 — 環境盤點與介面（**優先**）

- [ ] A：確認 Raspberry Pi SSH／Wi-Fi、OS、Python、GPIO、HX711 裝置狀態，不破壞原 n8n 資料。
- [ ] B：定義 Users、Devices、Sessions、Weight Events、Hydration Records、Food Records、Food Catalog、Nutrition Sources 的 Schema 草案。
- [ ] C：盤點既有 n8n 部署（版本、持久化、HTTPS、反向代理、Webhook、備份），建立隔離測試 Workflow。
- [ ] A + B：審查 `contracts/sensor-event.md`，約定 Event ID、時間戳、裝置認證、錯誤格式與冪等。
- [ ] B + C：審查 `contracts/agent-tools.md`，先確定一個可用的唯讀工具。
- [ ] A + B + C：審查 `contracts/interactions.md`，確定身分、切換、確認與衝突。
- [ ] 建立無個資的 Mock Data，三方可互不等待測試。

**驗收**：三份 Contract 通過相關成員 review；Mock 事件能送到 Mock API；n8n 測試 Webhook 能回傳 JSON。

## Phase 2 — 核心模組平行實作

### A：Sensor Worker
- [ ] A1：兩組 HX711 原始值讀取，區分水／食物裝置。
- [ ] A2：Tare 與多點校正、漂移／穩定時間測試。
- [ ] A3：穩定重量判斷、拿起與放回 FSM。
- [ ] A4：候選事件、異常事件、原始資料保留與本機 SQLite 緩衝。
- [ ] A5：帶裝置身分與 Event ID 傳送 FastAPI，測試失敗重試與冪等。
- [ ] A6：E1、E2 測試腳本／Ground Truth／結果紀錄。

### B：Backend / Analytics / Agent Tools
- [ ] B1：Supabase PostgreSQL Schema 與 migrations。
- [ ] B2：事件接收、Session 版本核驗、資料歸屬與去重。
- [ ] B3：台灣食品資料／USDA 來源對應、淨重與參考份量計算。
- [ ] B4：飲水與營養歷史統計、缺失資料標記、來源追溯。
- [ ] B5：六個唯讀 Agent Tool API，加入授權與測試。
- [ ] B6：Domain Knowledge、Prompt、至少 30 項 E5 Ground Truth。

### C：Integrations / UI
- [ ] C1：n8n Webhook → FastAPI Mock Tool → JSON 回應。
- [ ] C2：n8n AI Agent Tool Calling，區分工具錯誤與無資料。
- [ ] C3：Discord Bot 完成查詢及飲水確認／撤銷 MVP 流程。
- [ ] C4：食物選擇、Tare、測量、確認互動。
- [ ] C5：三人 Session 切換及測試；LINE 接入視時程。
- [ ] C6：Dashboard 顯示有來源的日報與歷史趨勢，視時程安排。

**驗收**：每個模組有 README/運行方式、Mock 測試、至少基本自動化測試，API 與 Contract 一致。

## Phase 3 — End-to-End Integration

- [ ] 兩台秤 → Sensor Worker → FastAPI → PostgreSQL。
- [ ] 飲水候選事件 → Bot 確認／撤銷 → 最終紀錄。
- [ ] 食物選擇 → Tare → 淨重／估算 → 營養計算 → 確認。
- [ ] Discord Query → n8n Agent → FastAPI 六工具 → 回覆與資料來源。
- [ ] 三人 × 兩台秤切換不混淆資料，查詢時依發問者身分隔離。
- [ ] 重新啟動、網路中斷、重送、重複 Webhook 與失敗復原測試。

**驗收**：三人能使用同一套系統各自查詢；至少一條真實飲水與一條真實食物紀錄流程成功。

## Phase 4 — Experiments & Final Handover

- [ ] E1：MAE、RMSE、最大絕對誤差／漂移。
- [ ] E2：重量差 vs FSM vs FSM+人工確認；Precision／Recall／F1 與操作負擔。
- [ ] E3：三位測試者，兩台秤切換成功率／錯誤歸屬。
- [ ] E4：手動 vs 半自動；時間／次數／漏記／完成率（順序平衡）。
- [ ] E5：至少 30 個 Agent 案例，工具、數值、來源、越權、安全。
- [ ] README：Installation／How to Run／Demo，確實重現。
- [ ] DESIGN.md：Implementation Mapping、Results、Limitations。
- [ ] Proposal / Related Work / References 與真實資料來源。
- [ ] >20 頁 Final PPT，>10 分鐘 YouTube 簡報＋Demo。

## 里程碑與協作

每項工作用 Issue 記錄 Owner、依賴、驗收條件；修改發 PR，跨介面改動必須同步 Contract 並請受影響者 review。不要將工作進度只留在 LINE／Discord 訊息中。詳見 [貢獻規範](CONTRIBUTING.md)。

## Future Work（非當前任務）

Apple Health 匯入、InBody、睡眠／活動資料、多來源 Wellness Score、影像食物分析。詳見 [FUTURE_WORK.md](FUTURE_WORK.md)。
