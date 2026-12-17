# H4 欄位對應與上線前核對表

供 pi 審查 [20261216_h4_sessions.sql](migrations/20261216_h4_sessions.sql)。現行欄位依 [API](../backend/api/app.py) 和 [Web Session](../backend/api/webapp.py) 整理。Repo 未附正式庫完整 DDL，型別、預設值、索引與 RLS 仍須由 pi 在受控環境核對。[本機替身](../experiments/h4_v2/legacy_fixture.sql) 只用合成資料，禁止用來建立正式表。

C6 的 [增量 migration](migrations/20261218_h4_binding_owner_day.sql) 依賴 h4_sessions 和 h4_food_binding_read。依序套用，避免舊版 binding 覆寫新函式。僅替換三個函式，保留原權限。

## 既有資料

| Web、Receiver 或 Worker 欄位 | PostgreSQL 欄位與本機型別 | 規則與核對點 |
| --- | --- | --- |
| 簽章 Session 的 uid、owner.id | public.app_users.id uuid | Web 取本人，須列於 h4.members。無 uid 不回退至其他身分 |
| Worker binding.owner_id | h4.binding.owner_id → public.app_users.id uuid | 兩秤目前共用的主人，未綁定為 null。不可取代事件開始時固定的 owner，也不用作身分驗證。 |
| discord_user_id、recipient_discord_id | public.app_users.discord_user_id text | 已驗簽的 Receiver 傳入本人 ID。欄位允許 NULL，成員須另核對有唯一、非空的數字字串，確認私訊依事件主人查找 |
| owner.name | public.app_users.display_name text | 成員需有非空名稱，名稱可重複 |
| device_id 字串 | public.devices.device_name、device_type text → devices.id | 寫入時須恰有一筆 water_scale_01 / water_scale。SQL 沿用 id 的實際型別，本機為 UUID。忽略 current_user_id，未更新 devices |
| record_id | public.water_records.id uuid | 由既有預設值產生。確認／拒絕仍走既有流程 |
| 拿起時的主人、實體裝置 | water_records.user_id、device_id uuid | 取 h4.water_events.owner_id 及 devices.id，不能使用放回時的登入者 |
| event_id | water_records.source_event_id uuid **新增** | 可空、唯一、外鍵指向 h4.water_events.id。舊資料與手動紀錄維持 NULL，不回填 |
| 同一個 event_id | water_records.sensor_event_id uuid 既有 | 新紀錄同時填入，沿用舊防重索引。預檢接受有效且唯一鍵僅為 sensor_event_id 的完整索引，或條件恰為 `sensor_event_id IS NOT NULL` 的部分唯一索引。保留原索引，不依賴名稱 |
| 原始克數 | water_records.weight_before_g、weight_after_g numeric(10,2) | h4.water_events 保留原始讀值，寫入 water_records 時才各自取至小數兩位 |
| amount_ml | water_records.amount_ml numeric(10,2) | 以未取整的原始差值 ≥ 10 判定，無 500 上限。RPC 回傳實際入庫值，不能用已取整的兩個重量重算 |
| 來源、狀態、時間 | water_records.source、status、recorded_at、created_at | 寫入 sensor、pending。兩個時間欄位依原預設值 now()，核對其餘必填欄、觸發器和時間語意 |

## 新增的私有 h4 schema

| 表 | 欄位 | 用途 |
| --- | --- | --- |
| members | user_id uuid PK → app_users.id | pi 維護白名單。初始空白，先確認成員身分與 Discord 對應，換下目前使用者後才能移除其成員資格 |
| binding | singleton、owner_id、version bigint、session_id uuid、started_at timestamptz、baseline_g numeric | 唯一場域，初始未綁定、版本 0。兩台秤共用，基準只屬水秤 |
| water_events | id、owner_id、origin_session、origin_version、before_g、observed_at、started_at | 拿起時固定主人、版本、前重與觀測時間。started_at 為資料庫接收時間。每人最多一筆進行中或暫停事件 |
| water_events | state、suspended_at、after_g、returned_at | 暫停後只接受換回本人的新基準。台北跨日未恢復為 incomplete，不建立飲水紀錄 |
| receipts | (operation, request_id) PK、actor_id、payload、response | switch、baseline 用 request_id，start、complete 用 event_id。重送回原結果，變更內容或換人重用 ID 回 409。資料含個人資訊，限制存取並另訂保留期 |
| outbox | notice_key PK、recipient、kind、at_time、event_id、new_owner、delivered_at | 換人與拿起滿十分鐘提醒去重。只有 collecting 可提醒。此版只入列，送達、確認回寫與排程須另行對接 |

## RPC 與最小權限

沿用 db_request 與 Supabase secret，以 POST 呼叫 /rest/v1/rpc/ 下列函式。每次請求一筆交易。私有 h4 不加入 PostgREST 暴露清單。瀏覽器、Worker、Discord 使用 [HTTP 契約](../contracts/h4-scales.md)，不得持有 service_role 金鑰。

| public 函式 | 參數 | 行為 |
| --- | --- | --- |
| h4_status | p_uid uuid、p_did text、p_device_id text | 身分二選一，裝置可空。STABLE 唯讀，不鎖列 |
| h4_switch | p_uid、p_did、p_request_id uuid、p_expected_version bigint | 鎖唯一綁定列，同交易處理切換、暫停、通知與重送 |
| h4_sensor_read | p_op text、p_payload jsonb | binding 或 event，唯讀 |
| h4_sensor_write | 同上 | start、complete 或 baseline，使用 Worker 契約加上路徑中的裝置或事件 ID |
| h4_tick | 無 | 受信任排程觸發跨日清理及提醒入列，未開放前端路由 |

所有函式均為 SECURITY INVOKER，固定 search_path，撤銷 PUBLIC、anon、authenticated 執行權。service_role 取得私有 schema USAGE 及上述函式和必要 helper 的 EXECUTE。授權以 migration 末段為準。

- members 只讀。binding 可讀，僅更新主人、版本、session、開始時間及基準。water_events 可讀、新增開始快照，僅更新狀態與放回／暫停欄位。receipts 只能讀、新增。outbox 只能新增通知欄位與讀取去重鍵。
- app_users、devices 只增加對應欄位查詢權。water_records 只增加 id、amount_ml 查詢及上表列出的九個寫入欄位。不授予 DELETE、TRUNCATE，不變更既有 RLS、擁有者或舊授權。service_role 是受信任後端角色，INVOKER 所需的底層權限也能直接使用。
- 既有表級權限可能涵蓋新欄位。上線前核對所有繼承權限、RLS、序列與預設授權，確認一般角色不能直接寫入歸屬欄位。預檢只檢查必要欄位存在、app_users.id 型別與 sensor_event_id 唯一索引。

## 交付與切回

1. 由 pi 在隔離副本先核對以上條件、備份並演練。migration 只能套用一次，遇錯整筆回滾。新增唯一欄位會鎖表，需安排維護時段。不要套用 experiments 下的 SQL。
2. 核准後才由 pi 維護成員，核對水秤和時鐘同步，配置受信任排程及通知派送。未完成前請保留原入口。
3. 可選用 backend/api/Dockerfile.h4，以 API_IMAGE 指向既有 API 映像、backend/api 作建置目錄，啟動 h4_entry:app。保留原環境變數，設定精確 WEBAPP_ORIGIN，Session 密鑰至少 32 字元且與兩把服務金鑰不同。無需 PostgreSQL 密碼或新 Python 套件。內部路徑只允許可信服務連線。
4. 切換前暫停舊 Worker 並核對未結事件，避免新舊流程雙寫。舊端點仍保留，禁止同時送件。若需切回，先停止新寫入、核對待確認與暫停事件及舊裝置綁定，再復用 app:app 和原 Worker，保留新表與紀錄供對帳。
