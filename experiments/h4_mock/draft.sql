-- Disposable PostgreSQL sandbox only. Deliberately fail if the schema already exists.
BEGIN;
CREATE SCHEMA h4_demo;
REVOKE ALL ON SCHEMA h4_demo FROM PUBLIC;
CREATE TABLE h4_demo.station (
    id uuid PRIMARY KEY,
    version bigint NOT NULL DEFAULT 0 CHECK (version >= 0)
);
CREATE TABLE h4_demo.member (
    station_id uuid REFERENCES h4_demo.station,
    actor uuid NOT NULL,
    PRIMARY KEY (station_id, actor)
);
CREATE TABLE h4_demo.device (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES h4_demo.station,
    kind text NOT NULL CHECK (kind IN ('water','food')),
    UNIQUE (station_id, kind), UNIQUE (station_id, id)
);
CREATE TABLE h4_demo.session (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    station_id uuid NOT NULL,
    actor uuid NOT NULL,
    version bigint NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    FOREIGN KEY (station_id, actor) REFERENCES h4_demo.member,
    UNIQUE (station_id, version), UNIQUE (station_id, id, version, actor)
);
CREATE UNIQUE INDEX one_active ON h4_demo.session(station_id) WHERE ended_at IS NULL;
CREATE TABLE h4_demo.event (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL,
    device_id uuid NOT NULL,
    session_id uuid NOT NULL,
    version bigint NOT NULL,
    actor uuid NOT NULL,
    state text NOT NULL DEFAULT 'collecting' CHECK (state IN ('collecting','completed','cancelled','expired')),
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (station_id, device_id) REFERENCES h4_demo.device(station_id,id),
    FOREIGN KEY (station_id, session_id, version, actor) REFERENCES h4_demo.session(station_id,id,version,actor)
);
CREATE UNIQUE INDEX one_collecting ON h4_demo.event(device_id) WHERE state='collecting';
CREATE TABLE h4_demo.request (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL,
    actor uuid NOT NULL,
    expected bigint NOT NULL,
    releasing boolean NOT NULL,
    result jsonb NOT NULL,
    FOREIGN KEY (station_id, actor) REFERENCES h4_demo.member
);

-- Trusted backend supplies actor. All event writers must lock the same station first.
CREATE FUNCTION h4_demo.change_binding(s uuid, who uuid, expected_version bigint,
                                       rid uuid, release_requested boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
DECLARE
    v bigint;
    current_actor uuid;
    old h4_demo.request%ROWTYPE;
    outcome text;
    reply jsonb;
BEGIN
    IF expected_version IS NULL OR expected_version < 0 OR rid IS NULL OR release_requested IS NULL THEN
        RAISE EXCEPTION 'INVALID_PAYLOAD';
    END IF;
    SELECT version INTO v FROM h4_demo.station WHERE id=s FOR UPDATE;
    IF NOT FOUND OR NOT EXISTS (SELECT FROM h4_demo.member WHERE station_id=s AND actor=who) THEN
        RAISE EXCEPTION 'FORBIDDEN';
    END IF;
    SELECT * INTO old FROM h4_demo.request WHERE id=rid;
    IF FOUND THEN
        IF (old.station_id,old.actor,old.expected,old.releasing)
            IS DISTINCT FROM (s,who,expected_version,release_requested) THEN
            RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
        END IF;
        RETURN old.result;
    END IF;
    SELECT actor INTO current_actor FROM h4_demo.session WHERE station_id=s AND ended_at IS NULL;
    UPDATE h4_demo.event SET state='expired'
        WHERE station_id=s AND state='collecting' AND expires_at<=clock_timestamp();
    IF expected_version<>v THEN outcome := 'VERSION_CONFLICT';
    ELSIF release_requested AND current_actor IS DISTINCT FROM who THEN RAISE EXCEPTION 'FORBIDDEN';
    ELSIF NOT release_requested AND current_actor=who THEN outcome := 'unchanged';
    ELSIF EXISTS (SELECT FROM h4_demo.event WHERE station_id=s AND state='collecting') THEN
        outcome := 'MEASUREMENT_IN_PROGRESS';
    ELSE
        UPDATE h4_demo.session SET ended_at=clock_timestamp() WHERE station_id=s AND ended_at IS NULL;
        UPDATE h4_demo.station SET version=version+1 WHERE id=s RETURNING version INTO v;
        IF release_requested THEN outcome := 'released';
        ELSE
            INSERT INTO h4_demo.session(station_id,actor,version) VALUES(s,who,v);
            outcome := 'changed';
        END IF;
    END IF;
    reply := jsonb_build_object('outcome',outcome,'version',v,'request_id',rid);
    INSERT INTO h4_demo.request VALUES(rid,s,who,expected_version,release_requested,reply);
    RETURN reply;
END $$;
REVOKE ALL ON FUNCTION h4_demo.change_binding(uuid,uuid,bigint,uuid,boolean) FROM PUBLIC;
COMMIT;
