"""One-shot H4 tick + Outbox Discord DM dispatcher (for systemd timer).

Runs:
  1. POST /internal/h4/tick (B3: expire midnight suspended events & enqueue 10-min reminders)
  2. POST /internal/h4/outbox/pending -> send Discord DM -> POST /internal/h4/outbox/ack (B2)

Uses only Python stdlib. Never logs or prints secrets.
"""
import argparse
import hashlib
import re
import json
import os
import sys
import urllib.request

from h4_ui import dispatch_outbox_once

DISCORD_API = "https://discord.com/api/v10"


def _http_json(url: str, headers: dict, payload: dict, timeout: float = 5.0) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def send_discord_dm(bot_token: str, recipient_discord_id: str, content: str, components: list | None, notice_key: str) -> None:
    if not re.fullmatch(r"[0-9]{17,20}", recipient_discord_id):
        raise ValueError("Invalid recipient")
    headers = {"Authorization": f"Bot {bot_token}", "User-Agent": "SmartIntake-H4/1.0"}
    ch = _http_json(f"{DISCORD_API}/users/@me/channels", headers, {"recipient_id": recipient_discord_id})
    channel_id = ch["id"]
    if not re.fullmatch(r"[0-9]{17,20}", channel_id):
        raise ValueError("Invalid channel")
    body = {"content": content, "allowed_mentions": {"parse": []},
            "nonce": hashlib.sha256(notice_key.encode()).hexdigest()[:24], "enforce_nonce": True}
    if components:
        body["components"] = components
    sent = _http_json(f"{DISCORD_API}/channels/{channel_id}/messages", headers, body)
    if not sent.get("id"):
        raise ValueError("Missing message ID")


def run_once(
    api_base: str,
    internal_key: str,
    sender,
    http_post=_http_json,
    *, keyed=False,
) -> dict:
    headers = {"X-SmartIntake-Internal-Key": internal_key}
    base = api_base.rstrip("/")
    tick_res = http_post(f"{base}/internal/h4/tick", headers, {})

    def fetch_pending():
        res = http_post(f"{base}/internal/h4/outbox/pending", headers, {"limit": 50})
        return res.get("items", [])

    def ack_notice(notice_key: str):
        response = http_post(f"{base}/internal/h4/outbox/ack", headers, {"notice_key": notice_key})
        if response.get("outcome") != "acked":
            raise ValueError("Missing acknowledgement")

    dispatch_res = dispatch_outbox_once(fetch_pending, sender, ack_notice, keyed=keyed)
    return {"tick": tick_res, **dispatch_res}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one H4 tick + outbox dispatch cycle.")
    parser.add_argument("--api-base", default=os.environ.get("SMARTINTAKE_API_BASE", "http://127.0.0.1:18081"))
    parser.add_argument("--dry-run", action="store_true", help="Print notices without sending DMs or acking.")
    args = parser.parse_args(argv)

    internal_key = os.environ.get("SMARTINTAKE_API_KEY", "")
    if not internal_key:
        print("SMARTINTAKE_API_KEY is required", file=sys.stderr)
        return 2

    if args.dry_run:
        headers = {"X-SmartIntake-Internal-Key": internal_key}
        res = _http_json(f"{args.api_base.rstrip('/')}/internal/h4/outbox/pending", headers, {"limit": 50})
        print(json.dumps({"dry_run": True, "pending_count": len(res.get("items", []))}))
        return 0

    bot_token = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not bot_token:
        print("DISCORD_BOT_TOKEN is required unless --dry-run is set", file=sys.stderr)
        return 2

    summary = run_once(
        args.api_base,
        internal_key,
        lambda uid, text, comps, key: send_discord_dm(bot_token, uid, text, comps, key),
        keyed=True,
    )
    print(json.dumps({name: len(summary[name]) for name in ("delivered", "failed")}))
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
