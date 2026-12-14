import json
import os
import urllib.error
import urllib.request

N8N_AI_URL = (
    "http://n8n:5678/webhook/"
    "smartintake-p1-6-ai"
)

DISCORD_API = "https://discord.com/api/v10"


def answer_water_question(actor, question, application_id, token):
    """Runs after Discord has received the deferred acknowledgement."""
    try:
        key = os.environ["SMARTINTAKE_AGENT_WEBHOOK_KEY"]

        payload = {
            "discord_user_id": actor["discord_user_id"],
            "display_name": actor["display_name"],
            "question": question,
        }

        req = urllib.request.Request(
            N8N_AI_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-SmartIntake-Agent-Key": key,
            },
            method="POST",
        )

        with urllib.request.urlopen(req, timeout=75) as response:
            result = json.load(response)

        message = result.get("output") if isinstance(result, dict) else None

        if not isinstance(message, str) or not message.strip():
            raise ValueError("Missing AI output")

        message = message.strip()[:1900]

    except Exception as exc:
        print(
            "P1-6 AI request failed:",
            type(exc).__name__,
            flush=True,
        )
        message = (
            "目前無法取得 AI 飲水分析，"
            "請稍後再試。既有飲水紀錄不受影響。"
        )

    # Update the original deferred Discord interaction response.
    url = (
        f"{DISCORD_API}/webhooks/"
        f"{application_id}/{token}/messages/@original"
    )

    req = urllib.request.Request(
        url,
        data=json.dumps({
            "content": message,
            "allowed_mentions": {"parse": []},
        }).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": (
                "DiscordBot "
                "(https://github.com/bambamboo0321/AIOT-final, 1.0)"
            ),
        },
        method="PATCH",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            if not 200 <= response.status < 300:
                raise ValueError("Unexpected Discord response")

        print("P1-6 Discord AI reply: PASS", flush=True)

    except urllib.error.HTTPError as exc:
        print(
            f"P1-6 Discord reply failed: HTTP {exc.code}",
            flush=True,
        )
    except Exception as exc:
        print(
            "P1-6 Discord reply failed:",
            type(exc).__name__,
            flush=True,
        )
