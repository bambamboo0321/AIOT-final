"""Discord confirmation DM for a pending water record, sent at most once per record.

Buttons use the existing custom_id format `si:confirm:{record_id}` and
`si:reject:{record_id}`, handled by the running Discord Receiver.
The bot token comes from the environment, never from code.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

API = "https://discord.com/api/v10"
# Discord requires this User-Agent form for bots.
USER_AGENT = "DiscordBot (https://github.com/bambamboo0321/AIOT-final, 1.0)"
DISCORD_ID = re.compile(r"^[0-9]{17,20}$")


class DiscordUnavailable(Exception):
    pass


class DiscordRejected(Exception):
    pass


def confirm_message(record_id: str, amount_ml: float) -> dict:
    amount = int(amount_ml) if float(amount_ml).is_integer() else round(float(amount_ml), 1)
    return {
        "content": f"💧 偵測到一次喝水：約 **{amount} ml**。是你喝的嗎？",
        "components": [{"type": 1, "components": [
            {"type": 2, "style": 3, "label": "確認", "custom_id": f"si:confirm:{record_id}"},
            {"type": 2, "style": 4, "label": "不是", "custom_id": f"si:reject:{record_id}"},
        ]}],
        "allowed_mentions": {"parse": []},
    }


def http_post(url, token, body, timeout=10.0):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bot {token}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise DiscordUnavailable("network") from None


class DmSender:
    """Sends one DM per record_id; the sent list is kept on disk."""

    def __init__(self, token: str, sent_file, post=http_post):
        if not token:
            raise ValueError("bot token is required")
        self._token = token
        self._post = post
        self.sent_file = Path(sent_file)
        self.sent = set(self.sent_file.read_text().split()) if self.sent_file.exists() else set()

    def send(self, item: dict) -> str:
        record_id, recipient = str(item["record_id"]), str(item["recipient_discord_id"])
        if record_id in self.sent:
            return "duplicate"
        if not DISCORD_ID.match(recipient):
            raise DiscordRejected("BAD_RECIPIENT")
        status, channel = self._call(f"{API}/users/@me/channels", {"recipient_id": recipient})
        status, _ = self._call(f"{API}/channels/{channel['id']}/messages",
                               confirm_message(record_id, item["amount_ml"]))
        self.sent.add(record_id)
        fd = os.open(self.sent_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(record_id + "\n")
        return "sent"

    def _call(self, url, body):
        status, data = self._post(url, self._token, body)
        if status == 429 or status >= 500:
            raise DiscordUnavailable(str(status))
        if not 200 <= status < 300 or not isinstance(data, dict):
            raise DiscordRejected(str(status))
        return status, data
