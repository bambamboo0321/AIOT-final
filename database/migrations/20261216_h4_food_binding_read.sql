-- B6 additive migration: allow read-only binding lookup for food_scale_01.
-- Write operations (h4_sensor_write) and water event reads remain water_scale_01 only.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE OR REPLACE FUNCTION public.h4_sensor_read(p_op text, p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    dev text := p_payload->>'device_id';
    answer jsonb;
BEGIN
    IF p_op='binding' THEN
        IF dev IS NULL OR dev NOT IN ('water_scale_01', 'food_scale_01')
            THEN RETURN '{"error":"DEVICE_DENIED"}'; END IF;
        SELECT jsonb_build_object('state',CASE WHEN owner_id IS NULL THEN 'unbound' ELSE 'active' END,
            'session_id',session_id,'session_version',version) INTO STRICT answer FROM h4.binding;
    ELSIF p_op='event' THEN
        IF dev IS DISTINCT FROM 'water_scale_01'
            THEN RETURN '{"error":"DEVICE_DENIED"}'; END IF;
        SELECT jsonb_build_object('event_id',e.id,'session_id',e.origin_session,
            'session_version',e.origin_version,'weight_before_g',e.before_g,
            'observed_at',e.observed_at,'recipient_discord_id',u.discord_user_id,
            'state',phase,'status',phase)
        INTO answer FROM h4.water_events e JOIN public.app_users u ON u.id=e.owner_id
        CROSS JOIN LATERAL (SELECT CASE WHEN e.state='suspended' AND
            (e.suspended_at AT TIME ZONE 'Asia/Taipei')::date <
            (statement_timestamp() AT TIME ZONE 'Asia/Taipei')::date
            THEN 'incomplete' ELSE e.state END AS phase) AS current_event
        WHERE e.id=(p_payload->>'event_id')::uuid;
    ELSE RETURN '{"error":"INVALID_REQUEST"}';
    END IF;
    RETURN coalesce(answer,'{"error":"NOT_FOUND"}'::jsonb);
END $$;

REVOKE ALL ON FUNCTION public.h4_sensor_read(text, jsonb)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.h4_sensor_read(text, jsonb)
    TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
