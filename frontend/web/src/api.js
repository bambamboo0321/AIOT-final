// All Web App API calls go through here. The session cookie is HttpOnly,
// so the browser sends it automatically; JS never sees or sends a user ID.
const BASE = "/app/api";

export class AuthError extends Error {}

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    credentials: "same-origin",
    headers: options.body ? { "Content-Type": "application/json" } : undefined,
    ...options,
  });
  if (res.status === 401) throw new AuthError("Not logged in");
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail)) detail = data.detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join("; ");
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json();
}

export async function getMe() {
  try {
    return await request("/me");
  } catch (err) {
    if (err instanceof AuthError) return null;
    throw err;
  }
}

export const logout = () => request("/auth/logout", { method: "POST" });
export const getWaterToday = () => request("/water/today");
export const getPending = () => request("/water/pending");
export const resolvePending = (id, action) =>
  request(`/water/pending/${id}`, { method: "POST", body: JSON.stringify({ action }) });
export const getProfile = () => request("/profile");
export const saveProfile = (data) =>
  request("/profile", { method: "PUT", body: JSON.stringify(data) });

export const LOGIN_URL = `${BASE}/auth/login`;
export const askAI = (question) =>
  request("/ai/ask", { method: "POST", body: JSON.stringify({ question }) });
export const getScales = () => request("/scales");
export const SCALES_STREAM_URL = `${BASE}/scales/live`;

// H4 shared scale binding (contracts/h4-scales.md). 404 = H4 not deployed yet.
export async function getScaleStatus() {
  const res = await fetch(`${BASE}/scales/status`, { credentials: "same-origin" });
  if (res.status === 404) return null;
  if (res.status === 401) throw new AuthError("Not logged in");
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw Object.assign(new Error(data.detail || `HTTP ${res.status}`), { status: res.status });
  }
  return res.json();
}

export async function switchScale(requestId, expectedVersion) {
  const res = await fetch(`${BASE}/scales/switch`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request_id: requestId, expected_version: expectedVersion }),
  });
  if (res.status === 401) throw new AuthError("Not logged in");
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || `HTTP ${res.status}`), { status: res.status });
  return data;
}
