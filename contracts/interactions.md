# User Interaction Contract (Draft v0.1)

**Owner**：A + B + C。**狀態**：討論草案。

## Actors

三名測試者各持有獨立 Discord 身分（LINE 可後續加入）；兩台秤共用一個 active user session。**秤的 active user 不等於聊天發問者**。

## Hydration

1. 感測器偵測拿起→放回，建立候選事件。
2. 所有感測紀錄均需本人確認或拒絕。
3. 模糊／異常候選事件由 Bot 提供確認／非飲水／修正選項。
4. 訊息重送、逾時與過期按鈕不得造成重複寫入或錯誤歸屬；未確認應保留為未確認狀態。
5. 不在工作場域飲水者可手動補登並註明來源。

## Food (MVP)

流程與 API 見 [Food Contract](food.md)（吃前記錄 → 吃後記錄 → 標記食物；`docs/team/h4-decisions.md`「食物秤流程」）。

## User Switching

詳細提案見 [H4 Session 草案](h4-session.md)，包括登入 session 與量測 session 的區別、切換為自己、量測中立即切換、水秤事件暫停與恢復；食物秤 D3 已由「食物秤流程」取代，見 [Food Contract](food.md)。

- 切換需在後端以原子方式更新共用 session/version；兩台秤不得出現不同 active user。
- 事件以開始時的 session/version 固定歸屬；換人時保留原主人與拿起前重量，隔離跨版本讀值。
- 同時切換／並發命令、重試、斷線都需測試（E3）。
- 問答查詢使用發問者的可信身份與授權，不受目前秤 active user 影響。

## Suggested Bot Commands（介面草案）

- `/ask <question>`：個人歷史、營養／飲水分析。
- `/switch-user`：切換兩台秤的共用身分，要求明確授權。
- `/food`：選食物、開始 Tare、完成秤重。
- `/confirm`／互動按鈕：處理特定候選事件（需防重放）。
- `/manual-water`：手動補登未由杯墊觀察到的飲水。

上述不是已完成的 Discord/LINE 指令，最終命名由 C 與 A/B 確認。

## Tests

E3 三人切換及錯誤歸屬；E4 與手動表單比較；並加測確認通知逾時、跨身分按鈕、消息重送和錯誤回復。
