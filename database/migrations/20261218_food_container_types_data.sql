-- 2026-12-18 H3：food_container_types 的第一批資料（pi-an 實測）。
-- 資料，不是結構；food_container_types 由 20261217_food_records.sql 建立。
-- 動正式資料庫前先開 PR、審過再由 pi 執行。可重跑：名稱已存在就略過，不覆寫。
--
-- 量測（2026-12-17，食物秤 food_scale_01，歸零前，每種 1 個容器、量 3 次，每次前後都讀空秤）：
--   塑膠盒：扣空秤後 14.2／15.7／15.0 g，平均 15.0 g（第 2 次當時空秤尚未穩定，較不可靠）
--   木盒　：扣空秤後 71.4／71.5／71.4 g，平均 71.4 g
-- 空秤在量測期間由 −1.4 漂到 −3.1 g；塑膠盒只有約 15 g，相對誤差大，
-- 零點歸零後可重量。ref_weight_g 只是「選容器種類」時扣掉的參考值，不是精密數字。
INSERT INTO public.food_container_types (name, ref_weight_g, source) VALUES
    ('塑膠盒', 15.0, 'pi-an 實測 1 個、量 3 次，2026-12-17，歸零前，已扣空秤（空秤漂移約 1.6 g）'),
    ('木盒',   71.4, 'pi-an 實測 1 個、量 3 次，2026-12-17，歸零前，已扣空秤')
ON CONFLICT (name) DO NOTHING;
