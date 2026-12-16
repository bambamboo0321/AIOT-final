"""Water worker: stable readings -> WaterFSM -> H4 API (via outbox) -> Discord DM.

    python3 -m water_worker.runner --replay samples.txt          # no GPIO
    python3 -m water_worker.runner --reader hx711_auto:read_stable_weight

Environment (e.g. systemd EnvironmentFile; never in code or Git):
    SMARTINTAKE_API_BASE        default http://127.0.0.1:18081
    SMARTINTAKE_SENSOR_KEY      X-SmartIntake-Sensor-Key
    DISCORD_BOT_TOKEN           optional; without it pending records stay queued
    WATER_WORKER_DATA           default hardware/data/water-worker (outbox, logs)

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
        self.sessions = {}            # binding version -> session_id
        self.next_binding = 0.0
        self.next_retry = 0.0
        self.events = []              # (kind, detail) for tests and logs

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
        self.fsm.on_binding(version)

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

    def _note(self, kind, detail) -> None:
        self.events.append((kind, detail))
        log.info("%s %s", kind, detail)


# ---------------------------------------------------------------- sources
def replay_source(path):
    """One reading per line: grams, or '-' for an unstable read; '#' comments."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            yield None if line == "-" else float(line)


def reader_source(spec, interval_s):
    module, _, name = spec.partition(":")
    read = getattr(importlib.import_module(module), name)
    while True:
        yield read()
        time.sleep(interval_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--replay", help="text file of readings (testing)")
    src.add_argument("--reader", help="module:function returning grams or None (e.g. hx711_auto:read_stable_weight)")
    ap.add_argument("--interval", type=float, default=0.2)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    key = os.environ.get("SMARTINTAKE_SENSOR_KEY", "")
    if not key:
        print("SMARTINTAKE_SENSOR_KEY is not set", file=sys.stderr)
        return 2
    data = os.environ.get("WATER_WORKER_DATA", str(Path(__file__).resolve().parents[1] / "data" / "water-worker"))
    token = os.environ.get("DISCORD_BOT_TOKEN", "")
    dm = DmSender(token, Path(data) / "dm-sent.txt") if token else None
    if dm is None:
        log.warning("DISCORD_BOT_TOKEN not set: pending records stay in the Discord outbox")
    worker = Worker(H4Client(os.environ.get("SMARTINTAKE_API_BASE", "http://127.0.0.1:18081"), key),
                    data, dm=dm)

    source = replay_source(args.replay) if args.replay else reader_source(args.reader, args.interval)
    for weight in source:
        worker.tick()
        worker.on_weight(weight)
    worker.flush()
    print(json.dumps({"api_pending": len(worker.api), "dm_pending": len(worker.dms)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
