# Database — 成員 B

PostgreSQL Schema、版本化 migrations、食品資料來源映射、測試 seed（不得含真實個資）。

候選實體：Users、Devices、Sessions、Sensor Events、Hydration Records、Food Catalog、Food Records、Nutrition Sources。正式欄位與 constraints 待 Schema PR 決定。

H4 已提交審查用 [migration](migrations/20261216_h4_sessions.sql) 與 [欄位對應、最小權限及切回流程](h4-fields.md)。僅完成本機測試，未套用正式庫。
