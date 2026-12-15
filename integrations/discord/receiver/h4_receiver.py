"""Opt-in entry point beside app.py. Existing commands stay on the original receiver."""
import asyncio
import json
import os
import time
import urllib.error
import urllib.request

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from nacl.exceptions import BadSignatureError

import app as original
from water_ui import get_actor, private_reply, update_reply

app = FastAPI(title="SmartIntake Discord + H4")
app.get("/health")(original.health)
COMMANDS = {
    "scale-status": "查詢兩台秤的綁定與量測狀態",
    "switch-user": "將兩台秤切換為自己",
    "release-scale": "釋放自己綁定的兩台秤",
}
MESSAGES = {
    "changed": "已切換為你。",
    "unchanged": "兩台秤已由你使用。",
    "released": "已釋放兩台秤。",
    "cancelled": "已取消操作。",
    "expired": "按鈕已過期，請重新發出指令。",
    "VERSION_CONFLICT": "綁定已變更，請重新確認。",
    "MEASUREMENT_IN_PROGRESS": "量測中，請先完成或取消量測。",
}


def call_h4(payload):
    key = os.environ.get("H4_INTERNAL_KEY")
    if not key:
        raise ValueError("H4 disabled")
    req = urllib.request.Request(
        "http://h4-api:8000/internal/discord/h4", json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-SmartIntake-Internal-Key": key})
    with urllib.request.urlopen(req, timeout=2) as response:
        return json.load(response)


def render(result):
    state = result["binding"]
    status = "量測中" if state["busy"] else "閒置"
    owner = state["owner"] or "未綁定"
    text = f"飲水秤與食物秤共用 · {owner} · v{state['version']} · {status}"
    outcome = result["outcome"]
    if outcome == "prompt":
        action = "切換為我" if result["action"] == "switch-user" else "釋放雙秤"
        buttons = [{"type": 2, "style": style, "label": label,
                    "custom_id": f"h4:{choice}:{result['token']}"}
                   for choice, style, label in [("confirm", 1, action), ("cancel", 2, "取消")]]
        reply = private_reply(text + "\n請在 60 秒內確認。", [{"type": 1, "components": buttons}])
    elif outcome == "status":
        reply = private_reply(text)
    else:
        reply = update_reply("此請求結果：" + MESSAGES[outcome] + "\n目前" + text)
    reply["data"]["allowed_mentions"] = {"parse": []}
    return reply


@app.post("/discord/interactions")
async def receive(request: Request, background_tasks: BackgroundTasks):
    raw = await request.body()
    try:
        ts = request.headers["X-Signature-Timestamp"]
        sig = bytes.fromhex(request.headers["X-Signature-Ed25519"])
        original.verify_key.verify(ts.encode() + raw, sig)
    except (KeyError, ValueError, BadSignatureError):
        raise HTTPException(401, "Invalid signature") from None
    try:
        msg = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid interaction") from None
    if not isinstance(msg, dict) or not isinstance(msg.get("data", {}), dict):
        raise HTTPException(400, "Invalid interaction")
    data = msg.get("data", {})
    name = data.get("name")
    custom = str(data.get("custom_id", ""))
    slash = msg.get("type") == 2 and isinstance(name, str) and name in COMMANDS
    button = msg.get("type") == 3 and custom.startswith("h4:")
    if not (slash or button):
        return await original.discord_interactions(request, background_tasks)
    if not ts.isdecimal() or len(ts) > 12 or abs(time.time() - int(ts)) > 60:
        raise HTTPException(401, "Expired interaction")
    if (not os.getenv("H4_GUILD_ID") or not os.getenv("H4_APP_ID")
            or msg.get("guild_id") != os.getenv("H4_GUILD_ID")
            or msg.get("application_id") != os.getenv("H4_APP_ID")
            or not msg.get("member") or data.get("options")):
        return private_reply("此操作未獲授權。")
    try:
        actor = get_actor({"member": msg["member"]})["discord_user_id"]
        payload = {"discord_user_id": actor, "interaction_id": msg["id"]}
        if button:
            _, choice, token = custom.split(":")
            if choice not in ("confirm", "cancel") or data.get("component_type") != 2:
                raise ValueError
            payload.update(action=choice, token=token)
        else:
            payload.update(action=name)
    except (ValueError, AttributeError, KeyError):
        return private_reply("無效的操作。")
    try:
        return render(await asyncio.wait_for(asyncio.to_thread(call_h4, payload), 2.4))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404, 422):
            return private_reply("沒有操作權限，或按鈕無效。")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return private_reply("目前無法確認結果，請用 /scale-status 查詢。")
