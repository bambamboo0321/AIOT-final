# H3 — 硬體 B（食物秤）｜`pi-an`

> 更新：2026-12-15（新增第 8 節：Web App 需要 H3 提供的東西）
> 請先讀 [onboarding.md](onboarding.md) 的硬體使用規則。

## 1. 目前狀態

| 項目 | 狀態 |
|---|---|
| 接線（Pin 1 / 9 / 11 / 13） | 已完成（依負責人提供的規格） |
| 校正檔 `food_scale_calibration.json` | 存在（2026-12-11），**準確度未驗證** |
| 常駐讀取程式 | 無；GPIO 17、27 目前未被任何程式佔用 |
| 食物紀錄流程（Tare、品項選擇、營養計算、API） | 尚未開始；API Contract 待後續提供 |

## 2. 第一步：驗收（重新登入 Pi 後執行，結果回報 `pi`）

`gpio` 權限需要**重新登入**才會生效。

```bash
id
f=/srv/smartintake/shared/.pi-an-test; touch $f && ls -l $f && rm $f
gpioinfo | grep -E '"GPIO(5|6|17|27)"'
```

預期：

- `id` 包含 `gpio`、`smartintake-dev`。
- 測試檔可建立與刪除。
- GPIO 5、6 顯示 `consumer="lg"`；GPIO 17、27 沒有 consumer。

## 3. 工具

Pi 上的唯讀快照：`/srv/smartintake/h3-hardware-b-20261214/`。使用前複製到自己的家目錄：

```bash
cp -r /srv/smartintake/h3-hardware-b-20261214 ~/h3-hardware-b
cd ~/h3-hardware-b
```

| 檔案 | 用途 | 與正式版本的差異 |
|---|---|---|
| `hx711_raw.py` | 讀 24-bit 原始值；空載／負載／移除測試 | DT=17、SCK=27；腳位若為 5／6 會拒絕執行 |
| `hx711_live.py` | 即時重量（Ctrl+C 結束） | 讀 `./config/food_scale_calibration.json` |
| `hx711_weight.py` | 以參考砝碼做 3 回合準確度測試 | 同上 |
| `hx711_calibrate.py` | 校正，**寫入** `./config/food_scale_calibration.json` | 同上（只寫你自己的複本） |
| `config/food_scale_calibration.json` | 2026-12-11 的校正結果 | 複本 |

程式使用 `lgpio`，Pi 系統的 `python3` 已安裝，不需另外建立環境。

## 4. 建議測試順序

1. `python3 hx711_raw.py` — 接線與訊號（空載、放物、移除三段平均）
2. `python3 hx711_live.py` — 用現有校正值看穩定度（STABLE／UNSTABLE）
3. `python3 hx711_weight.py` — 以參考砝碼測誤差
4. 必要時才執行 `python3 hx711_calibrate.py`

每次測試的輸出請保存到 `/srv/smartintake/shared/h3/`（檔名含日期時間），作為之後 E1 實驗資料。

## 5. 濾波邏輯（沿用正式版本）

- 多次取樣後取中位數，以 MAD 判斷異常：`threshold = max(250, 8 × MAD)`。
- `hx711_weight.py`：15 筆中少於 12 筆有效即失敗。
- `hx711_calibrate.py`：25 筆中少於 22 筆有效，或範圍 > 600 counts 即失敗。

依專案原則，被過濾的異常樣本應保留紀錄供實驗分析，不可直接丟棄。

## 6. 已知問題（待確認）

- 程式中的參考砝碼為 **233.7 g**，但現有兩個校正檔記錄 **233.5 g**。請確認實際砝碼重量，並回報使用哪個數值。
- 產生 2026-12-11 食物秤校正檔的程式不在 Pi 上；若你保留了當時的程式或紀錄，請提供。
- 食物紀錄需要的 API Contract（Tare、品項、營養、寫入紀錄）：方向見第 8 節，正式欄位由 `pi-an` 起草、與 `pi` 確認。在那之前，請先完成硬體 B 的讀值穩定度與準確度。

## 7. 回報

開 GitHub Issue（標題 `[H3] ...`）或直接告知 `pi`：

- 驗收結果（第 2 節）
- 各測試的輸出（第 4 節）
- 遇到的錯誤，特別是 busy／timeout／UNSTABLE

## 8. Web App 需要 H3 提供的東西（2026-12-15）

Web App（`pi`，`feat/web-app`）的「今日飲食」與「新增飲食」畫面要用到 H3 的成果，設計稿見 [`docs/design/`](../design/README.md)。Web App 會先做好版面並標示「食物秤開發中」，H3 完成哪一項就接哪一項。

### 8.1 Web App 要顯示／操作的內容

| 畫面 | 內容 | 需要的資料 |
|---|---|---|
| 新增飲食・食物秤 | 即時淨重（已扣容器）、「讀值穩定」標記、選食品、依重量算營養、加入紀錄 | 即時重量、食品資料庫、營養計算、寫入食物紀錄 |
| 新增飲食・搜尋 | 沒秤重時，用參考份量計算 | 食品資料庫（含參考份量） |
| 今日・今日飲食 | 熱量、蛋白質、碳水、脂肪合計；餐點列表與來源標記（秤重／參考份量／估算） | 查詢今日食物紀錄 |

### 8.2 H3 的交付項目（建議順序）

| # | 項目 | 說明 | 完成條件 |
|---|---|---|---|
| 1 | 讀值穩定度與準確度 | 第 4 節的測試，結果存 `shared/h3/` | 有誤差數據（E1 用） |
| 2 | 食品資料庫 | 來源：衛福部食藥署「食品營養成分資料庫」。每 100 g 的熱量、蛋白質、碳水、脂肪，加上參考份量 | 資料表＋匯入腳本，**每筆都標示來源** |
| 3 | 食物紀錄資料表 | 一筆一個食品；記錄重量、計算依據（`scale`／`reference_serving`／`estimated`）、四項營養數值、時間、使用者 | migration SQL（放 `database/migrations/`） |
| 4 | 即時重量推送 | 食物秤常駐程式約每秒 2 次 POST 到 FastAPI（`127.0.0.1:18081`）：`{scale: "food", net_g, stable, tared, ts}`，使用 Sensor Key | 失敗時不影響讀值；異常樣本不送出 |
| 5 | API | 食品搜尋、營養計算、新增／查詢今日食物紀錄 | 寫在 `backend/api/`，並附 `contracts/food.md` |

### 8.3 規則

- 營養數值一律由後端依資料庫計算，前端與 AI 不自行估算；估算值必須標示 `estimated`。
- 使用者一律由後端決定（Web App 從登入 Session、Discord 從簽章），API 不接受前端傳入的使用者 ID。
- `contracts/food.md`、資料表 schema 屬於共用規格：以 PR 提交，`pi` 確認後再合併。
- 第 2、3 項的欄位草案先提出來討論，不需要一次做完。
- 待討論：**Tare（歸零）由誰觸發**。選項：(a) 秤上的實體按鈕；(b) Web App 按鈕 → API → 常駐程式讀取指令。

### 8.4 回報

完成任一項或卡住時，更新自己的 [`docs/status/pi-an.md`](../status/pi-an.md)，並在 Discord 通知 `pi`。
