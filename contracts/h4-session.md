# H4 雙秤共用 Session 與事件歸屬 v0.2

2026-12-15 · pi-57 依 pi 的 D1–D7 決議整理。D3 待 pi-an 回覆。本文為對接規格，尚未部署。舊版 Mock、120 秒作廢和量測中禁止切換的測試只供歷史比較。

## 決議

| 編號 | 政策 |
|---|---|
| D1 | 一場域兩秤。pi 以 SQL 維護 pi、pi-an、pi-57、T1–T5 的成員資格。登入不自動授權。 |
| D2 | 量測中也能立即切換為本人，不回 MEASUREMENT_IN_PROGRESS。每次實際換人通知前任，含新主人、時間及暫停事件 ID 或「無」。 |
| D3 | pi-an 決定食物期限、暫停續用或取消重 Tare。暫不實作食物事件終態，舊樣本不得跨人。 |
| D4 | 水秤拿起時固定歸屬，滿 10 分鐘提醒，不自動作廢。當日未恢復的暫停事件才標未完成。 |
| D5 | 秤重以 source_event_id 唯一對應事件。手動紀錄依登入者。 |
| D6 | PostgreSQL function 在單一交易寫入。Pi 可信 gateway 使用一把 Worker 金鑰和 device_id 白名單，核對場域及裝置種類。 |
| D7 | MVP 僅 Discord /switch-user、/scale-status。Web 按鈕延後，舊展示的釋放指令不在本次範圍。 |

## 交易與身分

Discord 驗簽後從本人身分映射 app_users.id，再驗場域成員，不接受代選。查詢、提醒回覆及確認依可信身分與原 owner 授權，與秤的綁定分開。狀態只顯示兩秤共用人、版本和就緒狀態。

一列場域綁定為唯一來源。切換、start、放回、提醒、取消、日結都先鎖場域。換人須同交易建立新 session UUID、version 加一、暫停原事件、清空基準、保存通知與冪等結果。失敗全部回滾。同人重選不重建基準或重發通知。同 request_id 同內容先回歷史結果，內容不同拒絕，UI 再讀最新狀態。相同版本並發只有一人成功，另一人收到 VERSION_CONFLICT 後重新操作。pi 在提交後派送通知，依唯一鍵重試，不重做切換。

## 水秤生命週期

1. 換人後忽略舊版本、空秤、過渡及不穩樣本。由 Worker 辨識新主人放杯，第一個穩定值成為基準。無基準不得 start。歸屬不明的輸入隔離，不能依接收時的使用者補寫。
2. 偵測拿起時固定 event_id、device_id、owner、原 session_id/version、前重及起點。換人時 collecting → suspended，不使用下一人的任何讀值。多人可各自有暫停事件，均不擋換人。
3. 正常放回或當日原主人換回後放回，核對當前版本、原 event_id、主人和穩定放杯訊號。原始 session 快照不變。取第一個穩定值為新基準。前重減放回重量大於零時按 1 g 約 1 mL 建唯一 pending，Discord 送原主人確認／拒絕。超出允許範圍回 out_of_range，實際門檻待 pi 確認。差值 ≤ 0 僅更新基準。所有感測紀錄均須本人確認。
4. 拿起滿 10 分鐘未放回，發給本人「還在用嗎？」與「還在用／取消這次」。只提醒 collecting，首次到期提醒一次。還在用保留狀態，取消不建紀錄。按鈕核對 owner 及狀態，不反轉終態。
5. 水秤日從 Asia/Taipei 04:00 起，到隔天 04:00 前為止。依 suspended_at 判定，台北時間減 4 小時再取日期。跨午夜可恢復。到下一個 04:00，事件查詢立即回 incomplete，狀態查詢隱藏該暫停事件。兩者均唯讀，由 h4_tick 或下一次換人、感測寫入落實日結。collecting 不因跨日或滿 10 分鐘作廢。
6. 14:02 U1 拿起前 450 g。14:05 U2 接手並建立自己基準，通知 U1。15:10 U1 換回，通知 U2，放回 300 g，得到待確認 150 mL，新基準 300 g。

## 介面提案與邊界

- status / switch 使用可信 actor、request_id、expected_version，回傳版本、session、基準就緒狀態。版本衝突、事件不符或未就緒回 409，未認證 401、無權限 403、錯誤欄位 422。503 或回應遺失重用原 ID。
- Worker baseline / start / return 帶裝置、版本、唯一請求、事件 ID（如適用）、穩定旗標與重量 g。tick 處理提醒與日結。continue / cancel / confirm / reject 限本人。保存時間用 UTC。
- 正式水秤仍按接收時身分寫入。須先與 pi 對齊 Worker、舊佇列隔離、通知派送及正式 schema。不得直接部署實驗版本。

## Worker 介面（pi 補充，12/15）

沿用 X-SmartIntake-Sensor-Key 加 device_id 白名單。Worker 每 5 秒 GET binding，若版本不同，捨棄舊版計算中的樣本，進入重新取基準。

- C6 讓 Worker 以 owner_id 比對個人基準。依 PR #52，穩定重量與本人上次基準相差 ≤ 2 g 時可直接建立基準，下一次拿起計入事件。缺少 owner_id、無本人基準或無法認回時，秤上有舊杯就先等杯子拿走。此時首次拿起僅移除舊杯，不送 start。之後第一個穩定放杯值送 baseline。
- 換人時杯已離秤，直接等下一個穩定放杯值送 baseline。若有原主人暫停事件，同交易恢復計算。未取得基準前不得開始新事件。
- start、complete、baseline 的重試保留原 ID、原時間及內容，按操作分開去重。相同請求返回原結果，即使後來已換人。重送回覆不代表當前綁定。不同內容重用 ID 回 409。時間戳使用含時區 ISO 8601。

| Method / Path | 內容與回應 |
|---|---|
| GET /internal/sensor/devices/{device_id}/binding | state、session_id、session_version、owner_id。兩秤共用目前綁定的 app_users.id（UUID），未綁定時 owner_id 與 session_id 均為 null，版本為 0。 |
| POST /internal/sensor/events/start | event_id、device_id、event_type=drink_candidate、expected_session_id、expected_version、weight_before_g、observed_at。201 事件快照；409 UNBOUND／VERSION_CONFLICT。防呆：基準未取得回 409 NO_BASELINE。 |
| POST /internal/sensor/events/{event_id}/complete | weight_after_g、observed_at。pending 帶 record_id、amount_ml、recipient_discord_id；suspended 不採用舊重量；no_record 帶 refill 或 out_of_range。已取消回 409 EVENT_CONFLICT，Worker 重新取基準，見[取消契約](h4-notifications.md#5-取消後放回杯子worker-8f6efaa)。 |
| POST /internal/sensor/devices/{device_id}/baseline | request_id、expected_version、weight_g、observed_at。resumed 為 null，或含 event_id、record_id、amount_ml、recipient_discord_id 的物件。恢復無有效差值仍更新基準。 |
| GET /internal/sensor/events/{event_id} | 狀態與原主人 recipient_discord_id。超過 10 分鐘由 Worker 查詢後提醒。 |

Worker 依回覆向原主人送確認私訊，依 record_id 去重；提醒依 event_id 去重。Discord Receiver 處理換人通知、提醒按鈕與確認互動。新流程上線後由 pi 停用 /internal/sensor/water-event-for-discord，避免雙寫。正式切換前保持原狀。

## 驗收矩陣（尚待驗收）

| ID | 情境 | 預期 |
|---|---|---|
| H4-01 | 三人逐一切換，每人各產生兩秤事件 | 3×2 共 6 筆 owner 正確，兩秤 binding/version 一致 |
| H4-02 | U1→U2→U1 | session ID 每次不同，version 單調遞增 |
| H4-03 | 初始未綁定 | 兩秤不能開始個人量測 |
| H4-04 | 同人重複切換 | no-op，版本不增加 |
| H4-05 | 兩人以相同版本並發切換 | 一人成功、另一人 409，無部分更新 |
| H4-06 | U1 拿杯，U2 接手 | 立即成功，U1 事件 suspended，保留 owner 與前重，通知 U1；U2 等新基準 |
| H4-07 | start 與換人並發 | start 先取得鎖則建立後暫停；換人先提交則拒絕舊版 start，不能把同一次拿起重送給新人 |
| H4-08 | 雙秤同時量測後換人 | 兩秤同步換人，水事件暫停，食物舊樣本隔離，終態待 D3 |
| H4-09 | U1 完成 pending 後換 U2，U1 再確認 | 紀錄仍屬 U1；U2 讀取／確認被拒 |
| H4-10 | 重複切換請求及提交後斷線 | 同 request 回原結果，版本只增一次；UI GET 最新狀態 |
| H4-11 | 同 request/event ID 換內容或 actor/device | 拒絕，不覆寫原資料，不洩漏他人結果 |
| H4-12 | start 重送 | 同事件、同起點，不延後提醒 |
| H4-13 | complete 並發／重送／切換後重送 | 同 record ID，只建一筆，owner 固定 |
| H4-14 | 拿起後 599、600、601 秒 | 首次滿 10 分鐘提醒本人一次，不作廢。還在用保留，取消不建紀錄 |
| H4-15 | 無起點或舊版本讀值 | 拒絕或隔離，不得變更新基準 |
| H4-16 | cancel 與 complete 並發 | 取消先完成則 complete 回 409 EVENT_CONFLICT，重新取基準後才計下一次。放回先完成則取消回 409 EXPIRED |
| H4-17 | 交易每個寫入階段失敗／程序重啟 | 全部回滾或完整提交，無半份 binding／record |
| H4-18 | DB 不可用／裝置離線／通知失敗 | 不假成功，權威狀態可恢復查詢；讀值可繼續但不亂建紀錄 |
| H4-19 | 冒名、非成員、錯誤金鑰或非白名單裝置 | 拒絕，綁定與紀錄不變 |
| H4-20 | 切換後三人的 Web／Discord／Agent 查詢 | 始終按查詢者隔離，不按 active user 查資料 |
| H4-21 | 舊版確認按鈕、重送、較舊回應晚到 | 過期拒絕，重送冪等，UI 不倒退版本 |
| H4-22 | 換人後新基準與 Tare | 立即換人，忽略不穩或舊版本樣本，新主人第一個穩定放杯值才可作基準。食物 Tare 等 D3 |
| H4-23 | 暫停→恢復計算 | U1 450 g 拿起，換 U2 再換回，U1 放回 300 g。只建一筆 U1 pending 150 mL，新基準 300 g |
| H4-24 | 差值 ≤ 0 | 分測 450→450 及 450→500 g，不建紀錄，新基準分別為 450 和 500 g |
| H4-25 | 當天未恢復 | 03:59:59 仍可恢復，04:00 前一水秤日的 suspended 標 incomplete，次日換回或補送不可復活，無紀錄 |
| H4-26 | 換人後移除舊杯不計 | 分測舊杯在秤上及已拿起。前者先移除舊杯且不建事件，後者直接等待放杯。首次穩定放杯作新基準或完成暫停事件，下一次拿起才可 start。 |

12/16–18 pi-57 資料表、RPC、API。12/17–19 pi 處理水秤 Worker 與通知，pi-an 對接食物秤。12/20 依 [實機 E3](../experiments/E3-field.md) 驗收；仍不穩定改以 Mock 與模擬展示。12/23 截止。
