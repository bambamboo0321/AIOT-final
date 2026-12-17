"""In-memory stand-in for the H4 water API, for tests only.

Implements the server rules agreed in the H4 decisions so the worker's
state machine can be checked end to end before the real API exists:
switch suspends the previous owner's open event, baseline resumes the new
owner's suspended event, return computes before - after. Not a reference
implementation of the real API (that is pi-57's RPC work).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

MIN_RECORD_G = 10.0   # aligned with H4 v0.2 API (7a85e0a): >= 10 g raw difference, no upper cap


@dataclass
class Event:
    event_id: str
    owner: str
    version: int
    before_g: float
    state: str = "collecting"     # collecting | suspended | done | incomplete


@dataclass
class Record:
    owner: str
    event_id: str
    amount_ml: float
    status: str = "pending"


@dataclass
class FakeServer:
    version: int = 0
    owner: Optional[str] = None
    baseline_ready: bool = False
    events: Dict[str, Event] = field(default_factory=dict)
    records: List[Record] = field(default_factory=list)
    notices: List[str] = field(default_factory=list)

    # ---------------------------------------------------------------- users
    def switch_to(self, user: str) -> None:
        if user == self.owner:
            return  # same person: no new session, no new baseline
        previous = self.owner
        for e in self.events.values():
            if e.owner == previous and e.state == "collecting":
                e.state = "suspended"
                self.notices.append(f"{previous}: switched to {user}, suspended {e.event_id}")
                break
        else:
            if previous:
                self.notices.append(f"{previous}: switched to {user}, nothing suspended")
        self.owner = user
        self.version += 1
        self.baseline_ready = False

    def end_of_day(self) -> None:
        for e in self.events.values():
            if e.state == "suspended":
                e.state = "incomplete"

    def binding(self) -> Optional[int]:
        return self.version if self.owner else None

    # --------------------------------------------------------------- worker
    def baseline(self, version: int, weight_g: float) -> Optional[Record]:
        if version != self.version or self.owner is None:
            return None
        self.baseline_ready = True
        for e in self.events.values():
            if e.owner == self.owner and e.state == "suspended":
                e.state = "done"
                return self._record(e, weight_g)
        return None

    def start(self, event_id: str, version: int, weight_g: float) -> bool:
        if event_id in self.events:
            return True  # idempotent replay
        if version != self.version or self.owner is None or not self.baseline_ready:
            return False
        self.events[event_id] = Event(event_id, self.owner, version, weight_g)
        return True

    def ret(self, event_id: str, version: int, weight_g: float) -> Optional[Record]:
        e = self.events.get(event_id)
        if e is None or e.state != "collecting":
            return None   # unknown, or suspended by a switch: ignore this reading
        e.state = "done"
        return self._record(e, weight_g)

    def _record(self, e: Event, after_g: float) -> Optional[Record]:
        diff = e.before_g - after_g
        if diff < MIN_RECORD_G:
            return None   # refill, noise or nothing drunk
        amount = round(diff, 2)  # rounding is for display only, after the raw check
        r = Record(e.owner, e.event_id, amount)
        self.records.append(r)
        return r
