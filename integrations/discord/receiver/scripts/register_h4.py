"""Print the command plan by default. Explicit --apply only for an authorized guild."""
import argparse
import json
import os
import re
import urllib.request
import urllib.error

commands = [
    {"name": "switch-user", "description": "將兩台秤切換為自己", "type": 1},
    {"name": "scale-status", "description": "查詢兩台秤的綁定與量測狀態", "type": 1},
    {"name": "release-scale", "description": "釋放自己綁定的兩台秤", "type": 1},
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    if not parser.parse_args().apply:
        print(json.dumps(commands, ensure_ascii=False, indent=2))
        return
    app, guild = os.environ["H4_APP_ID"], os.environ["H4_GUILD_ID"]
    if not all(re.fullmatch(r"[0-9]{17,20}", value) for value in (app, guild)):
        raise SystemExit("Invalid application or guild ID")
    url = f"https://discord.com/api/v10/applications/{app}/guilds/{guild}/commands"
    for command in commands:
        req = urllib.request.Request(url, json.dumps(command).encode(), headers={
            "Authorization": "Bot " + os.environ["DISCORD_BOT_TOKEN"],
            "Content-Type": "application/json", "User-Agent": "SmartIntake-H4/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                if json.load(response)["name"] != command["name"]:
                    raise SystemExit("Unexpected Discord response")
        except urllib.error.URLError as exc:
            raise SystemExit(f"Registration failed: {command['name']} ({getattr(exc,'code','network')})") from None
        print("Registered", command["name"])


if __name__ == "__main__":
    main()
