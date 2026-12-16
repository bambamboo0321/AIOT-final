# 食物營養 AI 估算

衛福部食品營養成分資料庫查不到的食物，由 AI 估算每 100 g 的營養素，後端再乘上淨重，結果標示「AI 估算」，使用者確認後才儲存。

**狀態（2026-12-16）**：估算模組與 19 項單元測試完成；誤差實驗腳本以 TFDA 實際資料（2,213 筆，2,160 筆四項齊全）dry-run 通過。尚未接入食物 API（H3，pi-an）、尚未以真實 Groq 執行。

## 檔案

| 檔案 | 內容 |
|---|---|
| `backend/api/nutrition_estimate.py` | 名稱正規化、Prompt、呼叫 Groq、JSON 與數值檢查、乘上重量、快取鍵（只用標準函式庫） |
| `backend/api/tests/test_nutrition_estimate.py` | 19 項測試：格式、數值範圍、熱量一致性、惡意名稱、快取、重量檢查（不連網） |
| `experiments/food_ai_eval/eval_food_ai.py` | 誤差實驗：對資料庫裡有的食物假裝查不到，比較 AI 估算與資料庫值 |

## 設計

- **只在資料庫查不到時使用。** AI 只給每 100 g 參考值，不知道重量、不做計算；乘法在後端。
- **輸出只接受固定格式的 JSON**：`recognized`、`per_100g`（`energy_kcal`、`protein_g`、`fat_g`、`carbohydrate_g`）、`confidence`。多欄位、少欄位、字串數字、布林值、NaN 都拒絕。
- **數值合理性**：熱量 0–900 kcal；三大營養素各 0–101 g、總和 ≤ 102 g（實驗室數據有四捨五入，純油可到 100.3 g）；熱量須落在「4×蛋白質＋9×脂肪＋1～4×碳水」區間，再放寬 20% 或 15 kcal。碳水只算 1 kcal/g 的下限，是因為 TFDA 的總碳水化合物含膳食纖維（菇類、蔬菜、藻類熱量偏低）。不通過 → `EstimateRejected`，請使用者手動輸入。
- **以實際資料校正**：把 TFDA 2,160 筆完整資料的真實數值丟進檢查，只拒絕 6 筆（4 筆酒類、低熱量人造奶油、鯊魚煙）。原本單純 ±20% 的規則會誤拒 94 筆。
- **惡意名稱**：名稱限 50 字、拒絕控制字元（含換行、雙向文字控制），只以 JSON 字串放在 user 訊息中；系統指示要求忽略名稱中的任何指令。即使模型被誘導，輸出仍須通過上述檢查。
- **可追溯**：每筆估算保存 `model`、`prompt_version`（`food-est-v1`）、`estimated_at`、原始回應 `response_sha256`，`nutrition_source = 'ai_estimate'`。
- **快取**：鍵為 `prompt_version:model:正規化名稱`，同一食物只估算一次，結果一致。被拒絕的回答不快取。

已知限制：含酒精食物（酒精 7 kcal/g 不在三大營養素內）會因熱量不一致被拒絕，需手動輸入。

## 給食物 API 的接法（pi-an）

```python
from nutrition_estimate import EstimateRejected, estimate_per_100g, scale_to_grams

try:
    est = estimate_per_100g(name, api_key=GROQ_API_KEY, cache=estimate_cache)
    record = scale_to_grams(est, net_grams)   # 含 nutrition_source、estimate metadata
except EstimateRejected as exc:
    # 回 422／提示手動輸入；exc.reason 例如 ENERGY_INCONSISTENT、NOT_RECOGNIZED
    ...
```

- `estimate_cache` 可以是 dict，或包一層存到資料表（建議 `food_ai_estimates`，以快取鍵為主鍵）。
- `nutrition_source`：`'database' | 'ai_estimate' | 'manual'`（與 `docs/team/h4-decisions.md` 食物秤流程一致）；營養統計需能分開 database 與 ai_estimate 小計。
- **選擇狀態（已決定，2026-12-16）**：資料庫查不到、要用 AI 估算時，請使用者先選「生／熟／乾燥」，把狀態接在名稱後再送出，例如 `estimate_per_100g("樹豆（乾燥）", ...)`。實驗中誤差最大的 4 種都是生熟狀態不明。
- **確認規則（已決定）**：`needs_review(est)` 為 True（confidence 不是 high）時，數值以可編輯欄位顯示，使用者確認或修改後才儲存；high 也要標示「AI 估算」並可撤銷。
- `GROQ_API_KEY` 由 pi 加入 Pi 的 secrets 與 API 容器環境，不進程式碼或 GitHub。

## 測試

```bash
cd backend/api && python3 -m unittest discover -s tests -v
```

## 誤差實驗

資料：衛福部食品藥物管理署「食品營養成分資料集」，[政府資料開放平臺 dataset 8543](https://data.gov.tw/dataset/8543)（CSV／ZIP，長格式，每列一個分析項）。下載的檔名為 `20_2.csv`（UTF-8 BOM，約 66 MB，不放進 GitHub）。腳本讀取 `修正熱量`（無則 `熱量`）、`粗蛋白`、`粗脂肪`、`總碳水化合物`。也接受寬格式 CSV：`name,energy_kcal,protein_g,fat_g,carbohydrate_g`。

```bash
# 先試跑（不呼叫 AI、不花錢）
python3 experiments/food_ai_eval/eval_food_ai.py --catalog 20_2.csv --dry-run

# 正式：30 種食物，依食品分類輪流抽樣，最多 35 次呼叫
GROQ_API_KEY=... python3 experiments/food_ai_eval/eval_food_ai.py \
  --catalog 20_2.csv --foods 30 --out food-ai-eval.jsonl
```

樣品名稱會去掉使用者不會輸入的註記（`平均值`、`(7月取樣)`），原名保留在 `catalog_name`。輸出每種食物的資料庫值、AI 估算或拒絕原因，最後一行是摘要：各營養素平均絕對誤差（MAE）、平均百分比誤差（MAPE，資料庫值 ≥ 1 才計算）、誤差在 20% 內的比例，以及拒絕率。遇到 429 立即停止。

## 結果（2026-12-16，run 3，`results/food-ai-eval-20261216-run3.jsonl`）

模型 `openai/gpt-oss-20b`、prompt `food-est-v1`、temperature 0、30 種食物（依食品分類輪流抽樣，seed 20261216）。

| 指標 | 數值 |
|---|---|
| 成功估算 | 29/30（乾海帶：模型輸出無效 JSON，安全退回手動輸入） |
| 熱量平均絕對誤差 | 43.0 kcal／100 g（中位數 9.0） |
| 熱量誤差 ≤ 20% | 17/29 |
| 蛋白質／脂肪／碳水 MAE | 2.4／1.5／8.3 g |
| confidence = high | 8/8 熱量誤差 ≤ 20%，MAE 6.5 kcal |
| confidence = medium | 9/19，MAE 61.8 kcal |
| 排除生／熟狀態不明的 4 種 | MAE 17.0 kcal，17/25 |

主要誤差來源：**生、熟、乾燥狀態不明**。資料庫是生米、乾豆，AI 估成煮熟的（稉米 355→140、糙米 353→111、樹豆 271→127）；萊豆仁相反（131→350）。其次是做法差異大的食物（養殖鮭魚脂肪、冷凍水餃、蛋塔）。重跑三次結果幾乎相同（temperature 0）。

可做的改進（未實作）：Discord／App 選食物時讓使用者選狀態（生／熟／乾），並放進名稱；或只採用 confidence = high 的估算、其餘要求手動確認數值。
