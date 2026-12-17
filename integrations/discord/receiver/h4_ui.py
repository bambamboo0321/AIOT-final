"""H4 Discord Receiver reminder button handler and Outbox dispatcher.

Opt-in module for integrations/discord/receiver. Does not modify app.py or send
real Discord requests unless wired into the live service.
"""
from datetime import datetime
from typing import Callable
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
BUTTON_PREFIX = "si:h4:"


def reminder_components(event_id: str) -> list[dict]:
    return [{
        "type": 1,
        "components": [
            {
                "type": 2,
                "style": 3,
                "label": "還在使用",
                "custom_id": f"{BUTTON_PREFIX}continue:{event_id}",
            },
            {
                "type": 2,
                "style": 4,
                "label": "取消這次",
                "custom_id": f"{BUTTON_PREFIX}cancel:{event_id}",
            },
        ],
    }]


def format_notice(notice: dict) -> tuple[str, list[dict] | None]:
    kind = notice.get("kind")
    if kind == "switch":
        who = notice.get("new_owner_name") or "其他成員"
        raw_time = notice.get("at_time")
        at_str = ""
        if isinstance(raw_time, str):
            dt = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
            at_str = f"於 {dt.astimezone(TAIPEI):%H:%M} "
        event_id = notice.get("event_id")
        if event_id:
            return (
                f"{who} {at_str}接手雙秤。你的飲水量測（{event_id}）已暫停，換回本人後放回杯子即可繼續。",
                None,
            )
        return (f"{who} {at_str}接手雙秤。目前沒有量測被暫停。", None)
    if kind == "remind":
        event_id = str(notice["event_id"])
        return (
            "杯子已拿起滿 10 分鐘，還在使用嗎？",
            reminder_components(event_id),
        )
    raise ValueError(f"Unsupported notice kind: {kind}")


def dispatch_outbox_once(
    fetch_pending: Callable[[], list[dict]],
    send_dm: Callable[[str, str, list[dict] | None], None],
    ack_notice: Callable[[str], None],
    *, keyed=False,
) -> dict:
    """Deliver pending outbox notices once. Never ack if send_dm raises."""
    pending = fetch_pending()
    delivered: list[str] = []
    failed: list[str] = []
    for notice in pending:
        key = notice["notice_key"]
        recipient = notice["recipient_discord_id"]
        content, components = format_notice(notice)
        try:
            if keyed:
                send_dm(recipient, content, components, key)
            else:
                send_dm(recipient, content, components)
            ack_notice(key)
        except Exception:
            failed.append(key)
            continue
        delivered.append(key)
    return {"delivered": delivered, "failed": failed}


def parse_h4_button(custom_id: str) -> tuple[str, UUID] | None:
    if not isinstance(custom_id, str) or not custom_id.startswith(BUTTON_PREFIX):
        return None
    parts = custom_id.split(":")
    if len(parts) != 4 or parts[2] not in ("continue", "cancel"):
        return None
    try:
        return parts[2], UUID(parts[3])
    except ValueError:
        return None


def handle_h4_button(interaction: dict, call_action: Callable[[str, UUID, UUID, str], dict]) -> dict:
    """Handle verified Discord button interaction for si:h4:(continue|cancel):<event_id>."""
    custom_id = interaction.get("data", {}).get("custom_id", "")
    parsed = parse_h4_button(custom_id)
    if not parsed:
        return {"type": 4, "data": {"content": "無效的 H4 按鈕操作。", "flags": 64}}
    action, event_id = parsed

    user = interaction.get("member", {}).get("user") or interaction.get("user") or {}
    discord_id = str(user.get("id", ""))
    if not (discord_id.isdigit() and 17 <= len(discord_id) <= 20):
        return {"type": 4, "data": {"content": "無法驗證 Discord 使用者身分。", "flags": 64}}

    interaction_id = str(interaction.get("id", ""))
    if not interaction_id:
        return {"type": 4, "data": {"content": "缺少互動識別碼。", "flags": 64}}
    request_id = uuid5(NAMESPACE_URL, f"discord:interaction:{interaction_id}")

    result = call_action(discord_id, request_id, event_id, action)
    err = result.get("error")
    if err == "FORBIDDEN":
        return {"type": 4, "data": {"content": "這不是你的量測提醒，無法操作。", "flags": 64}}
    if err in ("EXPIRED", "NOT_FOUND"):
        return {"type": 7, "data": {"content": "此量測已結束或已暫停，提醒按鈕已失效。", "components": []}}
    if err:
        return {"type": 4, "data": {"content": f"操作失敗（{err}）。", "flags": 64}}

    if result.get("outcome") == "cancelled":
        return {"type": 7, "data": {"content": "已取消這次飲水量測，這次不會建立飲水紀錄。", "components": []}}
    return {"type": 7, "data": {"content": "已確認你還在使用杯子，放回後會繼續計算飲水量。", "components": []}}
