-- 2026-12-17 H3：飲食紀錄的寫入 RPC（第一階段：吃前、吃後、取消、逾期）
-- 依 contracts/food.md v0.2 第 3–6 節。需要先套用：
--   20261216_h4_sessions.sql（h4.binding）、20261217_food_records.sql（PR #23）。
-- 狀態：審查用，尚未在 smartintake-dev 執行。依規則 PR 審過後才執行。
-- 原則：
--   - 與 H4 相同：SECURITY INVOKER，以 service_role 執行；錯誤回 {"error": "CODE"}，不丟例外。
--   - 吃前、吃後在同一個交易內鎖住 h4.binding（FOR SHARE），再核對一次綁定者與版本，
--     避免 API 檢查完、寫入前剛好有人按「換成我」。換人（h4_switch）會等這個交易結束。
--   - 營養由觸發程序依 eaten_g × 每 100 g 數值算出，任何寫入都不會留下過時的營養值。
--   - 標記食物、補記的 RPC 在第二階段。

BEGIN;
SET LOCAL lock_timeout = '3s';

-- ------------------------------------------------------------------ 營養與更新時間
CREATE FUNCTION public.food_records_derive() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.eaten_g IS NOT NULL AND NEW.nutrition_source IS NOT NULL THEN
        NEW.kcal      := round(NEW.eaten_g * NEW.per100_kcal      / 100, 1);
        NEW.kcal_raw  := round(NEW.eaten_g * NEW.per100_kcal_raw  / 100, 1);
        NEW.protein_g := round(NEW.eaten_g * NEW.per100_protein_g / 100, 1);
        NEW.fat_g     := round(NEW.eaten_g * NEW.per100_fat_g     / 100, 1);
        NEW.carb_g    := round(NEW.eaten_g * NEW.per100_carb_g    / 100, 1);
    ELSE
        NEW.kcal := NULL; NEW.kcal_raw := NULL; NEW.protein_g := NULL;
        NEW.fat_g := NULL; NEW.carb_g := NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        NEW.updated_at := now();
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER food_records_derive
    BEFORE INSERT OR UPDATE ON public.food_records
    FOR EACH ROW EXECUTE FUNCTION public.food_records_derive();

-- ------------------------------------------------------------------ 日期與截止時間（第 5 節）
-- local_date：吃前記錄的台北日期（午夜為界）；deadline_at：local_date 隔天的 p_deadline_local（預設 04:00）。
CREATE FUNCTION public.food_local_day(p_at timestamptz, p_deadline_local time,
                                      OUT local_date date, OUT deadline_at timestamptz)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT d, ((d + 1) + p_deadline_local) AT TIME ZONE 'Asia/Taipei'
    FROM (SELECT (p_at AT TIME ZONE 'Asia/Taipei')::date AS d) AS t
$$;

-- ------------------------------------------------------------------ 逾期 open → incomplete
-- p_uid 為 NULL 時處理所有人（給排程用）；API 讀取前以登入者呼叫。回傳更新筆數。
CREATE FUNCTION public.food_expire(p_uid uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n integer;
BEGIN
    UPDATE public.food_records SET status = 'incomplete'
    WHERE status = 'open' AND deadline_at <= now() AND (p_uid IS NULL OR user_id = p_uid);
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN jsonb_build_object('expired', n);
END $$;

-- ------------------------------------------------------------------ 吃前記錄（4.1）
CREATE FUNCTION public.food_before(p_uid uuid, p_request_id uuid, p_session_version bigint,
                                   p_before_g numeric, p_deadline_local time DEFAULT '04:00')
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    r public.food_records;
    b h4.binding;
    day record;
BEGIN
    IF p_uid IS NULL OR p_request_id IS NULL OR p_session_version IS NULL
       OR p_before_g IS NULL OR p_before_g <= 0 OR p_before_g > 20000 THEN
        RETURN '{"error":"INVALID_REQUEST"}';
    END IF;

    SELECT * INTO b FROM h4.binding FOR SHARE;
    SELECT * INTO r FROM public.food_records WHERE before_request_id = p_request_id;
    IF FOUND THEN
        IF r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END IF;

    IF b.owner_id IS DISTINCT FROM p_uid THEN RETURN '{"error":"NOT_SCALE_OWNER"}'; END IF;
    IF b.version IS DISTINCT FROM p_session_version THEN RETURN '{"error":"NOT_STABLE"}'; END IF;

    day := public.food_local_day(now(), p_deadline_local);
    BEGIN
        INSERT INTO public.food_records (user_id, device_id, session_id, session_version,
                                         local_date, deadline_at, before_g, before_at, before_request_id)
        VALUES (p_uid,
                (SELECT id FROM public.devices WHERE device_name = 'food_scale_01' ORDER BY id LIMIT 1),
                b.session_id, b.version, day.local_date, day.deadline_at,
                round(p_before_g, 1), now(), p_request_id)
        RETURNING * INTO r;
    EXCEPTION WHEN unique_violation THEN
        -- 同一個 request_id 同時送兩次：另一個交易已寫入
        SELECT * INTO r FROM public.food_records WHERE before_request_id = p_request_id;
        IF r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END;
    RETURN jsonb_build_object('outcome', 'created', 'record', to_jsonb(r));
END $$;

-- ------------------------------------------------------------------ 吃後記錄（4.2）
CREATE FUNCTION public.food_after(p_uid uuid, p_record_id uuid, p_request_id uuid,
                                  p_session_version bigint, p_after_g numeric)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    r public.food_records;
    b h4.binding;
BEGIN
    IF p_uid IS NULL OR p_record_id IS NULL OR p_request_id IS NULL OR p_session_version IS NULL
       OR p_after_g IS NULL OR p_after_g <= 0 OR p_after_g > 20000 THEN
        RETURN '{"error":"INVALID_REQUEST"}';
    END IF;

    SELECT * INTO b FROM h4.binding FOR SHARE;
    SELECT * INTO r FROM public.food_records WHERE after_request_id = p_request_id;
    IF FOUND THEN
        IF r.id = p_record_id AND r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END IF;

    SELECT * INTO r FROM public.food_records WHERE id = p_record_id AND user_id = p_uid FOR UPDATE;
    IF NOT FOUND THEN RETURN '{"error":"NOT_FOUND"}'; END IF;

    -- 截止時間在同一個交易內檢查：逾期就先改成 incomplete（這個變更會保留），再拒絕
    IF r.status = 'open' AND r.deadline_at <= now() THEN
        UPDATE public.food_records SET status = 'incomplete' WHERE id = r.id RETURNING * INTO r;
    END IF;
    IF r.status <> 'open' THEN RETURN '{"error":"INVALID_STATE"}'; END IF;

    IF b.owner_id IS DISTINCT FROM p_uid THEN RETURN '{"error":"NOT_SCALE_OWNER"}'; END IF;
    IF b.version IS DISTINCT FROM p_session_version THEN RETURN '{"error":"NOT_STABLE"}'; END IF;
    IF round(p_after_g, 1) > r.before_g THEN RETURN '{"error":"AFTER_GT_BEFORE"}'; END IF;

    BEGIN
        UPDATE public.food_records SET
            after_g = round(p_after_g, 1), after_at = now(),
            after_session_id = b.session_id, after_session_version = b.version,
            after_request_id = p_request_id,
            eaten_g = before_g - round(p_after_g, 1), eaten_basis = 'scale', status = 'complete'
        WHERE id = r.id
        RETURNING * INTO r;
    EXCEPTION WHEN unique_violation THEN
        SELECT * INTO r FROM public.food_records WHERE after_request_id = p_request_id;
        IF r.id = p_record_id AND r.user_id = p_uid THEN
            RETURN jsonb_build_object('outcome', 'replayed', 'record', to_jsonb(r));
        END IF;
        RETURN '{"error":"REQUEST_CONFLICT"}';
    END;
    RETURN jsonb_build_object('outcome', 'completed', 'record', to_jsonb(r));
END $$;

-- ------------------------------------------------------------------ 取消（4.6）
-- 不實際刪除；已取消的再取消一次回原紀錄。
CREATE FUNCTION public.food_cancel(p_uid uuid, p_record_id uuid)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.food_records;
BEGIN
    SELECT * INTO r FROM public.food_records WHERE id = p_record_id AND user_id = p_uid FOR UPDATE;
    IF NOT FOUND THEN RETURN '{"error":"NOT_FOUND"}'; END IF;
    IF r.status <> 'cancelled' THEN
        UPDATE public.food_records SET status = 'cancelled' WHERE id = r.id RETURNING * INTO r;
    END IF;
    RETURN jsonb_build_object('outcome', 'cancelled', 'record', to_jsonb(r));
END $$;

-- ------------------------------------------------------------------ 權限
REVOKE ALL ON FUNCTION public.food_records_derive(),
    public.food_local_day(timestamptz, time),
    public.food_expire(uuid),
    public.food_before(uuid, uuid, bigint, numeric, time),
    public.food_after(uuid, uuid, uuid, bigint, numeric),
    public.food_cancel(uuid, uuid)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION
    public.food_local_day(timestamptz, time),
    public.food_expire(uuid),
    public.food_before(uuid, uuid, bigint, numeric, time),
    public.food_after(uuid, uuid, uuid, bigint, numeric),
    public.food_cancel(uuid, uuid)
    TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;

-- 驗證（唯讀）：
-- SELECT proname, proacl::text FROM pg_proc
-- WHERE pronamespace = 'public'::regnamespace AND proname LIKE 'food\_%';
-- 預期：food_records_derive 只有 postgres；其他只有 postgres 與 service_role=X。
--
-- 回復：
-- DROP TRIGGER food_records_derive ON public.food_records;
-- DROP FUNCTION public.food_records_derive(), public.food_local_day(timestamptz, time),
--     public.food_expire(uuid), public.food_before(uuid, uuid, bigint, numeric, time),
--     public.food_after(uuid, uuid, uuid, bigint, numeric), public.food_cancel(uuid, uuid);
