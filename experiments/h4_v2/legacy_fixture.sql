-- Disposable cluster only. Synthetic legacy contract, not a production schema dump.
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE ROLE authenticator LOGIN NOINHERIT;
GRANT anon,authenticated,service_role TO authenticator;
CREATE TABLE public.app_users(id uuid PRIMARY KEY, discord_user_id text UNIQUE, display_name text NOT NULL);
CREATE TABLE public.devices(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), device_name text UNIQUE NOT NULL,
    device_type text NOT NULL CHECK (device_type IN ('water_scale','food_scale')),
    current_user_id uuid REFERENCES public.app_users);
CREATE TABLE public.water_records(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.app_users, device_id uuid REFERENCES public.devices,
    sensor_event_id uuid,
    source text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','sensor')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','rejected')),
    amount_ml numeric(10,2) NOT NULL CHECK (amount_ml > 0),
    weight_before_g numeric(10,2), weight_after_g numeric(10,2),
    recorded_at timestamptz NOT NULL DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX idx_water_sensor_event_id ON public.water_records (sensor_event_id)
    WHERE sensor_event_id IS NOT NULL;
INSERT INTO public.app_users SELECT ('00000000-0000-4000-8000-00000000000'||n)::uuid,
    '10000000000000000'||n,'測試使用者 '||n FROM generate_series(1,4) n;
INSERT INTO public.devices(device_name,device_type) VALUES ('water_scale_01','water_scale');
INSERT INTO public.water_records(user_id,source,status,amount_ml)
    SELECT id,'manual','confirmed',100 FROM public.app_users LIMIT 1;
-- Model permissive public-schema function defaults.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon,authenticated;
