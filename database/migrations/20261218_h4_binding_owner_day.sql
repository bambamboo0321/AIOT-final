-- C6. Apply after h4_sessions and h4_food_binding_read. Preserve signatures and ACLs.
-- The Taipei water day runs from 04:00 inclusive to the next 04:00 exclusive.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE OR REPLACE FUNCTION h4.snapshot(b h4.binding, who uuid, outcome text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    WITH visible AS (
        SELECT owner_id, CASE state WHEN 'collecting' THEN 'lifted' ELSE state END AS phase
        FROM h4.water_events
        WHERE owner_id IN (b.owner_id,who) AND (state='collecting' OR
              (state='suspended' AND ((suspended_at AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date =
                                    ((statement_timestamp() AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date))
    )
    SELECT jsonb_build_object(
        'outcome',outcome, 'version',b.version, 'session_id',b.session_id,
        'state',CASE WHEN b.owner_id IS NULL THEN 'unbound' ELSE 'active' END,
        'owner',(SELECT jsonb_build_object('id',id,'name',display_name)
                 FROM public.app_users WHERE id=b.owner_id),
        'is_mine',coalesce(b.owner_id=who,false), 'ready',b.baseline_g IS NOT NULL,
        'water_state',coalesce((SELECT phase FROM visible WHERE owner_id=b.owner_id),'idle'),
        'my_water_state',coalesce((SELECT phase FROM visible WHERE owner_id=who),'idle'))
$$;

CREATE OR REPLACE FUNCTION h4.expire_paused(t timestamptz) RETURNS void
LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    UPDATE h4.water_events SET state='incomplete'
    WHERE state='suspended' AND ((suspended_at AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date
                               < ((t AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date
$$;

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
            'owner_id',owner_id,'session_id',session_id,'session_version',version) INTO STRICT answer FROM h4.binding;
    ELSIF p_op='event' THEN
        IF dev IS DISTINCT FROM 'water_scale_01'
            THEN RETURN '{"error":"DEVICE_DENIED"}'; END IF;
        SELECT jsonb_build_object('event_id',e.id,'session_id',e.origin_session,
            'session_version',e.origin_version,'weight_before_g',e.before_g,
            'observed_at',e.observed_at,'recipient_discord_id',u.discord_user_id,
            'state',phase,'status',phase)
        INTO answer FROM h4.water_events e JOIN public.app_users u ON u.id=e.owner_id
        CROSS JOIN LATERAL (SELECT CASE WHEN e.state='suspended' AND
            ((e.suspended_at AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date <
            ((statement_timestamp() AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date
            THEN 'incomplete' ELSE e.state END AS phase) AS current_event
        WHERE e.id=(p_payload->>'event_id')::uuid;
    ELSE RETURN '{"error":"INVALID_REQUEST"}';
    END IF;
    RETURN coalesce(answer,'{"error":"NOT_FOUND"}'::jsonb);
END $$;

NOTIFY pgrst, 'reload schema';
COMMIT;
