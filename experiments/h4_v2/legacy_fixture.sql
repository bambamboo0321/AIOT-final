-- Disposable cluster only. Synthetic legacy contract, not a production schema dump.
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE ROLE authenticator LOGIN NOINHERIT;
GRANT anon,authenticated,service_role TO authenticator;
CREATE TABLE public.app_users(id uuid PRIMARY KEY, discord_user_id text UNIQUE, display_name text);
CREATE TABLE public.devices(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), device_name text,
    device_type text, current_user_id uuid);
CREATE TABLE public.water_records(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid REFERENCES public.app_users, device_id uuid REFERENCES public.devices,
    sensor_event_id uuid UNIQUE, source text, status text, amount_ml numeric,
    weight_before_g numeric, weight_after_g numeric, created_at timestamptz DEFAULT now());
INSERT INTO public.app_users SELECT ('00000000-0000-4000-8000-00000000000'||n)::uuid,
    '10000000000000000'||n,'測試使用者 '||n FROM generate_series(1,4) n;
INSERT INTO public.devices(device_name,device_type) VALUES ('water_scale_01','water_scale');
INSERT INTO public.water_records(user_id,source,status,amount_ml)
    SELECT id,'manual','confirmed',100 FROM public.app_users LIMIT 1;
-- Model permissive public-schema function defaults.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon,authenticated;
