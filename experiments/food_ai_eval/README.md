# 食物營養 AI 估算

衛福部食品營養成分資料庫查不到的食物，由 AI 估算每 100 g 的營養素，後端再乘上淨重，結果標示「AI 估算」，使用者確認後才儲存。

**狀態（2026-12-16）**：估算模組與 18 項單元測試完成；誤差實驗腳本以合成資料 dry-run 通過。尚未接入食物 API（H3，pi-an）、尚未以真實 Groq 執行。

## 檔案

| 檔案 | 內容 |
|---|---|
| `backend/api/nutrition_estimate.py` | 名稱正規化、Prompt、呼叫 Groq、JSON 與數值檢查、乘上重量、快取鍵（只用標準函式庫） |
| `backend/api/tests/test_nutrition_estimate.py` | 18 項測試：格式、數值範圍、熱量一致性、惡意名稱、快取、重量檢查（不連網） |
| `experiments/food_ai_eval/eval_food_ai.py` | 誤差實驗：對資料庫裡有的食物假裝查不到，比較 AI 估算與資料庫值 |

## 設計

- **只在資料庫查不到時使用。** AI 只給每 100 g 參考值，不知道重量、不做計算；乘法在後端。
- **輸出只接受固定格式的 JSON**：`recognized`、`per_100g`（`energy_kcal`、`protein_g`、`fat_g`、`carbohydrate_g`）、`confidence`。多欄位、少欄位、字串數字、布林值、NaN 都拒絕。
- **數值合理性**：熱量 0–900 kcal；三大營養素各 0–100 g 且總和 ≤ 100 g；熱量與 4×蛋白質＋4×碳水＋9×脂肪 相差不超過 20%（或 15 kcal，給接近零熱量的食物）。不通過 → `EstimateRejected`，請使用者手動輸入。
- **惡意名稱**：名稱限 50 字、拒絕控制字元（含換行、雙向文字控制），只以 JSON 字串放在 user 訊息中；系統指示要求忽略名稱中的任何指令。即使模型被誘導，輸出仍須通過上述檢查。
- **可追溯**：每筆估算保存 `model`、`prompt_version`（`food-est-v1`）、`estimated_at`、原始回應 `response_sha256`，`nutrition_source = 'ai_estimate'`。
- **快取**：鍵為 `prompt_version:model:正規化名稱`，同一食物只估算一次，結果一致。被拒絕的回答不快取。

已知限制：含酒精食物（酒精 7 kcal/g 不在三大營養素內）會因熱量不一致被拒絕。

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
- `food_records.nutrition_source`：`'catalog' | 'ai_estimate' | 'manual'`；營養統計需能分開 catalog 與 ai_estimate 小計。
- `GROQ_API_KEY` 由 pi 加入 Pi 的 secrets 與 API 容器環境，不進程式碼或 GitHub。

## 測試

```bash
cd backend/api && python3 -m unittest discover -s tests -v
```

## 誤差實驗

資料：衛福部食品藥物管理署「食品營養成分資料集」，[政府資料開放平臺 dataset 8543](https://data.gov.tw/dataset/8543)（CSV／ZIP，長格式，每列一個分析項）。腳本讀取 `修正熱量`（無則 `熱量`）、`粗蛋白`、`粗脂肪`、`總碳水化合物`。也接受寬格式 CSV：`name,energy_kcal,protein_g,fat_g,carbohydrate_g`。

```bash
# 先試跑（不呼叫 AI、不花錢）
python3 experiments/food_ai_eval/eval_food_ai.py --catalog tfda.csv --dry-run

# 正式：30 種食物，依食品分類輪流抽樣，最多 35 次呼叫
GROQ_API_KEY=... python3 experiments/food_ai_eval/eval_food_ai.py \
  --catalog tfda.csv --foods 30 --out food-ai-eval.jsonl
```

輸出每種食物的資料庫值、AI 估算或拒絕原因，最後一行是摘要：各營養素平均絕對誤差（MAE）、平均百分比誤差（MAPE，資料庫值 ≥ 1 才計算）、誤差在 20% 內的比例，以及拒絕率。遇到 429 立即停止。
