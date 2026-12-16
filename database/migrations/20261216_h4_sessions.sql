-- Apply once, as the migration owner. No seeds, credentials or deployment toggles.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog, pg_temp;

-- Fail closed on a mismatched legacy schema. The remainder is transactional.
DO $$
BEGIN
    PERFORM id, display_name, discord_user_id FROM public.app_users LIMIT 0;
    PERFORM id, device_name, device_type FROM public.devices LIMIT 0;
    PERFORM id, user_id, device_id, amount_ml, weight_before_g, weight_after_g,
            source, status, sensor_event_id FROM public.water_records LIMIT 0;
    IF NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid='public.app_users'::regclass
                   AND attname='id' AND atttypid='uuid'::regtype) THEN
        RAISE EXCEPTION 'H4 requires app_users.id uuid';
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid
        WHERE i.indrelid='public.water_records'::regclass AND a.attname='sensor_event_id'
          AND i.indisunique AND i.indisvalid AND i.indnkeyatts=1 AND i.indkey[0]=a.attnum
          -- Every H4 event ID is non-null. Reject predicates covering only a
          -- subset of non-null IDs, even if the index has the expected name.
          AND (i.indpred IS NULL OR
               pg_get_expr(i.indpred, i.indrelid, false) = '(sensor_event_id IS NOT NULL)')
    ) THEN RAISE EXCEPTION 'Verify legacy sensor_event_id uniqueness before enabling H4'; END IF;
END $$;

-- Only the public RPCs are exposed by PostgREST. Keep h4 out of db-schemas.
CREATE SCHEMA h4;
REVOKE ALL ON SCHEMA h4 FROM PUBLIC, anon, authenticated, service_role;
CREATE TABLE h4.members (
    user_id uuid PRIMARY KEY REFERENCES public.app_users(id)
);
CREATE TABLE h4.binding (
    singleton boolean PRIMARY KEY CHECK (singleton),
    owner_id uuid REFERENCES h4.members(user_id),
    version bigint NOT NULL DEFAULT 0 CHECK (version>=0),
    session_id uuid,
    started_at timestamptz,
    baseline_g numeric CHECK (baseline_g>0 AND baseline_g<=10000),
    CHECK ((owner_id IS NULL)=(session_id IS NULL) AND (owner_id IS NULL)=(started_at IS NULL))
);
INSERT INTO h4.binding(singleton) VALUES(true);
CREATE TABLE h4.water_events (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES public.app_users(id),
    origin_session uuid NOT NULL,
    origin_version bigint NOT NULL,
    before_g numeric NOT NULL CHECK (before_g>0 AND before_g<=10000),
    observed_at timestamptz NOT NULL,
    started_at timestamptz NOT NULL,
    suspended_at timestamptz,
    after_g numeric CHECK (after_g>0 AND after_g<=10000),
    returned_at timestamptz,
    state text NOT NULL CHECK (state IN ('collecting','suspended','completed','cancelled','incomplete'))
);
CREATE UNIQUE INDEX h4_open_event ON h4.water_events(owner_id)
    WHERE state IN ('collecting','suspended');
ALTER TABLE public.water_records ADD COLUMN source_event_id uuid
    UNIQUE REFERENCES h4.water_events(id);

CREATE TABLE h4.outbox (
    notice_key text PRIMARY KEY,
    recipient uuid NOT NULL REFERENCES public.app_users(id),
    kind text NOT NULL CHECK(kind IN ('switch','remind')),
    at_time timestamptz NOT NULL,
    event_id uuid REFERENCES h4.water_events(id),
    new_owner uuid REFERENCES public.app_users(id),
    delivered_at timestamptz
);
CREATE TABLE h4.receipts (
    operation text NOT NULL,
    request_id uuid NOT NULL,
    actor_id uuid REFERENCES public.app_users(id),
    payload jsonb NOT NULL,
    response jsonb NOT NULL,
    PRIMARY KEY(operation, request_id)
);

-- The API supplies exactly one verified identity. Registration alone is insufficient.
CREATE FUNCTION h4.actor(uid uuid, did text) RETURNS uuid
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT (SELECT m.user_id FROM h4.members m JOIN public.app_users u ON u.id=m.user_id
    WHERE (uid IS NOT NULL AND did IS NULL AND m.user_id=uid)
       OR (uid IS NULL AND did IS NOT NULL AND u.discord_user_id=did))
$$;

CREATE FUNCTION h4.snapshot(b h4.binding, who uuid, outcome text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    WITH visible AS (
        SELECT owner_id, CASE state WHEN 'collecting' THEN 'lifted' ELSE state END AS phase
        FROM h4.water_events
        WHERE owner_id IN (b.owner_id,who) AND (state='collecting' OR
              (state='suspended' AND (suspended_at AT TIME ZONE 'Asia/Taipei')::date =
                                    (statement_timestamp() AT TIME ZONE 'Asia/Taipei')::date))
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

CREATE FUNCTION public.h4_status(p_uid uuid, p_did text, p_device_id text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT CASE WHEN actor IS NULL THEN '{"error":"NOT_A_MEMBER"}'::jsonb
        WHEN p_device_id NOT IN ('water_scale_01','food_scale_01')
            THEN '{"error":"DEVICE_DENIED"}'::jsonb
        ELSE h4.snapshot(b,actor,'status') END
    FROM h4.binding b CROSS JOIN h4.actor(p_uid,p_did) AS actor
$$;

-- Writers always lock the single binding row first. Never expire collecting events.
CREATE FUNCTION h4.expire_paused(t timestamptz) RETURNS void
LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    UPDATE h4.water_events SET state='incomplete'
    WHERE state='suspended' AND (suspended_at AT TIME ZONE 'Asia/Taipei')::date
                               < (t AT TIME ZONE 'Asia/Taipei')::date
$$;

CREATE FUNCTION public.h4_switch(p_uid uuid, p_did text, p_request_id uuid, p_expected_version bigint)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET lock_timeout='750ms' AS $$
DECLARE
    who uuid;
    b h4.binding%ROWTYPE;
    old h4.receipts%ROWTYPE;
    t timestamptz;
    paused uuid;
    data jsonb := jsonb_build_object('version',p_expected_version);
    answer jsonb;
BEGIN
    IF p_request_id IS NULL OR p_expected_version IS NULL OR p_expected_version<0
        THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
    SELECT * INTO STRICT b FROM h4.binding FOR UPDATE;
    who := h4.actor(p_uid,p_did);
    IF who IS NULL THEN RETURN '{"error":"NOT_A_MEMBER"}'; END IF;
    SELECT * INTO old FROM h4.receipts WHERE operation='switch' AND request_id=p_request_id;
    IF FOUND THEN
        IF old.actor_id IS DISTINCT FROM who OR old.payload<>data
            THEN RETURN '{"error":"IDEMPOTENCY_CONFLICT"}'; END IF;
        RETURN old.response;
    END IF;
    t := clock_timestamp();
    PERFORM h4.expire_paused(t);
    IF b.version<>p_expected_version THEN
        answer := '{"error":"VERSION_CONFLICT"}';
    ELSIF b.owner_id=who THEN
        answer := h4.snapshot(b,who,'unchanged');
    ELSE
        IF b.owner_id IS NOT NULL THEN
            UPDATE h4.water_events SET state='suspended', suspended_at=t
                WHERE owner_id=b.owner_id AND state='collecting' RETURNING id INTO paused;
            IF paused IS NULL THEN
                SELECT id INTO paused FROM h4.water_events
                WHERE owner_id=b.owner_id AND state='suspended';
            END IF;
            INSERT INTO h4.outbox(notice_key,recipient,kind,at_time,event_id,new_owner)
                VALUES('switch:'||p_request_id,b.owner_id,'switch',t,paused,who);
        END IF;
        UPDATE h4.binding SET owner_id=who,version=version+1,session_id=gen_random_uuid(),
            started_at=t,baseline_g=NULL WHERE singleton RETURNING * INTO b;
        answer := h4.snapshot(b,who,'changed');
    END IF;
    INSERT INTO h4.receipts VALUES('switch',p_request_id,who,data,answer);
    RETURN answer;
END $$;

CREATE FUNCTION public.h4_sensor_read(p_op text, p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    answer jsonb;
BEGIN
    IF p_payload->>'device_id' IS DISTINCT FROM 'water_scale_01'
        THEN RETURN '{"error":"DEVICE_DENIED"}'; END IF;
    IF p_op='binding' THEN
        SELECT jsonb_build_object('state',CASE WHEN owner_id IS NULL THEN 'unbound' ELSE 'active' END,
            'session_id',session_id,'session_version',version) INTO STRICT answer FROM h4.binding;
    ELSIF p_op='event' THEN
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

CREATE FUNCTION public.h4_sensor_write(p_op text, p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET lock_timeout='750ms' AS $$
DECLARE
    b h4.binding%ROWTYPE;
    e h4.water_events%ROWTYPE;
    old h4.receipts%ROWTYPE;
    rid uuid;
    t timestamptz;
    observed timestamptz;
    w numeric;
    delta numeric;
    rec jsonb;
    answer jsonb;
    device public.devices.id%TYPE;
BEGIN
    IF p_payload->>'device_id' IS DISTINCT FROM 'water_scale_01'
        THEN RETURN '{"error":"DEVICE_DENIED"}'; END IF;
    IF p_op IS NULL OR p_op NOT IN ('start','baseline','complete')
        THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
    rid := (p_payload->>(CASE WHEN p_op='baseline' THEN 'request_id' ELSE 'event_id' END))::uuid;
    IF rid IS NULL THEN RETURN '{"error":"INVALID_REQUEST"}'; END IF;
    SELECT * INTO STRICT b FROM h4.binding FOR UPDATE;
    SELECT * INTO old FROM h4.receipts WHERE operation=p_op AND request_id=rid;
    IF FOUND THEN
        IF old.payload<>p_payload THEN RETURN '{"error":"IDEMPOTENCY_CONFLICT"}'; END IF;
        RETURN old.response;
    END IF;
    t := clock_timestamp();
    PERFORM h4.expire_paused(t);
    observed := (p_payload->>'observed_at')::timestamptz;
    w := (p_payload->>(CASE p_op WHEN 'start' THEN 'weight_before_g'
        WHEN 'complete' THEN 'weight_after_g' ELSE 'weight_g' END))::numeric;
    IF p_op='complete' THEN
        SELECT * INTO e FROM h4.water_events WHERE id=rid;
    ELSIF p_op='baseline' THEN
        SELECT * INTO e FROM h4.water_events WHERE owner_id=b.owner_id AND state='suspended';
    END IF;
    IF observed IS NULL OR NOT isfinite(observed) OR w IS NULL OR w<=0 OR w>10000 THEN
        answer := '{"error":"INVALID_SAMPLE"}';
    ELSIF p_op='complete' AND e.id IS NULL THEN
        -- A delayed start may still arrive. Do not poison its future completion.
        RETURN '{"error":"NOT_FOUND"}';
    ELSIF p_op='complete' AND e.suspended_at IS NOT NULL THEN
        -- A late return never resumes a suspended event, even after another switch.
        answer := '{"outcome":"suspended"}';
    ELSIF b.owner_id IS NULL THEN
        answer := '{"error":"UNBOUND"}';
    ELSIF p_op IN ('start','baseline') AND
        (p_payload->>'expected_version')::bigint IS DISTINCT FROM b.version THEN
        answer := '{"error":"VERSION_CONFLICT"}';
    ELSIF p_op='start' AND (p_payload->>'expected_session_id')::uuid IS DISTINCT FROM b.session_id THEN
        answer := '{"error":"VERSION_CONFLICT"}';
    ELSIF observed < b.started_at THEN
        answer := '{"error":"INVALID_SAMPLE"}';
    ELSIF p_op='start' THEN
        IF p_payload->>'event_type' IS DISTINCT FROM 'drink_candidate' THEN
            answer := '{"error":"INVALID_REQUEST"}';
        ELSIF b.baseline_g IS NULL THEN
            answer := '{"error":"NO_BASELINE"}';
        ELSE
            INSERT INTO h4.water_events(id,owner_id,origin_session,origin_version,
                before_g,observed_at,started_at,state)
                VALUES(rid,b.owner_id,b.session_id,b.version,w,observed,t,'collecting');
            UPDATE h4.binding SET baseline_g=NULL WHERE singleton;
            answer := jsonb_build_object('event_id',rid,'device_id','water_scale_01',
                'event_type','drink_candidate','session_id',b.session_id,'session_version',b.version,
                'state','collecting','status','collecting','weight_before_g',w,'observed_at',observed);
        END IF;
    ELSIF p_op='baseline' AND e.id IS NULL THEN
        IF b.baseline_g IS NOT NULL OR EXISTS(SELECT FROM h4.water_events
            WHERE owner_id=b.owner_id AND state='collecting') THEN
            answer := '{"error":"EVENT_CONFLICT"}';
        ELSE
            UPDATE h4.binding SET baseline_g=w WHERE singleton;
            answer := '{"resumed":null}';
        END IF;
    ELSIF e.owner_id IS DISTINCT FROM b.owner_id OR
          (p_op='complete' AND (e.state<>'collecting' OR e.origin_session<>b.session_id)) THEN
        answer := '{"error":"EVENT_CONFLICT"}';
    ELSIF observed<e.observed_at THEN
        answer := '{"error":"INVALID_SAMPLE"}';
    ELSE
        UPDATE h4.water_events SET state='completed', after_g=w, returned_at=observed WHERE id=e.id;
        UPDATE h4.binding SET baseline_g=w WHERE singleton;
        delta := e.before_g-w;
        IF delta>=10 THEN
            SELECT id INTO STRICT device FROM public.devices
                WHERE device_name='water_scale_01' AND device_type='water_scale';
            -- Preserve legacy sensor_event_id uniqueness so the fallback cannot double-write.
            INSERT INTO public.water_records(user_id,device_id,source_event_id,sensor_event_id,
                source,status,amount_ml,weight_before_g,weight_after_g)
            VALUES(e.owner_id,device,e.id,e.id,'sensor','pending',delta,e.before_g,w)
            RETURNING jsonb_build_object('record_id',id,'amount_ml',amount_ml,
                'recipient_discord_id',(SELECT discord_user_id FROM public.app_users WHERE id=e.owner_id))
            INTO rec;
        END IF;
        IF p_op='baseline' THEN
            answer := jsonb_build_object('resumed', rec||jsonb_build_object('event_id',e.id));
        ELSIF rec IS NOT NULL THEN
            answer := rec||'{"outcome":"pending"}'::jsonb;
        ELSE
            answer := jsonb_build_object('outcome','no_record','reason',
                CASE WHEN delta<=0 THEN 'refill' ELSE 'out_of_range' END);
        END IF;
    END IF;
    INSERT INTO h4.receipts VALUES(p_op,rid,NULL,p_payload,answer);
    RETURN answer;
END $$;

-- Called by the trusted scheduler, never from a status read.
CREATE FUNCTION public.h4_tick() RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET lock_timeout='750ms' AS $$
DECLARE t timestamptz;
BEGIN
    PERFORM singleton FROM h4.binding FOR UPDATE;
    t := clock_timestamp();
    PERFORM h4.expire_paused(t);
    INSERT INTO h4.outbox(notice_key,recipient,kind,at_time,event_id)
        SELECT 'remind:'||id,owner_id,'remind',t,id FROM h4.water_events
        WHERE state='collecting' AND observed_at<=t-interval '10 minutes'
        ON CONFLICT (notice_key) DO NOTHING;
    RETURN '{"outcome":"checked"}';
END $$;

-- Privileges on pre-existing objects are additive. No ownership or legacy policy changes.
REVOKE ALL ON ALL TABLES IN SCHEMA h4 FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA h4 FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION public.h4_status(uuid,text,text), public.h4_switch(uuid,text,uuid,bigint),
    public.h4_sensor_read(text,jsonb),public.h4_sensor_write(text,jsonb),public.h4_tick()
    FROM PUBLIC, anon, authenticated, service_role;
GRANT USAGE ON SCHEMA h4 TO service_role;
GRANT SELECT ON h4.members,h4.binding,h4.water_events,h4.receipts TO service_role;
GRANT UPDATE(owner_id,version,session_id,started_at,baseline_g) ON h4.binding TO service_role;
GRANT INSERT(id,owner_id,origin_session,origin_version,before_g,observed_at,started_at,state),
      UPDATE(state,suspended_at,after_g,returned_at) ON h4.water_events TO service_role;
GRANT INSERT(notice_key,recipient,kind,at_time,event_id,new_owner),SELECT(notice_key)
    ON h4.outbox TO service_role;
GRANT INSERT ON h4.receipts TO service_role;
GRANT SELECT(id,display_name,discord_user_id) ON public.app_users TO service_role;
GRANT SELECT(id,device_name,device_type) ON public.devices TO service_role;
GRANT SELECT(id,amount_ml), INSERT(user_id,device_id,source_event_id,sensor_event_id,
    source,status,amount_ml,weight_before_g,weight_after_g) ON public.water_records TO service_role;
GRANT EXECUTE ON FUNCTION h4.actor(uuid,text),h4.snapshot(h4.binding,uuid,text),
    h4.expire_paused(timestamptz),public.h4_status(uuid,text,text),public.h4_switch(uuid,text,uuid,bigint),
    public.h4_sensor_read(text,jsonb),public.h4_sensor_write(text,jsonb),public.h4_tick()
    TO service_role;
NOTIFY pgrst, 'reload schema';
COMMIT;
