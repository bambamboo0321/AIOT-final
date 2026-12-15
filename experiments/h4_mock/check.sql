-- Run after draft.sql in an isolated test database.
BEGIN;
DO $$
DECLARE
    s uuid := gen_random_uuid();
    a uuid := gen_random_uuid();
    b uuid := gen_random_uuid();
    d uuid := gen_random_uuid();
    r uuid := gen_random_uuid();
    first_result jsonb;
BEGIN
    INSERT INTO h4_demo.station(id) VALUES(s);
    INSERT INTO h4_demo.member VALUES(s,a),(s,b);
    INSERT INTO h4_demo.device VALUES(d,s,'water');
    first_result := h4_demo.change_binding(s,a,0,r);
    ASSERT first_result->>'outcome'='changed';
    ASSERT h4_demo.change_binding(s,b,0,gen_random_uuid())->>'outcome'='VERSION_CONFLICT';
    INSERT INTO h4_demo.event(id,station_id,device_id,session_id,version,actor,expires_at)
        SELECT gen_random_uuid(),s,d,id,version,actor,clock_timestamp()+interval '1 minute'
        FROM h4_demo.session WHERE station_id=s;
    ASSERT h4_demo.change_binding(s,b,1,gen_random_uuid())->>'outcome'='MEASUREMENT_IN_PROGRESS';
    UPDATE h4_demo.event SET expires_at=clock_timestamp() WHERE station_id=s;
    ASSERT h4_demo.change_binding(s,b,1,gen_random_uuid())->>'version'='2';
    ASSERT h4_demo.change_binding(s,a,0,r)=first_result;
    ASSERT (SELECT actor=b FROM h4_demo.session WHERE station_id=s AND ended_at IS NULL);
    ASSERT (SELECT actor=a AND state='expired' FROM h4_demo.event WHERE station_id=s);
    ASSERT h4_demo.change_binding(s,b,2,gen_random_uuid(),true)->>'outcome'='released';
    ASSERT NOT EXISTS(SELECT FROM h4_demo.session WHERE station_id=s AND ended_at IS NULL);
END $$;
ROLLBACK;
