-- 2026-12-17 H3：飲食紀錄 food_records、AI 估算快取 food_ai_estimates、容器參考重量 food_container_types
-- 依 contracts/food.md v0.2 第 4–7 節（PR #15 已合併；F5 吃後截止 04:00 經 pi 同意）。
-- 狀態：審查用，尚未在 smartintake-dev 執行。依規則 PR 審過後才執行。
-- 原則（與 food_catalog 相同）：
--   - 前端不直接讀寫：RLS 開啟、不建 policy，anon／authenticated／PUBLIC 無任何權限。
--   - 後端（service_role）只給需要的權限，不給 DELETE（取消紀錄是 status = 'cancelled'）。
--   - 先 REVOKE ALL 再 GRANT，蓋掉 Supabase 預設權限自動帶入的 TRUNCATE／REFERENCES／TRIGGER／MAINTAIN。
-- 不含：寫入用的 RPC（food.md 第 7 節「寫入以 RPC 在單一交易完成」），與記錄 API 一起在之後的 PR 提出。

BEGIN;
SET LOCAL lock_timeout = '3s';

-- ------------------------------------------------------------------ 容器參考重量
-- 數值來自 pi-an 實測（food.md F8），量到之前不建資料。
CREATE TABLE public.food_container_types (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL UNIQUE CHECK (length(btrim(name)) BETWEEN 1 AND 30),
    ref_weight_g  numeric(7,1) NOT NULL CHECK (ref_weight_g > 0 AND ref_weight_g <= 5000),
    source        text NOT NULL CHECK (length(btrim(source)) > 0),  -- 例「pi-an 實測 3 個，2026-12-18」
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ AI 估算快取
-- 主鍵 = nutrition_estimate.estimate_per_100g 的快取鍵 f"{PROMPT_VERSION}:{model}:{name}"。只新增，不覆寫。
CREATE TABLE public.food_ai_estimates (
    cache_key        text PRIMARY KEY CHECK (cache_key = prompt_version || ':' || model || ':' || name),
    name             text NOT NULL CHECK (length(name) BETWEEN 1 AND 50),  -- normalize_name 之後的名稱
    per_100g         jsonb NOT NULL CHECK (
                         jsonb_typeof(per_100g) = 'object'
                         AND per_100g ?& ARRAY['energy_kcal', 'protein_g', 'fat_g', 'carbohydrate_g']),
    confidence       text NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
    model            text NOT NULL,
    prompt_version   text NOT NULL,
    response_sha256  text NOT NULL CHECK (response_sha256 ~ '^[0-9a-f]{64}$'),
    estimated_at     timestamptz NOT NULL,
    created_by       uuid REFERENCES public.app_users(id),
    created_at       timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ 飲食紀錄
CREATE TABLE public.food_records (
    id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                uuid NOT NULL REFERENCES public.app_users(id),
    -- 食物秤在 devices 的那一列。正式庫目前若沒有 food_scale_01 的列，需先由 pi 建立；之前允許 NULL。
    device_id              uuid REFERENCES public.devices(id),
    session_id             uuid NOT NULL,                -- 吃前擷取時的 H4 綁定快照，之後不變
    session_version        bigint NOT NULL CHECK (session_version > 0),
    after_session_id       uuid,
    after_session_version  bigint CHECK (after_session_version > 0),
    status                 text NOT NULL DEFAULT 'open'
                           CHECK (status IN ('open', 'complete', 'incomplete', 'cancelled')),
    local_date             date NOT NULL,                -- 吃前記錄的 Asia/Taipei 日期
    deadline_at            timestamptz NOT NULL,         -- local_date 隔天 04:00 Asia/Taipei（food.md 第 5 節）

    before_g               numeric(8,1) NOT NULL CHECK (before_g > 0 AND before_g <= 20000),  -- 含容器
    before_at              timestamptz NOT NULL,
    after_g                numeric(8,1) CHECK (after_g > 0 AND after_g <= before_g),          -- 含容器
    after_at               timestamptz CHECK (after_at >= before_at),
    eaten_g                numeric(8,1) CHECK (eaten_g >= 0 AND eaten_g <= 20000),
    eaten_basis            text CHECK (eaten_basis IN
                               ('scale', 'container_type', 'container_weight', 'ignore_container', 'manual')),
    container_type_id      uuid REFERENCES public.food_container_types(id),
    container_weight_g     numeric(7,1) CHECK (container_weight_g > 0),

    food_name              text CHECK (length(btrim(food_name)) BETWEEN 1 AND 50),
    nutrition_source       text CHECK (nutrition_source IN ('database', 'ai_estimate', 'manual')),
    food_id                uuid REFERENCES public.food_catalog(id),
    ai_estimate_key        text REFERENCES public.food_ai_estimates(cache_key),
    per100_kcal            numeric CHECK (per100_kcal >= 0),       -- 顯示用：修正熱量（沒有時用熱量）
    per100_kcal_raw        numeric CHECK (per100_kcal_raw >= 0),   -- 熱量
    per100_protein_g       numeric CHECK (per100_protein_g >= 0),
    per100_fat_g           numeric CHECK (per100_fat_g >= 0),
    per100_carb_g          numeric CHECK (per100_carb_g >= 0),
    kcal                   numeric(8,1) CHECK (kcal >= 0),         -- eaten_g × per100 / 100
    kcal_raw               numeric(8,1) CHECK (kcal_raw >= 0),
    protein_g              numeric(8,1) CHECK (protein_g >= 0),
    fat_g                  numeric(8,1) CHECK (fat_g >= 0),
    carb_g                 numeric(8,1) CHECK (carb_g >= 0),

    before_request_id      uuid NOT NULL UNIQUE,         -- 冪等（food.md 第 4 節 request_id）
    after_request_id       uuid UNIQUE,
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now(),

    -- 吃後重量與它的時間、快照一起出現
    CONSTRAINT food_records_after_together CHECK (
        (after_g IS NULL) = (after_at IS NULL)
        AND (after_g IS NULL) = (after_session_id IS NULL)
        AND (after_g IS NULL) = (after_session_version IS NULL)),
    -- 完成的紀錄一定有吃掉的量與依據；未完成的沒有
    CONSTRAINT food_records_complete_has_amount CHECK (
        CASE status
            WHEN 'complete' THEN eaten_g IS NOT NULL AND eaten_basis IS NOT NULL
            WHEN 'cancelled' THEN true
            ELSE eaten_g IS NULL AND eaten_basis IS NULL AND after_g IS NULL
        END),
    -- 吃掉的量依據要和來源欄位一致（food.md 4.2、4.5）
    CONSTRAINT food_records_basis_fields CHECK (
        eaten_basis IS NULL
        OR (eaten_basis = 'scale'            AND after_g IS NOT NULL AND eaten_g = before_g - after_g
                                             AND container_type_id IS NULL AND container_weight_g IS NULL)
        OR (eaten_basis = 'container_type'   AND after_g IS NULL AND container_type_id IS NOT NULL
                                             AND container_weight_g IS NOT NULL
                                             AND eaten_g = before_g - container_weight_g)
        OR (eaten_basis = 'container_weight' AND after_g IS NULL AND container_type_id IS NULL
                                             AND container_weight_g IS NOT NULL
                                             AND eaten_g = before_g - container_weight_g)
        OR (eaten_basis = 'ignore_container' AND after_g IS NULL AND container_type_id IS NULL
                                             AND container_weight_g IS NULL AND eaten_g = before_g)
        OR (eaten_basis = 'manual'           AND after_g IS NULL AND container_type_id IS NULL
                                             AND container_weight_g IS NULL)),
    -- 標記食物：名稱與來源一起出現；資料庫來源要有 food_id；AI 估算來源要有 ai_estimate_key
    CONSTRAINT food_records_tag_fields CHECK (
        (food_name IS NULL) = (nutrition_source IS NULL)
        AND (nutrition_source IS DISTINCT FROM 'database' OR (food_id IS NOT NULL AND ai_estimate_key IS NULL))
        AND (nutrition_source IS DISTINCT FROM 'ai_estimate' OR (ai_estimate_key IS NOT NULL AND food_id IS NULL))
        AND (nutrition_source IS NOT NULL OR (food_id IS NULL AND ai_estimate_key IS NULL
             AND per100_kcal IS NULL AND per100_kcal_raw IS NULL AND per100_protein_g IS NULL
             AND per100_fat_g IS NULL AND per100_carb_g IS NULL))),
    -- 營養只在「已標記且有吃掉的量」時才有值（food.md 4.6：只算已標記且有 eaten_g 的紀錄）
    CONSTRAINT food_records_nutrients_need_amount CHECK (
        (eaten_g IS NOT NULL AND nutrition_source IS NOT NULL)
        OR (kcal IS NULL AND kcal_raw IS NULL AND protein_g IS NULL AND fat_g IS NULL AND carb_g IS NULL)),
    CONSTRAINT food_records_deadline_after_before CHECK (deadline_at > before_at)
);

CREATE INDEX food_records_user_date_idx ON public.food_records (user_id, local_date);
CREATE INDEX food_records_open_deadline_idx ON public.food_records (deadline_at) WHERE status = 'open';

-- ------------------------------------------------------------------ 權限
ALTER TABLE public.food_container_types ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.food_ai_estimates    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.food_records         ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.food_container_types, public.food_ai_estimates, public.food_records
    FROM PUBLIC, anon, authenticated, service_role;

GRANT SELECT                 ON public.food_container_types TO service_role;  -- 資料由 migration 寫入
GRANT SELECT, INSERT         ON public.food_ai_estimates    TO service_role;  -- 只新增，不覆寫
GRANT SELECT, INSERT, UPDATE ON public.food_records         TO service_role;  -- 不給 DELETE

COMMIT;

-- 驗證（唯讀）：
-- SELECT relname, relrowsecurity, relacl::text FROM pg_class
-- WHERE relnamespace = 'public'::regnamespace
--   AND relname IN ('food_container_types', 'food_ai_estimates', 'food_records');
-- 預期：relrowsecurity = true；relacl 只有 postgres 與
--   service_role=r（container_types）、service_role=ar（ai_estimates）、service_role=arw（records）。
--
-- 回復（表內還沒有資料時）：
-- DROP TABLE public.food_records, public.food_ai_estimates, public.food_container_types;
