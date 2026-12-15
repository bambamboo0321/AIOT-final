import json
import urllib.request
import urllib.error
from pathlib import Path

APP_ID = "1569910948523671563"
GUILD_ID = "1569918753603461130"

env_path = Path("/home/pi/smartintake/secrets/discord.env")

config = {}
for line in env_path.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    name, separator, value = line.partition("=")
    if separator:
        config[name.strip()] = value.strip().strip('"').strip("'")

token = config.get("DISCORD_BOT_TOKEN")
if not token:
    raise SystemExit("FAIL: DISCORD_BOT_TOKEN missing")

url = (
    f"https://discord.com/api/v10/applications/{APP_ID}"
    f"/guilds/{GUILD_ID}/commands"
)

command = {
    "name": "water",
    "description": "SmartIntake 飲水紀錄與查詢",
    "type": 1,
    "options": [
        {
            "name": "add",
            "description": "新增手動飲水紀錄",
            "type": 1,
            "options": [
                {
                    "name": "amount",
                    "description": "飲水量（mL）",
                    "type": 4,
                    "required": True,
                    "min_value": 1,
                    "max_value": 3000
                }
            ]
        },
        {
            "name": "today",
            "description": "查詢今日飲水量",
            "type": 1
        }
    ]
}

# H2-5: Register pending confirmation command
if not any(
    option.get("name") == "pending"
    for option in command["options"]
):
    command["options"].append({
        "name": "pending",
        "description": "查看並確認感測器飲水紀錄",
        "type": 1
    })

# P1-4: Register water stats
if not any(
    option.get("name") == "stats"
    for option in command["options"]
):
    command["options"].append({
        "name": "stats",
        "description": "查詢最近 30 天飲水統計",
        "type": 1
    })

request = urllib.request.Request(
    url,
    data=json.dumps(command).encode("utf-8"),
    headers={
        "Authorization": f"Bot {token}",
        "Content-Type": "application/json",
        "User-Agent": "SmartIntake-N5/1.0"
    },
    method="POST"
)

try:
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.load(response)

    if result.get("name") != "water":
        raise SystemExit("FAIL: Unexpected command response")

    print("PASS: Discord /water registered")
    print("PASS: Guild command created or updated")
    print("Command ID:", result.get("id"))
    print("Subcommands:", ", ".join(
        option["name"] for option in result.get("options", [])
    ))

except urllib.error.HTTPError as error:
    print("FAIL: Discord HTTP", error.code)
    raise SystemExit(1)
except urllib.error.URLError as error:
    print("FAIL: Discord connection unavailable")
    raise SystemExit(1)
