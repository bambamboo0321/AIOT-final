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

## 飲食紀錄 `food_records`、`food_ai_estimates`、`food_container_types`（H3，審查中）

- Migration：`migrations/20261217_food_records.sql`，依 [`contracts/food.md`](../contracts/food.md) 第 4–7 節。**尚未在正式庫執行**，PR 審過後才執行。
- 約束對應 food.md 的規則：吃後 ≤ 吃前；`complete` 一定有 `eaten_g` 與 `eaten_basis`；`eaten_g` 要和依據一致（例：`scale` → 吃前 − 吃後）；標記名稱與來源一起出現；營養只在已標記且有吃掉的量時才有值；`before_request_id`／`after_request_id` 唯一（冪等）。
- 權限：RLS 開啟、前端角色無權限；`service_role` 在 `food_records` 只有 SELECT／INSERT／UPDATE（取消紀錄用 `status = 'cancelled'`，不刪除），`food_ai_estimates` 只有 SELECT／INSERT，`food_container_types` 只有 SELECT。
- 寫入用的 RPC 與記錄 API 一起在之後的 PR 提出。
- 測試（臨時 PostgreSQL，不連正式庫；依賴見 `experiments/h4_v2/README.md`）：

```bash
.venv/bin/python -m pytest -v database/tests
```
