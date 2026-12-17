-- Apply after 20261216_h4_notifications.sql. Preserve existing signatures and receipts.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog, pg_temp;

-- Return undelivered, still-valid outbox notices for Discord Receiver dispatch.
-- Stale reminders (event no longer 'collecting') are filtered out and never sent.
CREATE OR REPLACE FUNCTION public.h4_outbox_pending(p_limit int DEFAULT 50)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT coalesce(jsonb_agg(item ORDER BY at_time, notice_key), '[]'::jsonb)
    FROM (
        SELECT
            o.notice_key,
            o.at_time,
            jsonb_build_object(
                'notice_key', o.notice_key,
                'kind', o.kind,
                'recipient_discord_id', m.discord_user_id,
                'event_id', o.event_id,
                'new_owner_name', u.display_name,
                'at_time', o.at_time
            ) AS item
        FROM h4.outbox o
        JOIN public.app_users m ON m.id = o.recipient
        JOIN h4.members allowed ON allowed.user_id = m.id
        LEFT JOIN public.app_users u ON u.id = o.new_owner
        LEFT JOIN h4.water_events e ON e.id = o.event_id
        WHERE o.delivered_at IS NULL
          AND m.discord_user_id ~ '^[0-9]{17,20}$'
          AND (o.kind = 'switch' OR (o.kind = 'remind' AND e.state = 'collecting'))
        ORDER BY o.at_time, o.notice_key
        LIMIT greatest(1, least(coalesce(p_limit, 50), 200))
    ) sub
$$;

-- Handle 10-minute reminder buttons ('continue' / 'cancel') from verified Discord actor.
-- Idempotent by (operation, request_id) using UUID5 derived from Discord interaction_id.
CREATE OR REPLACE FUNCTION public.h4_event_action(
    p_did text,
    p_request_id uuid,
    p_event_id uuid,
    p_action text
) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path = pg_catalog, pg_temp SET lock_timeout = '750ms' AS $$
DECLARE
    actor uuid;
    op text;
    prior h4.receipts%ROWTYPE;
    e h4.water_events%ROWTYPE;
    answer jsonb;
BEGIN
    IF p_action IS NULL OR p_request_id IS NULL OR p_action NOT IN ('continue', 'cancel') THEN
        RETURN '{"error":"INVALID_ACTION"}'::jsonb;
    END IF;
    op := 'event_' || p_action;
    PERFORM singleton FROM h4.binding FOR UPDATE;
    actor := h4.actor(NULL, p_did);
    IF actor IS NULL THEN RETURN '{"error":"FORBIDDEN"}'; END IF;
    SELECT * INTO prior FROM h4.receipts WHERE request_id=p_request_id
      AND operation IN ('event_cancel','event_continue')
      ORDER BY (operation=op) DESC LIMIT 1;
    IF FOUND THEN
        IF prior.actor_id IS DISTINCT FROM actor THEN RETURN '{"error":"FORBIDDEN"}'; END IF;
        IF prior.payload <> jsonb_build_object('event_id',p_event_id,'action',p_action)
            THEN RETURN '{"error":"IDEMPOTENCY_CONFLICT"}'; END IF;
        RETURN prior.response;
    END IF;

    SELECT * INTO e FROM h4.water_events WHERE id = p_event_id;
    IF NOT FOUND THEN
        RETURN '{"error":"NOT_FOUND"}'::jsonb;
    END IF;
    IF e.owner_id IS DISTINCT FROM actor THEN
        RETURN '{"error":"FORBIDDEN"}'::jsonb;
    END IF;
    IF e.state <> 'collecting' OR NOT EXISTS (
        SELECT FROM h4.binding WHERE owner_id=actor AND session_id=e.origin_session
    ) OR NOT EXISTS (
        SELECT FROM h4.outbox WHERE notice_key='remind:'||p_event_id
        AND recipient=actor AND delivered_at IS NOT NULL
    ) THEN
        RETURN '{"error":"EXPIRED"}'::jsonb;
    END IF;

    IF p_action = 'cancel' THEN
        UPDATE h4.water_events
           SET state = 'cancelled', returned_at = clock_timestamp()
         WHERE id = p_event_id;
        -- Keep baseline NULL until the Worker reports a new stable placement.
        answer := jsonb_build_object('outcome', 'cancelled', 'event_id', p_event_id);
    ELSE
        answer := jsonb_build_object('outcome', 'continued', 'event_id', p_event_id);
    END IF;

    INSERT INTO h4.receipts(operation, request_id, actor_id, payload, response)
    VALUES (op, p_request_id, actor, jsonb_build_object('event_id', p_event_id, 'action', p_action), answer);
    RETURN answer;
END $$;

REVOKE ALL ON FUNCTION public.h4_outbox_pending(int),
    public.h4_event_action(text, uuid, uuid, text)
    FROM PUBLIC, anon, authenticated, service_role;

GRANT EXECUTE ON FUNCTION public.h4_outbox_pending(int),
    public.h4_event_action(text, uuid, uuid, text)
    TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
