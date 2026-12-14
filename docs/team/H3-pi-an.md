# H3 — 硬體 B（食物秤）｜`pi-an`

> 更新：2026-12-14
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
- 食物紀錄需要的 API Contract（Tare、品項、營養、寫入紀錄）尚未提供，會在後端盤點後補上。在那之前，請先完成硬體 B 的讀值穩定度與準確度。

## 7. 回報

開 GitHub Issue（標題 `[H3] ...`）或直接告知 `pi`：

- 驗收結果（第 2 節）
- 各測試的輸出（第 4 節）
- 遇到的錯誤，特別是 busy／timeout／UNSTABLE
