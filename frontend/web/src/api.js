// All Web App API calls go through here. The session cookie is HttpOnly,
// so the browser sends it automatically; JS never sees or sends a user ID.
const BASE = "/app/api";

export async function getMe() {
  const res = await fetch(`${BASE}/me`, { credentials: "same-origin" });
  if (res.status === 401) return null;
  if (!res.ok) throw new Error(`me: HTTP ${res.status}`);
  return res.json();
}

export async function logout() {
  await fetch(`${BASE}/auth/logout`, { method: "POST", credentials: "same-origin" });
}

export const LOGIN_URL = `${BASE}/auth/login`;
