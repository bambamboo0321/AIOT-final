-- Isolated test schema only. Load after draft.sql.
BEGIN;
CREATE TABLE h4_demo.discord_prompt (
    interaction_id text PRIMARY KEY,
    token uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    station_id uuid NOT NULL,
    actor uuid NOT NULL,
    action text NOT NULL CHECK (action IN ('switch-user','release-scale')),
    version bigint NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '60 seconds',
    result text,
    FOREIGN KEY (station_id,actor) REFERENCES h4_demo.member
);
COMMIT;
