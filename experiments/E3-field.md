# E3 三人雙秤實機驗收計畫

目標日為 2026-12-20。**尚未執行實機驗收**。依 [H4 決議](../docs/team/h4-decisions.md)、[食物紀錄契約](../contracts/food.md) 和 [雙秤切換契約](../contracts/h4-scales.md) 執行。先前的 [1,000 次 E3 模擬](h4_v2/e3_results/README.md) 與本機整合測試均另列，不併入實機分母。

## C2　現行規則與驗收範圍

- 依組長 12/17 的[分工留言](https://github.com/bambamboo0321/AIOT-final/pull/33#issuecomment-7793771349)，正式成員只有 pi、pi-an、pi-57。U1、U2、U3 是這三人的現場代號。T1–T5 已移出，不得自行加入。如需使用先問 pi，測試帳號的結果仍排除於正式 E3。
- Discord `/switch-user`、`/scale-status`、換人通知與 10 分鐘提醒已上線，參見 [部署紀錄](../deploy/h4/README.md)。本計畫逐次驗證實際送達。每人先用自己的 Discord 帳號執行 `/water today` 並確認回覆，請 pi 核對成員與註冊。查詢成功不代表兩台 Worker 已能實測。
- D3 已由 12/16 決議定案。食物秤採本人主動按「吃前記錄／吃後記錄」，不需去皮，沒有自動量測事件或暫停／恢復。吃前後可讓其他人使用，原主人換回後選原餐點完成。飲水事件仍於拿起時固定歸屬。
- 開跑前由 pi 核對兩台 Worker、API 與通知排程的實際版本。若硬體或隔離環境未就緒，改用離線演練並將實機列為未驗。所有實測資料均保存在本機私有目錄。

## 開跑前

1. 由 pi 確認可用的隔離測試場域、帳號與紀錄核對方式，pi-an 確認食物秤即時讀值。沒有隔離環境就只用合成資料演練。禁止寫入正式健康紀錄。三人只使用自己的帳號，分配 U1、U2、U3 和標識杯。真實身分對照由 pi 私下保存。
2. 每次實驗建一個新目錄。另在其中記下日期、API 與 Worker 提交、兩秤 ID、校正版本、時區、網路、組員角色與異常處理。由一人交接、一人接手、一人觀察，輪流擔任。先依計畫寫下預期歸屬，再觀察實際紀錄。
3. 三人校時。由同一台觀測端記錄送出與兩台 Worker 首次看見新綁定的時間，精確至毫秒、含時區。以兩台各自的觀測證據確認接收狀態。單看共用 API 同一筆快照無法證明兩台 Worker 已更新。透過授權的狀態查詢取得 owner，感測端 binding 只有 state、session_id 和 session_version。
4. 兩台秤先穩定，清查進行中事件。換人前記錄舊版本，換人後等兩台接收新版本。發現錯歸或他人可讀取私人紀錄，立即停止、保留去識別證據並通知 pi。即時重量公開顯示和私人飲食紀錄分開核對。

## 主測 M01–M30

初綁 U1 不計次。每輪 U1 → U2 → U3 → U1 → U3 → U2 → U1，重複 5 輪。六種有向交接各 5 次，每人接手 10 次。每次預期一筆水、一筆食物，共 60 筆。

1. 奇數輪接手者本人執行 Discord `/switch-user`，偶數輪使用 App「換成我」。每次只操作一次，隨後用 `/scale-status` 與 App 交叉核對。記錄請求、兩秤的主人、版本、session 與前任收到的私訊。通知應含接手者、時間、暫停事件或無事件。暫訂 10 秒只衡量雙秤同步，通知另記送達時間。失敗時停止該步並記錄復原。
2. 奇數輪舊杯留在秤上，換人後第一次拿走舊杯不計。偶數輪由 pi 安排穩定空秤。接手者放杯等新基準，拿起、移除約 100 g 水、放回。核對事件開始時的主人、重量、本人確認與唯一紀錄。差值達 10 g 才建紀錄。
3. 食物連容器放上秤，等本次版本的穩定讀值，在 App 記錄吃前重量。取走部分食物，使用同一容器，選原紀錄再記錄吃後重量。核對吃掉重量等於吃前減吃後，狀態為 complete，再標記品項。兩次擷取更新同一筆，無須去皮。營養計算另依 H3 驗收。
4. 每個人只查自己的清單。觀察員核對兩筆紀錄的可見者、來源及實際主人。記錄版本與裝置讀值，不把快取的主人名稱當成權威綁定。食物 API 目前核對讀值新鮮度、穩定度與 binding_version，寫入 RPC 再核對綁定者及版本。F10 的綁定開始時間欄位仍待團隊確認，本次未新增欄位。

## 換回情境 R01–R09

原主人依序 U1、U2、U3，接手者依序 U2、U3、U1。每人各測 450 → 300、450 → 450、450 → 500 g。每組先定位原主人，另計定位操作。每組 a 為交出，b 為換回，共 18 次換人。試次放在 b 步，預期主人為原主人。

1. 原主人先存食物吃前紀錄，再從 450 g 拿起水杯。接手者執行 `/switch-user`。水事件必須 suspended，保留主人及拿起前重量。接手者放自己的杯子建立基準。食物紀錄仍為 open，不會跟著水事件暫停。
2. 確認舊版本的食物讀值不會被接手者擷取。接手者不能查看或完成原主人的餐點。跨人請求的負向測試只在隔離環境以授權測試身分執行。原主人尚未換回時不能擷取吃後重量。
3. 原主人換回，依舊杯規則重新放回原杯。首個穩定值同時作為新基準及恢復重量。300 g 組預期一筆約 150 mL 的 pending，其他兩組不建紀錄。若實測未命中預定門檻，保留偏差並另列補測。原主人取得新版本的穩定食物讀值後，完成同一筆餐點，核對兩次 session 快照。共預期 3 筆水、9 筆食物。
## 另測通知與邊界情境

獨立紀錄，排除於 48 次計畫換人。僅在核准的隔離場域操作，不改系統時鐘、資料庫或服務。每種情境記錄操作者代號、事件代號、開始與回覆時間、預期與實際結果、證據和異常。未觀測的情境標「未驗」。

| 情境 | 核對重點 |
|---|---|
| 拿起滿 10 分鐘 | 只有仍在拿起中的 collecting 事件提醒本人一次。約每 60 秒排程一次，記錄延遲。按「還在使用」後正常放回。 |
| 新事件按「取消這次」 | 放回不建紀錄、不送確認。再次穩定後重取基準，下一次拿起仍可記錄。 |
| 收提醒後換人 | 原主人收到換人私訊。舊按鈕失效，暫停事件不再發 10 分鐘提醒。 |
| 確認與拒絕 | 本人拒絕後不計入飲水，跨人確認只能在隔離測試驗證，不交換私人憑證。 |
| 台北午夜 | 未恢復的暫停事件標 incomplete。次日放回不得復活舊事件。 |

## C3　兩張 CSV 與離線統計

從 repo 根目錄執行，Python 3.10 以上，僅用標準函式庫。每個資料夾代表一輪。init 與 simulate 只建立新目錄，不覆寫舊輸入。report 可重跑，會覆寫同目錄的衍生結果。不要提交實機原始資料、真名、Discord ID 或金鑰。

```sh
# 先用固定的合成重量與人造延遲，建立兩張表並輸出圖表
.venv/bin/python -m experiments.h4_v2.e3_field simulate data/private/e3-demo-01
# 建立空白實機表，實際填寫後再執行 report
.venv/bin/python -m experiments.h4_v2.e3_field init data/private/e3-field-01 --mode field
.venv/bin/python -m experiments.h4_v2.e3_field report data/private/e3-field-01
# 單獨驗證統計程式
.venv/bin/python -m pytest -q experiments/h4_v2/test_e3_field.py
```

### 換人表 switches.csv

每輪 48 個原始步驟。保留預填的 run_id、mode、phase、round、step_id、from_user、to_user。主測 M01–M30，換回情境 R01a–R09b。直接使用 init 的 UTF-8 表頭，不需手填衍生欄位。

```text
run_id,phase,round,step_id,from_user,to_user,request_id,requested_at,water_seen_at,food_seen_at,water_owner,food_owner,water_version,food_version,notice_at,notice_event_id,result,latency_ms,retry_of,notes,previous_version,water_session,food_session,mode
```

- 記錄唯一 request_id、requested_at、previous_version，以及 water、food 各自的 seen_at、owner、version、session。時間如 `2026-12-20T09:00:01.234+08:00`。notice_at 和 notice_event_id 記前任收到的通知時間和暫停事件代號。notes 記錄觀測來源、失敗原因與復原操作。
- 未做留白。確認已等滿 10 秒仍未收到其中一台的觀測，填 result=timeout。明確失敗填 failed。其他情況 result 留白，程式按觀測推算。缺少時間或版本證據列資料不足。latency_ms 由程式重算，輸入留白。
- 重試新增一列，保留原試次及交接人，使用新 request_id，retry_of 填原請求 ID。重試只計次，不覆蓋首次成敗。相同請求的網路重送只在 notes 註明。

### 事件表 events.csv

預排主測 60 列、換回 18 列，共 78 個試次。換回情境兩台裝置均掛在 b 步。U1–U3 為唯一有效歸屬代號。不得變更預填的裝置、預期主人、預期筆數或目標重量。

```text
run_id,step_id,trial_id,device_id,expected_owner,cup_or_item,start_at,session_id,start_version,event_id,before_g,return_g,new_baseline_g,expected_records,record_id,source_event_id,actual_owner,status,visible_to,duplicate,missing,wrong_owner,evidence,after_version,checked,target_return_g,mode
```

- 觀察員先填 cup_or_item、start_at、session_id、start_version 和 event_id。水使用拿起事件，食物使用 before_request_id。填 before_g、return_g、after_version、飲水新基準 new_baseline_g 及 evidence 證據代號。實測重量不可用目標值代填。
- 核對實際 record_id、source_event_id、actual_owner、status、visible_to。水的 source_event_id 用實際來源事件，食物填實際吃前請求代號。使用一致的去識別對照表。只填實際看到私人紀錄的人，例如 `U2|U3`。留白表示未核，不代表無外洩。先依專案排除清單核對原始感測 ID，再去識別化。
- 完成對帳填 checked=1，即使沒有紀錄也保留該列。無紀錄時 record_id 至 visible_to 全部留白。未核對填 0 或空白。同一試次多筆紀錄時複製真值列，各填不同 record_id。相同 ID 更新狀態可追加一列，最後狀態生效且可見者取聯集。無法對應試次的額外紀錄留空 trial_id，保留 run_id、mode 及 record_id。
- duplicate、missing、wrong_owner 保留舊表欄位，留白即可，程式會重新計算。舊版 PR #32 三表目錄可直接 report。更早的兩表缺少 session、前版號與 checked，僅保守匯入為演練，未核對不得當作已通過。

### 指標與輸出

| 項目 | 計算方式 |
|---|---|
| 切換成功率 | 兩台主人均為接手者、相同非空 session、版本皆為前版加一，且較慢者在 10 秒內確認。主測分母 30、換回分母 18。另列已執行、未測、逾時、不一致、資料不足、重試與未核通知。 |
| 延遲 | 成功試次取兩台較晚確認時間減送出時間，單位 ms。報中位數與排序第 ⌈0.95n⌉ 筆的 P95。 |
| 錯誤歸屬率 | 已核對、來源吻合且實際主人可識別的唯一紀錄中，主人與真值不符的筆數除以可對照筆數。含 pending。依階段、裝置、預期主人及全體列出分子與分母。無分母顯示 N/A。 |
| 漏記、重複、多建 | 已核對、預期一筆但無紀錄列漏記。同試次超過一筆的不同 ID 列重複。預期零筆卻有紀錄列多建。來源不符、未知試次、未核對和食物未完成另列。 |
| 越權可見 | 私人紀錄對預期主人以外的人可見，按唯一紀錄計數。本人可見性未核另列。出現錯歸或越權立即停止並通知 pi。 |

打開 report.html 核對圖表與異常清單。overview.svg 可獨立插入報告，metrics.csv 與 ownership.csv 為彙總表，summary.json 提供完整統計。只採用成功執行後的結果。先人工核對重量、通知內容、實際可見性、事件版本及證據，零錯歸不等於通過。

合成演練沿用 H4-Demo 的 450 → 300 g 與 612 → 212 g 範例，另加入等重與補水。延遲按步號人工設定，僅檢驗統計計算。預期主測 30/30、可對照 60 筆、中位 1550 ms、P95 2900 ms。換回 18/18、可對照 12 筆、中位 3950 ms、P95 4800 ms。這些數字不得引用為實機效能。

## 本機重跑

設定 POSTGREST_BIN 指向本機 PostgREST 執行檔。未設定會略過 HTTP 整合測試，不能據此宣稱完整通過。兩組測試分程序執行以隔離 Python 模組搜尋路徑。

```sh
.venv/bin/python -m pytest -v experiments/h4_v2
.venv/bin/python -m pytest -v backend/api/tests/test_food_api.py database/tests/test_food_records_migration.py experiments/h3_food_live
```
