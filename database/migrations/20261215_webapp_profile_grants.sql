-- 2026-12-15 Web App：允許後端（service_role）修改身高／體重與飲水目標
-- 背景：PUT /app/api/profile 回 403。後端金鑰原本只有讀取與既有流程所需的寫入權限。
-- 原則：只開這個功能需要的最小權限。

-- app_users：只允許更新身高、體重兩個欄位（不能改 discord_user_id、display_name）
GRANT UPDATE (height_cm, weight_kg) ON public.app_users TO service_role;

-- daily_goals：飲水目標以 upsert 寫入（user_id, goal_date 唯一）
GRANT INSERT, UPDATE ON public.daily_goals TO service_role;
