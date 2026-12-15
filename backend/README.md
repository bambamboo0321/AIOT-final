# Backend — 成員 B

FastAPI 服務、裝置驗證、使用者授權、感測事件接收、飲水／食物計算、Agent 唯讀工具。

- 接口以 [Sensor Event Contract](../contracts/sensor-event.md) 與 [Agent Tool Contract](../contracts/agent-tools.md) 為基準。
- 必須由後端確定使用者身分，不信任 LLM／裝置任意傳入的 user_id。
- 所有數值、來源、缺失資料應有明確語意與測試。

**狀態：** 現行 FastAPI 程式已同步到 [`api/`](api/README.md)（2026-12-14，來自 Pi）。
