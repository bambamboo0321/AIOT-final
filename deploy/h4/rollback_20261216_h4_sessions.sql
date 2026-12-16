-- 回滾 database/migrations/20261216_h4_sessions.sql（只在 H4 必須撤下時使用）
-- 會刪除 h4 schema 內所有資料（綁定、水秤事件、通知、冪等紀錄）與 water_records.source_event_id 欄位。
-- 既有 water_records 的列不會被刪除；只是失去與 h4 事件的對應。執行前先停新 Worker、改回舊流程。
BEGIN;
SET LOCAL lock_timeout = '3s';
DROP FUNCTION IF EXISTS public.h4_status(uuid,text,text),
                        public.h4_switch(uuid,text,uuid,bigint),
                        public.h4_sensor_read(text,jsonb),
                        public.h4_sensor_write(text,jsonb),
                        public.h4_tick();
ALTER TABLE public.water_records DROP COLUMN IF EXISTS source_event_id;
DROP SCHEMA IF EXISTS h4 CASCADE;
NOTIFY pgrst, 'reload schema';
COMMIT;
