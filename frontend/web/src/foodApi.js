// Food records API (contracts/food.md v0.2). Identity and weights come from the server:
// the browser never sends a user ID or a weight.
import { AuthError } from "./api.js";

const BASE = "/app/api/food";

export class ApiError extends Error {
  constructor(status, code, extra = {}) {
    super(code);
    this.status = status;
    this.code = code;
    Object.assign(this, extra);
  }
}

async function call(method, path, body, raw) {
  // raw = { blob }: send the bytes as they are (photo upload); otherwise JSON.
  const res = await fetch(`${BASE}${path}`, {
    method,
    credentials: "same-origin",
    headers: raw ? { "Content-Type": raw.blob.type } : body ? { "Content-Type": "application/json" } : undefined,
    body: raw ? raw.blob : body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) throw new AuthError("Not logged in");
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const code = typeof data.detail === "string" ? data.detail : res.status === 422 ? "VALIDATION_ERROR" : `HTTP_${res.status}`;
    throw new ApiError(res.status, code, { reason: data.reason });
  }
  return data;
}

export const newRequestId = () =>
  crypto.randomUUID
    ? crypto.randomUUID()
    : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
        (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16));

// One request_id per user decision; a 503 is retried once with the same id (food.md 4).
async function withRequestId(fn) {
  const requestId = newRequestId();
  try {
    return await fn(requestId);
  } catch (err) {
    if (err instanceof ApiError && err.status === 503 && err.code === "TEMPORARILY_UNAVAILABLE") {
      await new Promise((r) => setTimeout(r, 1000));
      return fn(requestId);
    }
    throw err;
  }
}

export const getFoodToday = () => call("GET", "/today");
export const recordBefore = () => withRequestId((id) => call("POST", "/records", { request_id: id }));
export const recordAfter = (recordId) =>
  withRequestId((id) => call("POST", `/records/${recordId}/after`, { request_id: id }));
export const cancelRecord = (recordId) => call("DELETE", `/records/${recordId}`);
export const searchFood = (q) => call("GET", `/search?q=${encodeURIComponent(q)}&limit=20`);
export const aiEstimate = (name, state) => call("POST", "/ai-estimate", { name, state });
// Up to 3 candidates {name, state: raw|cooked|dried}; the user must pick one (food.md 4.4b).
export const photoCandidates = (blob) => call("POST", "/photo-candidates", null, { blob });
export const tagFood = (recordId, body) => call("PUT", `/records/${recordId}/food`, body);
export const untagFood = (recordId) => call("DELETE", `/records/${recordId}/food`);
export const getContainerTypes = () => call("GET", "/container-types");
export const completeManually = (recordId, method, value) =>
  withRequestId((id) => call("POST", `/records/${recordId}/complete-manually`, { request_id: id, method, value }));

// Screen text for error codes (docs/plans/web-food-ui.md 2.6, contracts/food.md 8).
export const FOOD_ERRORS = {
  NOT_SCALE_OWNER: "目前不是你在用秤，請先按「換成我」。",
  NOT_STABLE: "讀值還不穩定，請等秤上的數字停住再按。",
  INVALID_STATE: "這筆已經完成或已逾期，請重新整理；逾期請用補記。",
  REQUEST_CONFLICT: "這個操作已經送出過，請重新整理確認結果。",
  ESTIMATE_NEEDS_REVIEW: "請先確認 AI 估算的數值再儲存。",
  SCALE_EMPTY: "秤上沒有東西（小於 5 g）。",
  AFTER_GT_BEFORE: "重量比吃前多，請確認是同一份。",
  NEGATIVE_AMOUNT: "算出來是負值，請檢查容器重量。",
  FOOD_NOT_FOUND: "找不到這個食品，請重新搜尋。",
  ESTIMATE_REJECTED: "AI 無法估算這個食物，請改用手動輸入。",
  PHOTO_REJECTED: "照片辨識沒有得到可用的結果，請改用文字搜尋。",
  PHOTO_TOO_LARGE: "照片太大，請換一張或拍小一點。",
  PHOTO_UNSUPPORTED: "不支援這種照片格式，請改用 JPEG 或 PNG。",
  RATE_LIMITED: "照片辨識太頻繁，請稍後再試。",
  ESTIMATE_UNAVAILABLE: "AI 估算暫時無法使用，請稍後再試或手動輸入。",
  VALIDATION_ERROR: "輸入格式不正確。",
  SCALE_OFFLINE: "食物秤離線（超過 2 秒沒有讀值），請檢查秤。",
  TEMPORARILY_UNAVAILABLE: "系統暫時無法連線，請稍後再試。",
  INVALID_ORIGIN: "請從 SmartIntake 網站操作。",
  NOT_FOUND: "找不到這筆紀錄，請重新整理。",
};

export const errorText = (err) =>
  (err instanceof ApiError && FOOD_ERRORS[err.code]) || "操作失敗，請重新整理後再試。";

export const BASIS = {
  scale: "秤重", container_type: "估算", container_weight: "估算",
  ignore_container: "估算", manual: "手動",
};
export const SOURCE = { database: "資料庫", ai_estimate: "AI 估算", manual: "手動輸入" };
