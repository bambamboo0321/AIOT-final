"""Water worker: stable readings -> WaterFSM -> H4 API (via outbox) -> Discord DM.

    python3 -m water_worker.runner --check                       # read-only: binding + one live push
    python3 -m water_worker.runner --replay samples.txt          # no GPIO
    python3 -m water_worker.runner --reader water_worker.pi_reader:read

Environment (systemd EnvironmentFile; never in code or Git):
    SMARTINTAKE_API_BASE        default http://127.0.0.1:18081
    SMARTINTAKE_SENSOR_KEY      X-SmartIntake-Sensor-Key (Pi secrets/sensor.env)
    WATER_DEVICE_ID             default water_scale_01
    WATER_BOT_TOKEN_VAR         name of the variable holding the bot token (default DISCORD_BOT_TOKEN);
                                without a token pending records stay queued
    WATER_WORKER_DATA           default hardware/data/water-worker (outbox; 700/600)

Not done here (by decision d / the H4 lab): switch notices and the 10-minute
"still using?" reminder are queued by the server and delivered by the Discord
Receiver side, not by this worker.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .client import ApiError, H4Client, Unavailable
from .discord_dm import DiscordRejected, DiscordUnavailable, DmSender
from .fsm import WaterFSM
from .live import LivePublisher
from .outbox import Outbox

log = logging.getLogger("water_worker")

BINDING_EVERY_S = 5.0
RETRY_EVERY_S = 10.0


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


class Worker:
    def __init__(self, client: H4Client, data_dir, dm: Optional[DmSender] = None,
                 fsm: Optional[WaterFSM] = None, clock: Callable[[], float] = time.time):
        data = Path(data_dir)
        self.client = client
        self.fsm = fsm or WaterFSM()
        self.clock = clock
        self.api = Outbox(data / "api", (Unavailable,), (ApiError,))
        self.dms = Outbox(data / "discord", (DiscordUnavailable,), (DiscordRejected, KeyError))
        self.dm = dm
        # owner -> last baseline weight; local only, never sent to the API.
        self.cups_file = data / "cup-baselines.json"
        self.fsm.last_baseline.update(_load_cups(self.cups_file))
        self._saved_cups = dict(self.fsm.last_baseline)
        self.sessions = {}            # binding version -> session_id
        self.next_binding = 0.0
        self.next_retry = 0.0
        self.events = []              # (kind, detail) for tests and logs
        self._last_state = self.fsm.state

    # ------------------------------------------------------------ binding
    def poll_binding(self) -> None:
        try:
            b = self.client.binding()
        except (Unavailable, ApiError) as exc:
            self._note("binding_unavailable", str(exc))
            return
        if b.get("state") == "unbound":
            version = None
        else:
            version = b["session_version"]
            self.sessions[version] = b["session_id"]
        if version != self.fsm.version:
            self._note("binding", version)
        # owner_id lets the worker recognise an owner's own untouched cup after
        # a switch. Without it (older API) the original rule applies.
        self.fsm.on_binding(version, b.get("owner_id") if version is not None else None)
        self._save_cups()

    # ------------------------------------------------------------ readings
    def on_weight(self, weight: Optional[float]) -> None:
        now = self.clock()
        for a in self.fsm.on_weight(weight):
            at = utc_iso(now)
            if a.kind == "baseline":
                req = self.client.baseline_request(str(uuid.uuid4()), a.version, a.weight_g, at)
            elif a.kind == "start":
                req = self.client.start_request(a.event_id, a.version, self.sessions.get(a.version),
                                                a.weight_g, at)
            else:
                req = self.client.complete_request(a.event_id, a.weight_g, at)
            self.api.put(a.kind, {"request": req, "event_id": a.event_id})
            self._note(a.kind, a.weight_g)
        if self.fsm.state != self._last_state:
            self._last_state = self.fsm.state
            self._save_cups()          # on state changes only, not every reading (SD card)
        self.flush()

    # ------------------------------------------------------------ sending
    def flush(self) -> None:
        self.api.flush(lambda item: self.client.send(item["request"]),
                       on_done=self._api_done, on_dead=self._api_dead)
        if self.dm is not None:
            self.dms.flush(self.dm.send, on_dead=lambda item, exc: self._note("dm_dead", str(exc)))

    def _api_done(self, item: dict, result: dict) -> None:
        kind = item["kind"]
        record = None
        if kind == "return" and result.get("outcome") == "pending":
            record = result
        elif kind == "baseline" and result.get("resumed"):
            record = result["resumed"]
        if kind == "return":
            self._note("outcome", result.get("outcome"))
        if record:
            self.dms.put("dm", {"record_id": record["record_id"], "amount_ml": record["amount_ml"],
                                "recipient_discord_id": record["recipient_discord_id"]})
            self._note("pending", record["amount_ml"])

    def _api_dead(self, item: dict, exc: ApiError) -> None:
        if item["kind"] == "start":
            # UNBOUND / VERSION_CONFLICT / NO_BASELINE: quarantine this lift.
            self.fsm.on_start_refused(item.get("event_id"))
            if exc.code == "NO_BASELINE":
                self.fsm.request_baseline()
        if item["kind"] == "return":
            # Cancelled from the reminder (EVENT_CONFLICT) or never started
            # (NOT_FOUND): no record; the server's baseline is gone, so set a new one.
            self.fsm.request_baseline()
        if item["kind"] == "baseline" and exc.code == "VERSION_CONFLICT":
            self.next_binding = 0.0
        self._note(f"{item['kind']}_refused", exc.code)

    # ------------------------------------------------------------ loop
    def tick(self) -> None:
        now = self.clock()
        if now >= self.next_binding:
            self.next_binding = now + BINDING_EVERY_S
            self.poll_binding()
        if now >= self.next_retry:
            self.next_retry = now + RETRY_EVERY_S
            self.flush()

    def _save_cups(self) -> None:
        cups = {k: round(v, 2) for k, v in self.fsm.last_baseline.items()}
        if cups == self._saved_cups:
            return
        tmp = self.cups_file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(cups, fh)
        os.replace(tmp, self.cups_file)
        self._saved_cups = cups

    def _note(self, kind, detail) -> None:
        self.events.append((kind, detail))
        log.info("%s %s", kind, detail)


def _load_cups(path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {str(k): float(v) for k, v in data.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)} if isinstance(data, dict) else {}


# ---------------------------------------------------------------- sources
def replay_source(path):
    """One reading per line: grams, or '-' for an unstable read; '#' comments."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            yield None if line == "-" else float(line)


def reader_source(spec, interval_s, state_fn=None):
    module, _, name = spec.partition(":")
    mod = importlib.import_module(module)
    if state_fn is not None and hasattr(mod, "bind_state"):
        mod.bind_state(state_fn)
    read = getattr(mod, name)
    while True:
        yield read()
        if interval_s:
            time.sleep(interval_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--check", action="store_true", help="read binding and send one live reading; writes no record")
    src.add_argument("--replay", help="text file of readings (testing)")
    src.add_argument("--reader", help="module:function returning grams or None (water_worker.pi_reader:read)")
    ap.add_argument("--interval", type=float, default=0.0, help="extra sleep between reads (s)")
    ap.add_argument("--no-live", action="store_true", help="do not push live weight")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.umask(0o077)

    key = os.environ.get("SMARTINTAKE_SENSOR_KEY", "")
    if not key:
        print("SMARTINTAKE_SENSOR_KEY is not set", file=sys.stderr)
        return 2
    base = os.environ.get("SMARTINTAKE_API_BASE", "http://127.0.0.1:18081")
    device = os.environ.get("WATER_DEVICE_ID", "water_scale_01")
    client = H4Client(base, key, device_id=device)
    live = None if args.no_live else LivePublisher(base, key, device)

    if args.check:
        try:
            b = client.binding()
            print(json.dumps({"binding": {k: b.get(k) for k in ("state", "session_version")},
                              "session_id_present": bool(b.get("session_id"))}))
        except (Unavailable, ApiError) as exc:
            print(json.dumps({"binding_error": str(exc)}))
            return 1
        if live:
            print(json.dumps({"live_sent": live.publish(None, "NO_OWNER", None)}))
        return 0

    data = os.environ.get("WATER_WORKER_DATA", str(Path(__file__).resolve().parents[1] / "data" / "water-worker"))
    token = os.environ.get(os.environ.get("WATER_BOT_TOKEN_VAR", "DISCORD_BOT_TOKEN"), "")
    dm = DmSender(token, Path(data) / "dm-sent.txt") if token else None
    if dm is None:
        log.warning("bot token not set: pending records stay in the Discord outbox")
    worker = Worker(client, data, dm=dm)
    log.info("start device=%s api=%s data=%s dm=%s live=%s", device, base, data, dm is not None, live is not None)

    source = (replay_source(args.replay) if args.replay
              else reader_source(args.reader, args.interval, lambda: worker.fsm.state))
    try:
        for weight in source:
            worker.tick()
            worker.on_weight(weight)
            if live:
                live.publish(weight, worker.fsm.state, worker.fsm.version)
    except KeyboardInterrupt:          # systemd stops with SIGINT, like the old service
        log.info("stopping")
    worker.flush()
    print(json.dumps({"api_pending": len(worker.api), "dm_pending": len(worker.dms)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
