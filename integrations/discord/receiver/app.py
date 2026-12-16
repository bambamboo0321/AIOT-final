import os
import json
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from nacl.signing import VerifyKey
from nacl.exceptions import BadSignatureError

app = FastAPI(title="SmartIntake Discord Receiver")

PUBLIC_KEY = os.environ["DISCORD_PUBLIC_KEY"]
verify_key = VerifyKey(bytes.fromhex(PUBLIC_KEY))


@app.get("/health")
async def health():
    return {"status": "ok", "service": "smartintake-discord"}


@app.post("/discord/interactions")
async def discord_interactions(request: Request, background_tasks: BackgroundTasks):
    # 1. 讀取 Discord 的簽章資訊
    signature = request.headers.get("X-Signature-Ed25519")
    timestamp = request.headers.get("X-Signature-Timestamp")

    if not signature or not timestamp:
        raise HTTPException(status_code=401, detail="Missing signature")

    # 2. 驗證原始 HTTP Body
    body = await request.body()

    try:
        verify_key.verify(
            timestamp.encode("utf-8") + body,
            bytes.fromhex(signature)
        )
    except (BadSignatureError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid signature")

    # 3. 解析 Discord Interaction
    try:
        interaction = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # 4. Discord Endpoint PING
    if interaction.get("type") == 1:
        return {"type": 1}

    # 5. Slash Command（暫時先直接回覆）
    if interaction.get("type") == 2:
        command_name = interaction.get("data", {}).get("name")

        # N5-1 Discord water commands
        if command_name == "water":
            from water_ui import handle_water_command
            return await handle_water_command(interaction, background_tasks)

        # H4 shared scale switch & status commands
        if command_name in ("switch-user", "scale-status"):
            import asyncio
            from h4_switch_ui import handle_scale_status, handle_switch_user

            handler = handle_switch_user if command_name == "switch-user" else handle_scale_status
            try:
                return await asyncio.wait_for(asyncio.to_thread(handler, interaction), timeout=2.8)
            except Exception:
                return {
                    "type": 4,
                    "data": {"content": "雙秤服務暫時無法使用，請稍後再試。", "flags": 64},
                }

        if command_name == "ping":
            import asyncio
            import urllib.request
            import urllib.error

            def call_n8n():
                url = (
                    "http://n8n:5678/webhook/"
                    "smartintake-n3-discord-ping"
                )

                secret = os.environ["SMARTINTAKE_N3_KEY"]

                payload = json.dumps({
                    "command": "ping",
                    "source": "discord"
                }).encode("utf-8")

                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-SmartIntake-N3-Key": secret
                    },
                    method="POST"
                )

                with urllib.request.urlopen(req, timeout=1.5) as response:
                    if response.status != 200:
                        raise ValueError("Unexpected n8n status")
                    result = json.load(response)

                if (
                    not isinstance(result, dict)
                    or result.get("source") != "n8n"
                    or result.get("status") != "ok"
                    or not isinstance(result.get("message"), str)
                ):
                    raise ValueError("Invalid n8n response")

                return result["message"][:1900]

            try:
                message = await asyncio.wait_for(
                    asyncio.to_thread(call_n8n),
                    timeout=2.0
                )
            except Exception:
                message = "SmartIntake n8n is temporarily unavailable."

            return {
                "type": 4,
                "data": {
                    "content": message
                }
            }

    if interaction.get("type") == 3:
        custom_id = interaction.get("data", {}).get("custom_id", "")
        if isinstance(custom_id, str) and custom_id.startswith("si:h4:"):
            import asyncio
            from h4_switch_ui import ApiError, default_api_post
            from h4_ui import handle_h4_button

            def call_h4_action(did, request_id, event_id, action):
                try:
                    return default_api_post(
                        f"/internal/discord/h4/events/{event_id}/{action}",
                        {"discord_user_id": did, "request_id": str(request_id)},
                    )
                except ApiError as err:
                    return {"error": err.detail or f"HTTP_{err.status}"}

            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(handle_h4_button, interaction, call_h4_action),
                    timeout=2.8,
                )
            except Exception:
                return {
                    "type": 4,
                    "data": {"content": "雙秤服務暫時無法使用，請稍後再試。", "flags": 64},
                }

        from water_ui import handle_water_button
        return await handle_water_button(interaction)

    # 未支援的 Interaction
    raise HTTPException(status_code=400, detail="Unsupported interaction")
