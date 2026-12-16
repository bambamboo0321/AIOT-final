-- 2026-12-16 H3：食品資料庫 food_catalog
-- 已於 2026-12-16 經 pi 同意，在 smartintake-dev 的 SQL Editor 執行（pi-an）。
-- 驗證：22 欄、RLS 開啟、0 筆；anon／authenticated 無權限。Supabase 預設權限另外帶入
--       service_role 的 REFERENCES、TRIGGER、TRUNCATE，經 pi 同意以最後一行收回；
--       收回後 service_role 只剩 SELECT、INSERT、UPDATE。
-- 來源：衛生福利部食品藥物管理署「食品營養成分資料集」（政府資料開放平臺 dataset 8543），
--       政府資料開放授權條款第 1 版。匯入腳本：database/scripts/import_tfnd.py
-- 欄位對應 contracts/food.md 第 6 節。數值一律「每 100 g 可食部分」，來源沒有的值保持 NULL，不補 0。
-- 原則：後端（service_role）只開需要的權限；前端與 anon 不直接讀寫。

CREATE TABLE IF NOT EXISTS public.food_catalog (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source                  text NOT NULL,                 -- 'tfnd'：台灣食品成分資料庫
    source_code             text NOT NULL,                 -- 整合編號，例 A0550601
    source_version          text NOT NULL,                 -- 匯入的資料版本（檔名＋檔案日期）
    name_zh                 text NOT NULL,                 -- 樣品名稱
    common_names            text,                          -- 俗名（逗號分隔，供搜尋）
    name_en                 text,
    category                text,                          -- 食品分類，例「穀物類」
    is_average              boolean NOT NULL DEFAULT false,-- 資料類別＝樣品平均值
    description             text,                          -- 內容物描述
    kcal_per_100g           numeric,                       -- 熱量
    kcal_adjusted_per_100g  numeric,                       -- 修正熱量（兩者用哪一個顯示，待確認）
    protein_g_per_100g      numeric,                       -- 粗蛋白
    fat_g_per_100g          numeric,                       -- 粗脂肪
    carb_g_per_100g         numeric,                       -- 總碳水化合物
    fiber_g_per_100g        numeric,                       -- 膳食纖維
    sodium_mg_per_100g      numeric,                       -- 鈉
    reference_serving_g     numeric,                       -- 每單位重；來源為 0 時存 NULL
    reference_serving_label text,
    refuse_pct              numeric,                       -- 廢棄率（%）
    quality_flags           text[] NOT NULL DEFAULT ARRAY[]::text[],  -- 匯入檢查發現的疑點，例 macro_sum_over_102
    imported_at             timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT food_catalog_source_code_key UNIQUE (source, source_code),
    CONSTRAINT food_catalog_nonnegative CHECK (
        coalesce(kcal_per_100g, 0) >= 0 AND coalesce(kcal_adjusted_per_100g, 0) >= 0
        AND coalesce(protein_g_per_100g, 0) >= 0 AND coalesce(fat_g_per_100g, 0) >= 0
        AND coalesce(carb_g_per_100g, 0) >= 0 AND coalesce(fiber_g_per_100g, 0) >= 0
        AND coalesce(sodium_mg_per_100g, 0) >= 0
        AND (reference_serving_g IS NULL OR reference_serving_g > 0)
    )
);

CREATE INDEX IF NOT EXISTS food_catalog_category_idx ON public.food_catalog (category);

ALTER TABLE public.food_catalog ENABLE ROW LEVEL SECURITY;  -- 沒有 policy：只有 service_role 能存取

REVOKE ALL ON public.food_catalog FROM anon, authenticated;
-- 後端搜尋需要 SELECT；匯入腳本以 upsert 寫入需要 INSERT、UPDATE（不給 DELETE）
GRANT SELECT, INSERT, UPDATE ON public.food_catalog TO service_role;
-- Supabase 的預設權限會讓 service_role 多出 TRUNCATE（可一次清空整張表）等權限，收回：
REVOKE TRUNCATE, TRIGGER, REFERENCES ON public.food_catalog FROM service_role;
