import asyncio
import json
import os
import uuid
import urllib.error
import urllib.request


BASE = "http://smartintake-api:8000"


def get_actor(interaction):
    user = (
        interaction.get("member", {}).get("user")
        or interaction.get("user")
        or {}
    )
    discord_id = str(user.get("id", ""))

    if not (
        discord_id.isdigit()
        and 17 <= len(discord_id) <= 20
    ):
        raise ValueError("Invalid Discord user")

    display_name = (
        user.get("global_name")
        or user.get("username")
        or "Discord User"
    )[:100]

    return {
        "discord_user_id": discord_id,
        "display_name": display_name,
    }


def private_reply(message, components=None):
    data = {"content": message, "flags": 64}
    if components is not None:
        data["components"] = components
    return {"type": 4, "data": data}


def update_reply(message):
    return {
        "type": 7,
        "data": {
            "content": message,
            "components": [],
        },
    }


def request_api_sync(path, payload):
    key = os.environ["SMARTINTAKE_API_KEY"]
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-SmartIntake-Internal-Key": key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=2.0) as response:
        return json.load(response)


async def request_api(path, payload):
    return await asyncio.wait_for(
        asyncio.to_thread(request_api_sync, path, payload),
        timeout=2.5,
    )


def pending_buttons(record_id):
    return [{
        "type": 1,
        "components": [
            {
                "type": 2,
                "style": 3,
                "label": "確認記錄",
                "custom_id": f"si:confirm:{record_id}",
            },
            {
                "type": 2,
                "style": 4,
                "label": "拒絕記錄",
                "custom_id": f"si:reject:{record_id}",
            },
        ],
    }]


async def handle_water_command(interaction, background_tasks=None):
    try:
        payload = get_actor(interaction)
    except ValueError:
        return private_reply("無法取得有效的 Discord 使用者 ID。")

    options = interaction.get("data", {}).get("options", [])
    sub = options[0] if len(options) == 1 else {}
    action = sub.get("name")

    if action == "ask":
        values = {
            item.get("name"): item.get("value")
            for item in sub.get("options", [])
        }
        question = values.get("question")

        if not isinstance(question, str) or not question.strip():
            return private_reply("請輸入想詢問的飲水問題。")

        question = question.strip()

        if len(question) > 500:
            return private_reply("問題請限制在 500 字以內。")

        application_id = str(interaction.get("application_id", ""))
        token = interaction.get("token", "")

        if not application_id.isdigit() or not isinstance(token, str) or not token:
            return private_reply("Discord Interaction 資料不完整。")

        if background_tasks is None:
            return private_reply("AI 問答服務尚未啟用。")

        from discord_ai import answer_water_question

        background_tasks.add_task(
            answer_water_question,
            payload,
            question,
            application_id,
            token,
        )

        return {"type": 5, "data": {"flags": 64}}

    if action == "add":
        values = {
            item.get("name"): item.get("value")
            for item in sub.get("options", [])
        }
        amount = values.get("amount")

        if type(amount) is not int or not 1 <= amount <= 3000:
            return private_reply("飲水量必須是 1–3000 mL 的整數。")

        payload["amount_ml"] = amount
        path = "/internal/discord/water/add"

    elif action == "today":
        path = "/internal/discord/water/today"

    elif action == "stats":
        path = "/internal/discord/water/statistics"

    elif action == "pending":
        path = "/internal/discord/water/pending"

    else:
        return private_reply("不支援的 water 指令。")

    try:
        result = await request_api(path, payload)

        if result.get("status") != "ok":
            raise ValueError("Invalid API response")

        if action == "add":
            return private_reply(
                f"✅ 已記錄飲水 {result['amount_ml']:g} mL。"
            )

        if action == "today":
            return private_reply(
                f"💧 今日飲水：{result['consumed_ml']:g}"
                f" / {result['goal_ml']} mL\n"
                f"距離目標還差 {result['remaining_ml']:g} mL。"
            )

        if action == "stats":
            summary = result.get("summary", {})
            sources = result.get("by_source", {})
            daily = result.get("daily", [])

            count = int(summary.get("confirmed_events", 0))
            total = float(summary.get("total_ml", 0))
            days = int(summary.get("days_with_records", 0))

            manual = float(
                sources.get("manual", {}).get("total_ml", 0)
            )
            sensor = float(
                sources.get("sensor", {}).get("total_ml", 0)
            )

            if count == 0:
                return private_reply(
                    "最近 30 天沒有已確認的飲水紀錄。"
                )

            lines = [
                "📊 最近 30 天飲水統計",
                "",
                f"💧 累積飲水：{total:.2f} mL",
                f"✅ 已確認事件：{count} 次",
                f"📅 有紀錄日期：{days} 天",
                f"📝 手動紀錄：{manual:.2f} mL",
                f"⚖️ 感測器紀錄：{sensor:.2f} mL",
                "",
                "最近的飲水日期：",
            ]

            for item in daily[:5]:
                lines.append(
                    f"• {item['date']}："
                    f"{float(item['total_ml']):.2f} mL"
                    f"（{item['events']} 次）"
                )

            lines.append(
                "\n僅統計已確認紀錄，"
                "未記錄的飲水不包含在內。"
            )

            return private_reply("\n".join(lines))

        records = result.get("records", [])
        if not records:
            return private_reply("目前沒有待確認的感測飲水紀錄。")

        record = records[0]
        amount = float(record["amount_ml"])
        return private_reply(
            f"💧 偵測到約 {amount:.2f} mL 的候選飲水。\n"
            "要將這筆紀錄計入今日飲水量嗎？",
            pending_buttons(record["id"]),
        )

    except Exception:
        return private_reply(
            "飲水服務暫時無法完成請求。"
            "若剛剛新增了飲水，請先查詢今日紀錄，避免重複記帳。"
        )


async def handle_water_button(interaction):
    custom_id = interaction.get("data", {}).get("custom_id", "")
    parts = custom_id.split(":")

    if len(parts) != 3 or parts[:1] != ["si"]:
        return private_reply("無法識別此按鈕。")

    action = parts[1]
    if action not in ("confirm", "reject"):
        return private_reply("不支援的按鈕操作。")

    try:
        record_id = str(uuid.UUID(parts[2]))
        payload = get_actor(interaction)
    except ValueError:
        return private_reply("無效的紀錄或使用者。")

    payload.update({
        "record_id": record_id,
        "action": action,
    })

    try:
        result = await request_api(
            "/internal/discord/water/resolve",
            payload,
        )
    except urllib.error.HTTPError:
        return private_reply("無法處理這筆紀錄，請重新查詢待確認項目。")
    except Exception:
        return private_reply(
            "操作結果尚未確認，請使用 /water pending "
            "或 /water today 再檢查。"
        )

    if result.get("status") == "confirmed":
        return update_reply(
            f"✅ 已確認 {float(result['amount_ml']):.2f} mL 飲水。"
        )

    if result.get("status") == "rejected":
        return update_reply("❌ 已拒絕這筆候選飲水紀錄。")

    return private_reply("無法確認這筆紀錄的狀態。")
