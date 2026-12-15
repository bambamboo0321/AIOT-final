"""Offline Discord interaction simulator. Only synthetic keys and test actors."""
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from fastapi.testclient import TestClient
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey

from .service import STATION, create_app

BASE = f"/app/api/stations/{STATION}"
MEMBERS = {"10000000000000000" + str(i): f"U{i}" for i in range(1, 4)}
ACTORS = {name: uid for uid, name in MEMBERS.items()}


@dataclass
class Button:
    actor: str
    version: int
    expires: float
    result: str | None = None


class Receiver:
    def __init__(self, client, verify_key, clock):
        self.client = client
        self.key = verify_key
        self.clock = clock
        self.buttons = {}
        self.commands = {}
        self.lock = Lock()

    def receive(self, timestamp, raw, signature):
        try:
            self.key.verify(timestamp.encode() + raw, bytes.fromhex(signature))
            now = self.clock().timestamp()
            if abs(now - int(timestamp)) > 60:
                return "EXPIRED_INTERACTION"
            message = json.loads(raw)
            actor = MEMBERS.get(message["member"]["user"]["id"])
            if not actor or message["guild_id"] != "test-guild":
                return "FORBIDDEN"
            data = message["data"]
            kind = message["type"]
            if kind == 2 and set(data) == {"name"}:
                command = data["name"]
                if command not in ("switch-user", "scale-status"):
                    return "INVALID_COMMAND"
                command_id = str(message["id"])
                with self.lock:
                    return self.command(actor, command, command_id)
            if kind == 3 and set(data) == {"custom_id"}:
                with self.lock:
                    return self.click(actor, data["custom_id"])
        except (BadSignatureError, ValueError, KeyError, TypeError):
            return "INVALID_INTERACTION"
        return "INVALID_COMMAND"

    def binding(self, actor):
        response = self.client.get(BASE + "/binding", headers={"X-Mock-User": actor})
        response.raise_for_status()
        return response.json()

    @staticmethod
    def status(binding):
        owner = (binding["active_user"] or {}).get("display_name", "未綁定")
        state = "量測中" if binding["measurement_in_progress"] else "閒置"
        return f"飲水秤與食物秤共用 {owner} · v{binding['session_version']} · {state}"

    def command(self, actor, command, command_id):
        if command == "scale-status":
            return self.status(self.binding(actor))
        key = (actor, command_id)
        if key in self.commands:
            return self.commands[key]
        binding = self.binding(actor)
        token = str(uuid4())
        self.buttons[token] = Button(actor, binding["session_version"], self.clock().timestamp()+60)
        result = f"{self.status(binding)}。60 秒內確認切換為 {actor}，輸入 confirm {token}"
        self.commands[key] = result
        return result

    def click(self, actor, token):
        button = self.buttons.get(token)
        if button is None or button.actor != actor:
            return "FORBIDDEN"
        if self.clock().timestamp() >= button.expires:
            return "EXPIRED_BUTTON"
        if button.result is None:
            response = self.client.post(BASE + "/switch", headers={
                "X-Mock-User": actor, "X-CSRF-Token": "mock-" + actor,
                "Origin": "http://127.0.0.1:18084",
            }, json={"request_id": token, "expected_version": button.version})
            body = response.json()
            if response.status_code >= 500:
                return "TEMPORARILY_UNAVAILABLE"
            button.result = (f"{body['outcome']} v{body['committed_version']}" if response.is_success
                             else body["error"]["code"])
        # A duplicate delivery must not present an old result as today's binding.
        return f"請求結果 {button.result}。目前{self.status(self.binding(actor))}"


class Simulator:
    def __init__(self, clock=lambda: datetime.now(timezone.utc)):
        self.clock = clock
        self.signer = SigningKey.generate()
        self.client = TestClient(create_app(clock))
        self.receiver = Receiver(self.client, self.signer.verify_key, clock)

    def packet(self, actor, text, interaction_id=None):
        command, _, token = text.partition(" ")
        click = command == "confirm"
        message = dict(type=3 if click else 2, guild_id="test-guild",
                       id=interaction_id or str(uuid4()),
                       member={"user": {"id": ACTORS.get(actor, "unknown")}},
                       data={"custom_id": token} if click else {"name": text.removeprefix("/")})
        raw = json.dumps(message).encode()
        timestamp = str(int(self.clock().timestamp()))
        signature = self.signer.sign(timestamp.encode() + raw).signature.hex()
        return timestamp, raw, signature

    def send(self, actor, text):
        return self.receiver.receive(*self.packet(actor, text))


def main():
    sim = Simulator()
    print("本機模擬，請輸入 U1 /switch-user、U1 confirm、U2 /scale-status 或 exit")
    last = {}
    with sim.client:
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if line == "exit":
                break
            actor, _, cmd = line.partition(" ")
            if cmd == "confirm":
                cmd += " " + last.get(actor, "")
            result = sim.send(actor, cmd)
            if "confirm " in result:
                last[actor] = result.split()[-1]
            print(result)


if __name__ == "__main__":
    main()
