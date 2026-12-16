"""Register H4 Discord guild slash commands (/switch-user, /scale-status).

Follows register_water_command.py conventions. Uses POST per command so existing
/water and /ping guild commands are preserved. Deployment/execution is done by pi.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from h4_switch_ui import COMMAND_DEFINITIONS  # noqa: E402

DEFAULT_APP_ID = "1569910948523671563"
DEFAULT_GUILD_ID = "1569918753603461130"
DEFAULT_ENV_PATH = Path("/home/pi/smartintake/secrets/discord.env")


def _load_token(env_path: Path) -> str:
    if os.environ.get("DISCORD_BOT_TOKEN"):
        return os.environ["DISCORD_BOT_TOKEN"]
    if not env_path.exists():
        raise SystemExit(f"FAIL: DISCORD_BOT_TOKEN not in env and {env_path} not found")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if sep and name.strip() == "DISCORD_BOT_TOKEN":
            return value.strip().strip('"').strip("'")
    raise SystemExit("FAIL: DISCORD_BOT_TOKEN missing")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Register /switch-user and /scale-status guild commands.")
    parser.add_argument("--app-id", default=os.environ.get("DISCORD_APP_ID", DEFAULT_APP_ID))
    parser.add_argument("--guild-id", default=os.environ.get("DISCORD_GUILD_ID", DEFAULT_GUILD_ID))
    parser.add_argument("--env-path", type=Path, default=DEFAULT_ENV_PATH)
    parser.add_argument("--dry-run", action="store_true", help="Print command payloads without calling Discord.")
    args = parser.parse_args(argv)

    url = f"https://discord.com/api/v10/applications/{args.app_id}/guilds/{args.guild_id}/commands"
    if args.dry_run:
        print(json.dumps({"url": url, "commands": COMMAND_DEFINITIONS}, ensure_ascii=False, indent=2))
        return 0

    token = _load_token(args.env_path)
    for cmd in COMMAND_DEFINITIONS:
        req = urllib.request.Request(
            url,
            data=json.dumps(cmd).encode("utf-8"),
            headers={
                "Authorization": f"Bot {token}",
                "Content-Type": "application/json",
                "User-Agent": "SmartIntake-H4/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.load(resp)
        except urllib.error.HTTPError as err:
            print(f"FAIL: /{cmd['name']} Discord HTTP {err.code}", file=sys.stderr)
            return 1
        except urllib.error.URLError:
            print(f"FAIL: /{cmd['name']} Discord connection unavailable", file=sys.stderr)
            return 1

        if result.get("name") != cmd["name"]:
            print(f"FAIL: Unexpected response for /{cmd['name']}", file=sys.stderr)
            return 1
        print(f"PASS: /{result['name']} registered (Command ID: {result.get('id')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
