# Agent Tool Contract (Draft v0.1)

**Owner**：B + C。**狀態**：草案，不代表 API 已上線。

## Architecture

Discord／LINE 驗證後，Bot／服務端將可信的使用者上下文傳給 n8n；n8n Agent 選工具，FastAPI 驗證服務身分與最終使用者權限、決定實際 user_id，執行確定性計算，再回傳資料和來源。**模型產生的 user_id 不可用於授權**。

## Initial Read-only Tool Inventory

| Tool | 語意 | 重要輸出 |
|---|---|---|
| `get_daily_hydration` | 指定日期的飲水紀錄 | 總量、目標、來源、是否完整 |
| `get_hydration_history` | 日期區間內飲水資料 | 每日數值、缺失日、趨勢 |
| `get_food_history` | 食物事件歷史 | 食物、份量依據、來源 |
| `get_nutrition_summary` | 日期區間內營養統計 | 熱量、蛋白質等，缺失標記 |
| `get_goal_progress` | 目標與差距 | 目標、已紀錄、尚差 |
| `get_record_sources` | 查詢原始紀錄依據 | 感測／人工、食物資料來源、修正記錄 |

## Suggested Internal Request

```json
{
  "tool_name": "get_hydration_history",
  "arguments": {
    "start_date": "2026-11-15",
    "end_date": "2026-11-18"
  },
  "request_id": "req_example_001"
}
```

可信使用者身分透過**服務端驗證上下文**取得，不應讓 LLM 填入任意 user_id；範例並非完整認證格式。

## Suggested Tool Result Contract

```json
{
  "status": "ok",
  "tool_name": "get_hydration_history",
  "timezone": "Asia/Taipei",
  "data": {
    "daily_records": [],
    "missing_dates": ["2026-11-16"]
  },
  "sources": [],
  "warnings": ["missing_data"]
}
```

標準化缺失 vs 0 值，至少區分 `ok`、`no_data`、`forbidden`、`invalid_request`、`upstream_error`；避免洩漏系統內部資訊。結果應可追溯 source record，不依賴 LLM 手算營養數值。

## Evaluation

E5 至少 30 個案例：單日、跨日、營養、複合查詢、缺失／矛盾、越權／安全。驗證工具選擇、數值、來源與授權。重複呼叫需量測可靠性。

## Next Action

B/C 確認各工具的正式參數、schema、權限與測試案例；由 FastAPI OpenAPI 規格作為實作真實來源，n8n Workflow 依版本對應。
