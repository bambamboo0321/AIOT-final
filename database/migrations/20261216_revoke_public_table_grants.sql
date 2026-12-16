-- 2026-12-16 收回前端角色在舊 4 張表上的多餘權限（PR #14 留言第 3 點，pi 決定：只收回，不動資料與 RLS）
--
-- 背景：smartintake-dev 唯讀查詢（2026-12-16，pg_class.relacl）顯示，以下 4 張表的
--   anon、authenticated 各有 TRUNCATE、REFERENCES、TRIGGER、MAINTAIN（acl 字母 Dxtm）。
--   前端不直接連資料庫（一律經 FastAPI 用 service_role），這些權限用不到；其中 TRUNCATE 可一次清空整張表。
--   來源是 Supabase 為 postgres 角色設定的預設權限（ALTER DEFAULT PRIVILEGES），見檔尾「不在本檔範圍」。
--
-- 這兩個角色在這 4 張表上沒有其他表層級或欄位層級的權限，所以用 REVOKE ALL：
--   結果相同，而且在 PostgreSQL 16（沒有 MAINTAIN 這個關鍵字）也能執行。
-- 不動：資料、RLS 設定、service_role 與 postgres 的權限、其他資料表（food_catalog、h4.* 本來就沒有給前端角色）。

BEGIN;
SET LOCAL lock_timeout = '3s';

REVOKE ALL ON TABLE public.app_users, public.daily_goals, public.devices, public.water_records
    FROM anon, authenticated;

COMMIT;

-- 驗證（唯讀）：執行後應回 0 列
-- SELECT c.relname, c.relacl::text
-- FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
-- WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
--   AND (c.relacl::text LIKE '%anon=%' OR c.relacl::text LIKE '%authenticated=%');
--
-- 回復（如需要，回到執行前的狀態）：
-- GRANT TRUNCATE, REFERENCES, TRIGGER ON TABLE public.app_users, public.daily_goals,
--     public.devices, public.water_records TO anon, authenticated;
-- （PostgreSQL 17 另加 MAINTAIN）
--
-- 不在本檔範圍（待 pi 決定）：
-- 1. postgres 角色在 public 的預設權限仍會讓「之後新建的表」自動給 anon、authenticated
--    TRUNCATE／REFERENCES／TRIGGER／MAINTAIN。若要一併關掉：
--      ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
--          REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON TABLES FROM anon, authenticated;
--    （supabase_admin 的預設權限屬於 Supabase 平台，不能也不應修改。）
-- 2. service_role 在這 4 張表也有 TRUNCATE／REFERENCES／TRIGGER／MAINTAIN；food_catalog 已收回前三項，
--    但仍有 MAINTAIN（PG17 預設帶入，僅能做 VACUUM／ANALYZE 等維護，不能改資料）。
