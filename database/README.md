# Database — 成員 B

PostgreSQL Schema、版本化 migrations、食品資料來源映射、測試 seed（不得含真實個資）。

候選實體：Users、Devices、Sessions、Sensor Events、Hydration Records、Food Catalog、Food Records、Nutrition Sources。正式欄位與 constraints 待 Schema PR 決定。

H4 已提交審查用 [migration](migrations/20261216_h4_sessions.sql) 與 [欄位對應、最小權限及切回流程](h4-fields.md)。僅完成本機測試，未套用正式庫。

## 食品資料庫 `food_catalog`（H3，草案）

- Migration：`migrations/20261216_food_catalog.sql`（2026-12-16 經 `pi` 同意已在 `smartintake-dev` 建立，同日以 `import_tfnd.py --apply` 匯入 2,213 筆，其中 90 筆帶 quality_flags）。欄位對應 `contracts/food.md` 第 6 節。
- 來源：衛福部食藥署「食品營養成分資料集」（[data.gov.tw/dataset/8543](https://data.gov.tw/dataset/8543)，政府資料開放授權條款第 1 版）。原始檔不放進 repo。
- 匯入：`scripts/import_tfnd.py`。預設只做 dry run，把結果寫到 `--out-dir`；加 `--apply` 才會以 upsert 寫入（不刪除）。

```bash
curl -L -o /tmp/20_2.csv.zip https://data.fda.gov.tw/data/opendata/export/20/csv
python3 database/scripts/import_tfnd.py /tmp/20_2.csv.zip --out-dir /tmp/tfnd
python3 -m unittest discover -s database/scripts -p 'test_*.py'
```

- 空值保持 NULL，不補 0；有疑點的資料不修改、不丟棄，寫在 `quality_flags`（例：`missing_fat_g_per_100g`、`macro_sum_over_102`、`kcal_atwater_mismatch`）。檢查門檻為 Illustrative。
- 待確認：顯示「熱量」還是「修正熱量」；`每單位重` 是否適合當參考份量（來源沒有份量名稱）。
