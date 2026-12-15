# Sensor Event Contract (Draft v0.1)

**Owner**：A + B。**狀態**：提案／尚未實作驗證；欄位修改需跨組 PR review。

## Trust Boundary

Raspberry Pi Sensor Worker 偵測物理事件，FastAPI 驗證裝置、時間戳、事件冪等性與 active session。不得依重量差直接認定真實飲水。後端不應無條件相信裝置提供的 user_id 或 session_version。

## Suggested Endpoint

`POST /api/v1/sensor/events`（草案，非已部署 URL）。需要裝置認證；同一 `event_id` 重送必須冪等。

```json
{
  "event_id": "evt_example_001",
  "device_id": "water_scale_01",
  "session_id": "session_example",
  "session_version": 4,
  "observed_at": "2026-11-18T11:00:00+08:00",
  "event_type": "drink_candidate",
  "weight_before_g": 500.2,
  "weight_after_g": 380.1,
  "delta_g": 120.1,
  "classification": "normal_candidate",
  "sensor_quality": "stable"
}
```

> 此例為假資料，只描述候選事件，**不是已證實 120.1 mL 飲水**。

## Required Agreements

- `event_id` 唯一、可安全重試；`device_id` 與裝置註冊資訊匹配。
- 使用 ISO 8601 含時區的時間戳；資料庫可標準化為 UTC。
- weight 單位一律 g；`delta_g = before - after`，且需處理負值和不可靠狀態。
- 設備共用 active session；事件在「開始時」綁定 session/version，切換後不得重歸屬。
- 成功接收回應 event_id、status、server timestamp；衝突、無權限、資料驗證失敗要有可機器處理的錯誤碼。
- Sensor Worker 斷線可存 SQLite 佇列，重送不得造成重複紀錄。
- 飲水確認／撤銷後應保留事件／最終紀錄間的來源關聯。

## Next Action

H4 的事件開始快照、共用 session/version、重送與暫停恢復詳見 [H4 Session 草案](h4-session.md)。依 pi 的 D2、D4 更新，D3 仍待 pi-an 決定，尚未部署。

A/B 共同確認 JSON Schema、事件狀態列舉、HTTP 錯誤碼、Session 鎖定時點及對應自動測試，再開始真實 API 實作。
