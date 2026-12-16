"""Discord Slash Command handlers for /switch-user and /scale-status (H4 v0.2).

Calls POST /internal/discord/h4/scales/{status,switch} using X-SmartIntake-Internal-Key.
Identity is strictly taken from the Ed25519-verified Discord interaction actor.
"""
import json
import os
from typing import Callable
import urllib.error
import urllib.request
from uuid import NAMESPACE_URL, uuid5

BASE = os.environ.get("SMARTINTAKE_API_BASE", "http://smartintake-api:8000")

PHASE_ZH = {
    "idle": "閒置",
    "lifted": "拿起中",
    "suspended": "暫停中",
}

COMMAND_DEFINITIONS = [
    {
        "name": "switch-user",
        "description": "將飲水秤與食物秤立即切換為本人（H4 雙秤同步切換）",
        "type": 1,
    },
    {
        "name": "scale-status",
        "description": "查詢目前飲水秤與食物秤的使用者綁定與量測狀態",
        "type": 1,
    },
]


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def _private_reply(content: str) -> dict:
    return {"type": 4, "data": {"content": content, "flags": 64}}


def _extract_discord_id(interaction: dict) -> str | None:
    user = interaction.get("member", {}).get("user") or interaction.get("user") or {}
    did = str(user.get("id", ""))
    if did.isdigit() and 17 <= len(did) <= 20:
        return did
    return None


def default_api_post(path: str, payload: dict) -> dict:
    key = os.environ["SMARTINTAKE_API_KEY"]
    req = urllib.request.Request(
        BASE.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-SmartIntake-Internal-Key": key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = str(body.get("detail", ""))
        except Exception:
            detail = exc.reason or ""
        raise ApiError(exc.code, detail) from None
    except Exception as exc:
        raise ApiError(503, "TEMPORARILY_UNAVAILABLE") from exc


def _format_error(err: ApiError) -> dict:
    if err.status == 403 and err.detail == "NOT_A_MEMBER":
        return _private_reply("你尚未加入雙秤成員名單，請先聯絡組長加入。")
    if err.status == 409 and err.detail == "VERSION_CONFLICT":
        return _private_reply("剛剛有人同步切換了雙秤，請重新執行 `/switch-user` 以確認最新狀態。")
    if err.status == 409 and err.detail == "IDEMPOTENCY_CONFLICT":
        return _private_reply("重複請求內容不一致，請重新執行 `/switch-user`。")
    return _private_reply("雙秤服務暫時無法使用，請稍後再試。")


def _format_status(snap: dict) -> str:
    owner = snap.get("owner")
    owner_str = owner["name"] if isinstance(owner, dict) and owner.get("name") else "尚未綁定"
    water_zh = PHASE_ZH.get(snap.get("water_state", "idle"), snap.get("water_state", "idle"))
    my_zh = PHASE_ZH.get(snap.get("my_water_state", "idle"), snap.get("my_water_state", "idle"))
    ready_str = "已就緒" if snap.get("ready") else "等待放杯建立基準"
    lines = [
        f"雙秤目前使用者：**{owner_str}**（版本 v{snap.get('version', 0)}）",
        f"水秤狀態：{water_zh}（基準：{ready_str}）",
    ]
    if snap.get("my_water_state") == "suspended" and not snap.get("is_mine"):
        lines.append(f"你的水秤事件狀態：**{my_zh}**（換回本人後放回杯子即可恢復計算）")
    return "\n".join(lines)


def handle_scale_status(
    interaction: dict,
    api_post: Callable[[str, dict], dict] = default_api_post,
) -> dict:
    did = _extract_discord_id(interaction)
    if not did:
        return _private_reply("無法取得有效的 Discord 使用者 ID。")
    try:
        snap = api_post("/internal/discord/h4/scales/status", {"discord_user_id": did})
    except ApiError as err:
        return _format_error(err)
    return _private_reply(_format_status(snap))


def handle_switch_user(
    interaction: dict,
    api_post: Callable[[str, dict], dict] = default_api_post,
) -> dict:
    did = _extract_discord_id(interaction)
    if not did:
        return _private_reply("無法取得有效的 Discord 使用者 ID。")
    interaction_id = str(interaction.get("id", ""))
    if not interaction_id:
        return _private_reply("缺少互動識別碼，無法切換。")

    request_id = str(uuid5(NAMESPACE_URL, f"discord:switch:{interaction_id}"))
    try:
        current = api_post("/internal/discord/h4/scales/status", {"discord_user_id": did})
        snap = api_post(
            "/internal/discord/h4/scales/switch",
            {
                "discord_user_id": did,
                "request_id": request_id,
                "expected_version": int(current["version"]),
            },
        )
    except ApiError as err:
        return _format_error(err)

    version = snap.get("version", 0)
    if snap.get("outcome") == "unchanged":
        return _private_reply(f"飲水秤與食物秤目前已綁定為你（版本 v{version}），維持原基準。")

    msg = f"已將飲水秤與食物秤切換為你（版本 v{version}）。請放上杯子等待穩定以建立新基準。"
    if snap.get("my_water_state") == "suspended":
        msg += "\n你有暫停中的飲水量測，放回杯子將自動恢復計算。"
    return _private_reply(msg)
