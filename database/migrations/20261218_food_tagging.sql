-- 飲食紀錄第二階段 RPC：標記食物、取消標記、補記、AI 估算存檔（contracts/food.md 4.3–4.5）
-- 狀態：尚未在正式庫執行。先開 PR、審過再執行（lead 的規定）。
-- 依賴：20261217_food_records.sql、20261217_food_rpc.sql（衍生欄位 trigger 會在這些更新後重算營養）。
-- 全部 SECURITY INVOKER，只開給 service_role；回傳 {"error": CODE} 或 {"outcome", "record"}。
BEGIN;
SET LOCAL lock_timeout = '3s';

-- ------------------------------------------------------------------ 標記（4.3）
-- p_source：database（用 p_food_id，數值取自 food_catalog）／ai_estimate／manual（用 p_name 與每 100 g 數值）。
-- ai_estimate 與 manual 可帶 p_ai_key 供追溯。數值是否等於 AI 估算由 API 層判斷（它決定 p_source）。
CREATE FUNCTION public.food_tag(
    p_uid uuid, p_record_id uuid, p_source text, p_food_id uuid, p_ai_key text,
    p_name text, p_kcal numeric, p_protein_g numeric, p_fat_g numeric, p_carb_g numeric)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.food_records; c public.food_catalog; nm text;
BEGIN
    IF p_source IS NULL OR p_source NOT IN ('database', 'ai_estimate', 'manual') THEN
        RETURN '{"error":"INVALID_REQUEST"}';
    END IF;
    SELECT * INTO r FROM public.food_records WHERE id = p_record_id AND user_id = p_uid FOR UPDATE;
    IF NOT FOUND THEN RETURN '{"error":"NOT_FOUND"}'; END IF;
    IF r.status = 'cancelled' THEN RETURN '{"error":"INVALID_STATE"}'; END IF;

    IF p_source = 'database' THEN
        SELECT * INTO c FROM public.food_catalog WHERE id = p_food_id;
        IF NOT FOUND THEN RETURN '{"error":"FOOD_NOT_FOUND"}'; END IF;
        UPDATE public.food_records SET
            food_name = left(btrim(c.name_zh), 50), nutrition_source = 'database',
            food_id = c.id, ai_estimate_key = NULL,
            per100_kcal = coalesce(c.kcal_adjusted_per_100g, c.kcal_per_100g),
            per100_kcal_raw = c.kcal_per_100g,
            per100_protein_g = c.protein_g_per_100g, per100_fat_g = c.fat_g_per_100g,
            per100_carb_g = c.carb_g_per_100g
        WHERE id = r.id RETURNING * INTO r;
    ELSE
        nm := btrim(p_name);
        IF nm IS NULL OR length(nm) NOT BETWEEN 1 AND 50 OR p_food_id IS NOT NULL
           OR p_kcal IS NULL OR p_protein_g IS NULL OR p_fat_g IS NULL OR p_carb_g IS NULL
           OR least(p_kcal, p_protein_g, p_fat_g, p_carb_g) < 0
           OR (p_source = 'ai_estimate' AND p_ai_key IS NULL) THEN
            RETURN '{"error":"INVALID_REQUEST"}';
        END IF;
        IF p_ai_key IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM public.food_ai_estimates WHERE cache_key = p_ai_key) THEN
            RETURN '{"error":"FOOD_NOT_FOUND"}';
        END IF;
        UPDATE public.food_records SET
            food_name = nm, nutrition_source = p_source, food_id = NULL, ai_estimate_key = p_ai_key,
            per100_kcal = p_kcal, per100_kcal_raw = p_kcal,
            per100_protein_g = p_protein_g, per100_fat_g = p_fat_g, per100_carb_g = p_carb_g
        WHERE id = r.id RETURNING * INTO r;
    END IF;
    RETURN jsonb_build_object('outcome', 'tagged', 'record', to_jsonb(r));
END $$;

-- 取消標記（包括撤銷 AI 估算）。已經沒標記的再取消一次回原紀錄。
CREATE FUNCTION public.food_untag(p_uid uuid, p_record_id uuid)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.food_records;
BEGIN
    SELECT * INTO r FROM public.food_records WHERE id = p_record_id AND user_id = p_uid FOR UPDATE;
    IF NOT FOUND THEN RETURN '{"error":"NOT_FOUND"}'; END IF;
    IF r.status = 'cancelled' THEN RETURN '{"error":"INVALID_STATE"}'; END IF;
    UPDATE public.food_records SET
        food_name = NULL, nutrition_source = NULL, food_id = NULL, ai_estimate_key = NULL,
        per100_kcal = NULL, per100_kcal_raw = NULL, per100_protein_g = NULL,
        per100_fat_g = NULL, per100_carb_g = NULL
    WHERE id = r.id RETURNING * INTO r;
    RETURN jsonb_build_object('outcome', 'untagged', 'record', to_jsonb(r));
END $$;

-- ------------------------------------------------------------------ 補記（4.5）
-- 只限自己的 open／incomplete。request_id 存在 after_request_id（同一個冪等欄位）。
-- p_method：container_type（p_container_type_id）／container_weight（p_value）／
--           ignore_container／eaten_g（p_value）。
CREATE FUNCTION public.food_complete_manually(
    p_uid uuid, p_record_id uuid, p_request_id uuid, p_method text,
    p_container_type_id uuid, p_value numeric)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.food_records; w numeric(7,1); eaten numeric(8,1);
BEGIN
    SELECT * INTO r FROM public.food_records WHERE after_request_id = p_request_id;
    IF FOUND THEN
        IF r.id = p_record_id AND r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END IF;

    SELECT * INTO r FROM public.food_records WHERE id = p_record_id AND user_id = p_uid FOR UPDATE;
    IF NOT FOUND THEN RETURN '{"error":"NOT_FOUND"}'; END IF;
    IF r.status NOT IN ('open', 'incomplete') THEN RETURN '{"error":"INVALID_STATE"}'; END IF;

    IF p_method = 'container_type' THEN
        IF p_container_type_id IS NULL THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
        SELECT ref_weight_g INTO w FROM public.food_container_types WHERE id = p_container_type_id;
        IF NOT FOUND THEN RETURN '{"error":"FOOD_NOT_FOUND"}'; END IF;
        eaten := r.before_g - w;
    ELSIF p_method = 'container_weight' THEN
        IF p_value IS NULL OR p_value <= 0 OR p_value > 20000 THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
        w := round(p_value, 1);
        IF w <= 0 THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
        eaten := r.before_g - w;
    ELSIF p_method = 'ignore_container' THEN
        eaten := r.before_g;
    ELSIF p_method = 'eaten_g' THEN
        IF p_value IS NULL OR p_value < 0 OR p_value > 20000 THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
        eaten := round(p_value, 1);
    ELSE
        RETURN '{"error":"INVALID_REQUEST"}';
    END IF;
    IF eaten < 0 THEN RETURN '{"error":"NEGATIVE_AMOUNT"}'; END IF;

    BEGIN
        UPDATE public.food_records SET
            status = 'complete', eaten_g = eaten,
            eaten_basis = CASE p_method WHEN 'eaten_g' THEN 'manual' ELSE p_method END,
            container_type_id = CASE WHEN p_method = 'container_type' THEN p_container_type_id END,
            container_weight_g = CASE WHEN p_method IN ('container_type', 'container_weight') THEN w END,
            after_request_id = p_request_id
        WHERE id = r.id RETURNING * INTO r;
    EXCEPTION WHEN unique_violation THEN
        SELECT * INTO r FROM public.food_records WHERE after_request_id = p_request_id;
        IF r.id = p_record_id AND r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END;
    RETURN jsonb_build_object('outcome', 'completed', 'record', to_jsonb(r));
END $$;

-- ------------------------------------------------------------------ AI 估算存檔（4.4）
-- 只新增不覆寫：同一個 cache_key 已存在就回原本那筆（並發時不會互相覆蓋）。
CREATE FUNCTION public.food_ai_estimate_save(
    p_uid uuid, p_cache_key text, p_name text, p_per jsonb, p_confidence text,
    p_model text, p_prompt_version text, p_sha256 text, p_estimated_at timestamptz)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE e public.food_ai_estimates;
BEGIN
    INSERT INTO public.food_ai_estimates
        (cache_key, name, per_100g, confidence, model, prompt_version, response_sha256,
         estimated_at, created_by)
    VALUES (p_cache_key, p_name, p_per, p_confidence, p_model, p_prompt_version, p_sha256,
            p_estimated_at, p_uid)
    ON CONFLICT (cache_key) DO NOTHING;
    SELECT * INTO e FROM public.food_ai_estimates WHERE cache_key = p_cache_key;
    RETURN jsonb_build_object('estimate', to_jsonb(e));
END $$;

-- ------------------------------------------------------------------ 權限
REVOKE ALL ON FUNCTION
    public.food_tag(uuid, uuid, text, uuid, text, text, numeric, numeric, numeric, numeric),
    public.food_untag(uuid, uuid),
    public.food_complete_manually(uuid, uuid, uuid, text, uuid, numeric),
    public.food_ai_estimate_save(uuid, text, text, jsonb, text, text, text, text, timestamptz)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION
    public.food_tag(uuid, uuid, text, uuid, text, text, numeric, numeric, numeric, numeric),
    public.food_untag(uuid, uuid),
    public.food_complete_manually(uuid, uuid, uuid, text, uuid, numeric),
    public.food_ai_estimate_save(uuid, text, text, jsonb, text, text, text, text, timestamptz)
    TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;

-- 驗證（唯讀）：
-- SELECT proname, proacl::text FROM pg_proc
-- WHERE pronamespace = 'public'::regnamespace
--   AND proname IN ('food_tag', 'food_untag', 'food_complete_manually', 'food_ai_estimate_save');
-- 預期：每個只有 postgres 與 service_role=X。
--
-- 回復：
-- DROP FUNCTION public.food_tag(uuid, uuid, text, uuid, text, text, numeric, numeric, numeric, numeric),
--     public.food_untag(uuid, uuid), public.food_complete_manually(uuid, uuid, uuid, text, uuid, numeric),
--     public.food_ai_estimate_save(uuid, text, text, jsonb, text, text, text, text, timestamptz);
