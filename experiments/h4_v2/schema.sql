-- Disposable v0.2 test cluster only. Synthetic identities, one station.
BEGIN;
CREATE SCHEMA h4_lab;
REVOKE ALL ON SCHEMA h4_lab FROM PUBLIC;
SET LOCAL search_path=h4_lab,pg_catalog;
-- Local stand-in for the three existing public.app_users fields.
-- A registered account need not be a member of this station.
CREATE TABLE app_users (
    id uuid PRIMARY KEY,
    discord_user_id text NOT NULL UNIQUE,
    display_name text NOT NULL
);
INSERT INTO app_users
    SELECT ('00000000-0000-4000-8000-00000000000'||i)::uuid,
           '10000000000000000'||i, '測試使用者 '||i
    FROM generate_series(1,9) AS i;
CREATE TABLE member (
    id text PRIMARY KEY,  -- private alias for the existing lab/Worker fixtures
    app_user_id uuid NOT NULL UNIQUE REFERENCES app_users(id)
);
INSERT INTO member
    SELECT alias, ('00000000-0000-4000-8000-00000000000'||i)::uuid
    FROM unnest(ARRAY['T1','T2','T3','T4','T5','pi','pi-an','pi-57'])
         WITH ORDINALITY AS members(alias,i);
CREATE VIEW member_identity AS
    SELECT m.id, u.id AS app_user_id, u.discord_user_id AS discord_id, u.display_name
    FROM member m JOIN app_users u ON u.id=m.app_user_id;
CREATE TABLE station (
    singleton boolean PRIMARY KEY CHECK (singleton),
    owner text REFERENCES member, version bigint NOT NULL DEFAULT 0,
    session_id uuid, baseline numeric, CHECK ((owner IS NULL)=(session_id IS NULL))
);
INSERT INTO station(singleton) VALUES(true);
CREATE TABLE water_event (
    id uuid PRIMARY KEY, owner text NOT NULL REFERENCES member,
    origin_session uuid NOT NULL, origin_version bigint NOT NULL,
    before_g numeric NOT NULL, started_at timestamptz NOT NULL,
    suspended_at timestamptz, after_g numeric,
    state text NOT NULL CHECK(state IN ('collecting','suspended','completed','cancelled','incomplete'))
);
CREATE UNIQUE INDEX one_open ON water_event(owner) WHERE state IN ('collecting','suspended');
CREATE TABLE record (
    id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(), source_event_id uuid PRIMARY KEY REFERENCES water_event,
    ml numeric NOT NULL CHECK(ml>0),
    status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','confirmed','rejected'))
);
CREATE TABLE outbox (
    notice_key text PRIMARY KEY, recipient text NOT NULL REFERENCES member,
    kind text NOT NULL, at_time timestamptz NOT NULL, event_id uuid REFERENCES water_event,
    new_owner text REFERENCES member, delivered_at timestamptz
);
CREATE TABLE receipt (id uuid PRIMARY KEY, actor text NOT NULL, body jsonb NOT NULL, result jsonb NOT NULL);

-- Same view for a read-only statement and a switch receipt. Do not run
-- 04:00 maintenance here: hide expired suspensions until the next write.
CREATE FUNCTION scale_snapshot(st station, who text, result text, as_of timestamptz)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=h4_lab,pg_catalog AS $$
    WITH visible AS (
        SELECT owner, CASE state WHEN 'collecting' THEN 'lifted' ELSE state END AS phase
        FROM water_event
        WHERE owner IN (st.owner, who)
          AND (state='collecting' OR (state='suspended' AND
               ((suspended_at AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date =
               ((as_of AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date))
    )
    SELECT jsonb_build_object(
        'outcome',result, 'version',st.version,
        'owner',(SELECT jsonb_build_object('id', app_user_id, 'name', display_name)
                 FROM member_identity WHERE id=st.owner),
        'session_id',st.session_id,
        'state',CASE WHEN st.owner IS NULL THEN 'unbound' ELSE 'active' END,
        'ready',st.baseline IS NOT NULL, 'is_mine',coalesce(st.owner=who,false),
        'water_state',coalesce((SELECT phase FROM visible WHERE owner=st.owner),'idle'),
        'my_water_state',coalesce((SELECT phase FROM visible WHERE owner=who),'idle'));
$$;
REVOKE ALL ON FUNCTION scale_snapshot(station,text,text,timestamptz) FROM PUBLIC;

-- p_now is supplied only by the test harness. The HTTP adapter never accepts client time.
CREATE FUNCTION operate(who text, rid uuid, body jsonb, p_now timestamptz DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=h4_lab,pg_catalog AS $$
DECLARE
    st station%ROWTYPE;
    ev water_event%ROWTYPE;
    prev receipt%ROWTYPE;
    current_time_utc timestamptz;
    op text := body->>'action';
    eid uuid := (body->>'event_id')::uuid;
    weight numeric := (body->>'grams')::numeric;
    outcome text;
    delta numeric;
    effective uuid;
    reply jsonb;
BEGIN
    SELECT * INTO STRICT st FROM station FOR UPDATE;
    current_time_utc := coalesce(p_now,clock_timestamp());
    IF who IS NULL OR op IS NULL OR (op IN ('baseline','start','return','tick') AND who<>'worker')
       OR (op NOT IN ('baseline','start','return','tick') AND NOT (op='status' AND who='worker') AND NOT EXISTS(SELECT FROM member WHERE id=who))
       THEN RAISE EXCEPTION 'FORBIDDEN'; END IF;
    IF op IN ('baseline','start','return') AND body->>'device_id' IS DISTINCT FROM 'water_scale_01'
       THEN RAISE EXCEPTION 'DEVICE_DENIED'; END IF;
    UPDATE water_event SET state='incomplete' WHERE state='suspended'
        AND ((suspended_at AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date < ((current_time_utc AT TIME ZONE 'Asia/Taipei') - interval '4 hours')::date;
    SELECT * INTO prev FROM receipt WHERE id=rid;
    IF FOUND THEN
        IF prev.actor<>who OR prev.body<>body THEN RETURN '{"outcome":"IDEMPOTENCY_CONFLICT"}'; END IF;
        RETURN prev.result;
    END IF;
    SELECT * INTO ev FROM water_event WHERE id=eid;
    IF op='status' THEN
        outcome := 'status';
    ELSIF op='tick' THEN
        INSERT INTO outbox(notice_key,recipient,kind,at_time,event_id)
            SELECT 'remind:'||id,owner,'remind',current_time_utc,id FROM water_event
            WHERE state='collecting' AND started_at<=current_time_utc-interval '10 minutes'
            ON CONFLICT DO NOTHING;
        outcome := 'checked';
    ELSIF op IN ('switch','baseline','start','return') AND
          (body->>'version')::bigint IS DISTINCT FROM st.version THEN outcome := 'VERSION_CONFLICT';
    ELSIF op='switch' THEN
        IF st.owner=who THEN outcome := 'unchanged';
        ELSE
            IF st.owner IS NOT NULL THEN
                UPDATE water_event SET state='suspended', suspended_at=current_time_utc
                    WHERE owner=st.owner AND state='collecting' RETURNING id INTO effective;
                IF effective IS NULL THEN
                    SELECT id INTO effective FROM water_event WHERE owner=st.owner AND state='suspended';
                END IF;
                INSERT INTO outbox(notice_key,recipient,kind,at_time,event_id,new_owner)
                    VALUES('switch:'||rid,st.owner,'switch',current_time_utc,effective,who);
            END IF;
            UPDATE station SET owner=who,version=version+1,session_id=gen_random_uuid(),baseline=NULL
                RETURNING * INTO st;
            outcome := 'changed';
        END IF;
    ELSIF op IN ('baseline','start','return') AND st.owner IS NULL THEN outcome := 'UNBOUND';
    ELSIF op IN ('baseline','return') AND
          ((body->>'stable')::boolean IS NOT TRUE OR weight IS NULL OR weight<=0 OR weight>10000)
          THEN outcome := 'INVALID_SAMPLE';
    ELSIF op='baseline' THEN
        IF st.baseline IS NOT NULL OR EXISTS(SELECT FROM water_event WHERE owner=st.owner
            AND state IN ('collecting','suspended')) THEN outcome := 'EVENT_CONFLICT';
        ELSE
            UPDATE station SET baseline=weight RETURNING * INTO st;
            outcome := 'ready';
        END IF;
    ELSIF op='start' THEN
        IF eid IS NULL OR ev.id IS NOT NULL OR EXISTS(SELECT FROM water_event WHERE owner=st.owner
            AND state IN ('collecting','suspended')) THEN outcome := 'EVENT_CONFLICT';
        ELSIF st.baseline IS NULL THEN outcome := 'NO_BASELINE';
        ELSE
            INSERT INTO water_event(id,owner,origin_session,origin_version,before_g,started_at,state)
                VALUES(eid,st.owner,st.session_id,st.version,coalesce((body->>'weight_before_g')::numeric,st.baseline),current_time_utc,'collecting');
            UPDATE station SET baseline=NULL RETURNING * INTO st;
            outcome := 'collecting';
        END IF;
    ELSIF op='return' THEN
        IF ev.owner IS DISTINCT FROM st.owner OR ev.state NOT IN ('suspended','collecting')
            THEN outcome := 'EVENT_CONFLICT';
        ELSE
            UPDATE water_event SET state='completed',after_g=weight WHERE id=eid;
            UPDATE station SET baseline=weight RETURNING * INTO st;
            delta := ev.before_g-weight;
            outcome := 'baseline_only';
            IF delta >= 10 THEN  -- raw grams, inclusive, no upper bound on the difference
                INSERT INTO record(source_event_id,ml) VALUES(eid,delta);
                outcome := 'pending';
            END IF;
        END IF;
    ELSIF op IN ('continue','cancel','confirm','reject') THEN
        IF ev.owner IS DISTINCT FROM who THEN outcome := 'NOT_FOUND';
        ELSIF op IN ('continue','cancel') AND ev.state IN ('suspended','collecting') THEN
            IF op='cancel' THEN
                UPDATE water_event SET state='cancelled' WHERE id=eid;
                outcome := 'cancelled';
            ELSE outcome := ev.state;
            END IF;
        ELSIF op IN ('confirm','reject') THEN
            UPDATE record SET status=CASE WHEN op='confirm' THEN 'confirmed' ELSE 'rejected' END
                WHERE source_event_id=eid AND status='pending' RETURNING status INTO outcome;
            IF NOT FOUND THEN outcome := 'EVENT_CONFLICT'; END IF;
        ELSE outcome := 'EVENT_CONFLICT';
        END IF;
    ELSE outcome := 'INVALID_OPERATION';
    END IF;
    reply := jsonb_build_object('outcome',outcome,'owner',st.owner,'version',st.version,
        'session_id',st.session_id,'ready',st.baseline IS NOT NULL);
    -- Capture both views under the station lock, before saving the replay result.
    IF body->>'view'='scales' AND op IN ('status','switch') THEN
        reply := scale_snapshot(st, who, outcome, current_time_utc);
    END IF;
    IF who='worker' THEN
        SELECT id INTO effective FROM water_event WHERE owner=st.owner AND state IN ('suspended','collecting');
        reply := reply || jsonb_build_object('open_event_id',effective,'baseline_g',st.baseline);
    END IF;
    IF op<>'status' THEN INSERT INTO receipt VALUES(rid,who,body,reply); END IF;
    RETURN reply;
END $$;
REVOKE ALL ON FUNCTION operate(text,uuid,jsonb,timestamptz) FROM PUBLIC;

ALTER TABLE water_event ADD COLUMN observed_at timestamptz, ADD COLUMN returned_at timestamptz;
CREATE TABLE worker_receipt (
    operation text, key_id uuid, payload jsonb NOT NULL, response jsonb NOT NULL,
    PRIMARY KEY(operation,key_id)
);

CREATE FUNCTION sensor(op text, payload jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path=h4_lab,pg_catalog AS $$
DECLARE
    st station%ROWTYPE;
    ev water_event%ROWTYPE;
    prior worker_receipt%ROWTYPE;
    eid uuid := (payload->>'event_id')::uuid;
    key_id_ uuid := coalesce((payload->>'request_id')::uuid,eid);
    observed timestamptz := (payload->>'observed_at')::timestamptz;
    w numeric := coalesce(payload->>'weight_g',payload->>'weight_after_g')::numeric;
    answer jsonb;
    result jsonb;
    rec jsonb;
    args jsonb;
BEGIN
    IF op NOT IN ('binding','event','start','complete','baseline')
       OR payload->>'device_id' IS DISTINCT FROM 'water_scale_01' THEN RAISE EXCEPTION 'DEVICE_DENIED'; END IF;
    SELECT * INTO STRICT st FROM station FOR UPDATE;
    PERFORM operate('worker',gen_random_uuid(),'{"action":"status"}');
    IF op='binding' THEN
        RETURN jsonb_build_object('state',CASE WHEN st.owner IS NULL THEN 'unbound' ELSE 'active' END,
            'owner_id',(SELECT app_user_id FROM member WHERE id=st.owner),
            'session_id',st.session_id,'session_version',st.version);
    END IF;
    IF op<>'event' THEN
        SELECT * INTO prior FROM worker_receipt WHERE operation=op AND key_id=key_id_;
        IF FOUND THEN
            IF prior.payload<>payload THEN RETURN '{"error":"IDEMPOTENCY_CONFLICT"}'; END IF;
            RETURN prior.response;
        END IF;
    END IF;
    SELECT * INTO ev FROM water_event WHERE id=eid;
    IF op='event' THEN
        IF ev.id IS NULL THEN RETURN '{"error":"NOT_FOUND"}'; END IF;
        RETURN jsonb_build_object('event_id',eid,'state',ev.state,'status',ev.state,
            'session_id',ev.origin_session,'session_version',ev.origin_version,
            'weight_before_g',ev.before_g,'observed_at',ev.observed_at,
            'recipient_discord_id',(SELECT discord_id FROM member_identity WHERE id=ev.owner));
    END IF;
    args := jsonb_build_object('device_id','water_scale_01','version',st.version,'stable',true);
    IF op='complete' AND ev.id IS NULL THEN RETURN '{"error":"NOT_FOUND"}';
    ELSIF op='complete' AND ev.suspended_at IS NOT NULL THEN
        -- Even an old completion arriving after the owner switches back is not a baseline.
        answer := '{"outcome":"suspended"}';
    ELSIF st.owner IS NULL THEN answer := '{"error":"UNBOUND"}';
    ELSIF op IN ('start','baseline') AND (payload->>'expected_version')::bigint IS DISTINCT FROM st.version
       THEN answer := '{"error":"VERSION_CONFLICT"}';
    ELSIF op='start' THEN
        IF (payload->>'expected_session_id')::uuid IS DISTINCT FROM st.session_id THEN
            answer := '{"error":"VERSION_CONFLICT"}';
        ELSE
            result := operate('worker',gen_random_uuid(),args||jsonb_build_object(
                'action','start','event_id',eid,'weight_before_g',payload->'weight_before_g'));
            IF result->>'outcome'='collecting' THEN
                UPDATE water_event SET observed_at=observed WHERE id=eid;
                answer := jsonb_build_object('event_id',eid,'device_id',payload->>'device_id',
                    'event_type','drink_candidate','session_id',st.session_id,'session_version',st.version,
                    'state','collecting','status','collecting','weight_before_g',payload->'weight_before_g',
                    'observed_at',observed);
            END IF;
        END IF;
    ELSE
        IF op='baseline' THEN
            SELECT * INTO ev FROM water_event WHERE owner=st.owner AND state='suspended';
            eid := ev.id;
        END IF;
        IF eid IS NULL THEN
            result := operate('worker',gen_random_uuid(),args||jsonb_build_object('action','baseline','grams',w));
            IF result->>'outcome'='ready' THEN answer := '{"resumed":null}'; END IF;
        ELSIF ev.state NOT IN ('collecting','suspended') OR ev.owner<>st.owner THEN
            answer := '{"error":"EVENT_CONFLICT"}';
        ELSIF observed<ev.observed_at THEN
            answer := '{"error":"INVALID_SAMPLE"}';
        ELSE
            result := operate('worker',gen_random_uuid(),args||jsonb_build_object(
                'action','return','event_id',eid,'grams',w));
            IF result->>'outcome' IN ('pending','baseline_only') THEN
                UPDATE water_event SET returned_at=observed WHERE id=eid;
                SELECT jsonb_build_object('record_id',r.id,'amount_ml',r.ml,
                    'recipient_discord_id',m.discord_id) INTO rec
                    FROM record r JOIN member_identity m ON m.id=ev.owner WHERE r.source_event_id=eid;
                IF op='baseline' THEN
                    answer := jsonb_build_object('resumed',rec||jsonb_build_object('event_id',eid));
                ELSIF rec IS NOT NULL THEN answer := rec||'{"outcome":"pending"}'::jsonb;
                ELSE answer := jsonb_build_object('outcome','no_record','reason',
                    CASE WHEN ev.before_g<=w THEN 'refill' ELSE 'out_of_range' END);
                END IF;
            END IF;
        END IF;
    END IF;
    IF answer IS NULL THEN answer := jsonb_build_object('error',result->>'outcome'); END IF;
    INSERT INTO worker_receipt VALUES(op,key_id_,payload,answer);
    RETURN answer;
END $$;
REVOKE ALL ON FUNCTION sensor(text,jsonb) FROM PUBLIC;
COMMIT;
