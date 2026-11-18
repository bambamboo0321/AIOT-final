# Domain AI Agent — 成員 B（與 C 協作）

負責 Tool Schema、Prompt、飲水與營養領域知識、固定測試集及 E5 評估；n8n 工作流程放在 [integrations/n8n](../integrations/n8n/)。

- 六項初期工具均唯讀；由 FastAPI 實施授權、計算及資料查詢。
- 缺失資料不可當作 0；LLM 不得編造營養數值。
- E5 至少 30 題，包含越權、缺漏、來源與數值一致性。

**狀態：尚未提交 Agent 程式與 Prompt。**
