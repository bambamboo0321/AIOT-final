"""Water scale state machine for H4 (shared session, owner fixed at lift).

Pure logic: no GPIO, no network, no clock of its own. The worker feeds it
stable weight readings and the current binding version, and sends the
actions it returns to the API. Decisions: claude/SmartIntake-H4-Decisions.md
and contracts/h4-session.md v0.2.

States
  NO_OWNER          station unbound; nothing is recorded
  NEED_BASELINE     waiting for the first stable cup placement of the owner
  IGNORE_NEXT_LIFT  a switch happened while a cup was on the scale; that cup
                    belongs to the previous owner, so its removal is not a drink
  CUP_PRESENT       cup on the scale; `before` follows the latest stable weight
  LIFTED            cup lifted; event registered at lift time (owner fixed)

Actions
  baseline(weight)            new owner's starting weight; the server also
                              resumes that owner's suspended event with it
  start(event_id, weight)     cup lifted; `weight` is the weight before lifting
  return(event_id, weight)    cup put back after a registered start
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Callable, List, Optional

NO_OWNER = "NO_OWNER"
NEED_BASELINE = "NEED_BASELINE"
IGNORE_NEXT_LIFT = "IGNORE_NEXT_LIFT"
CUP_PRESENT = "CUP_PRESENT"
LIFTED = "LIFTED"


@dataclass(frozen=True)
class Config:
    # Same thresholds as the current hx711_auto.py prototype.
    cup_present_g: float = 80.0
    cup_removed_g: float = 20.0
    present_reads: int = 3
    removed_reads: int = 2


@dataclass(frozen=True)
class Action:
    kind: str                 # "baseline" | "start" | "return"
    version: int
    weight_g: float
    event_id: Optional[str] = None


@dataclass
class WaterFSM:
    config: Config = field(default_factory=Config)
    new_event_id: Callable[[], str] = lambda: str(uuid.uuid4())

    state: str = NO_OWNER
    version: Optional[int] = None
    before: Optional[float] = None
    event_id: Optional[str] = None
    registered: bool = False
    count: int = 0

    # ---------------------------------------------------------------- binding
    def on_binding(self, version: Optional[int]) -> List[Action]:
        """Feed the binding version read from the API (None = unbound)."""
        if version == self.version:
            return []

        first_bind = self.version is None
        self.version = version
        self.count = 0

        if version is None:
            # Released / unbound: the server suspends any open event.
            self._drop_event()
            self.state = NO_OWNER
            return []

        if first_bind:
            # Worker start or first binding: any cup on the scale now counts
            # as this owner's baseline after it reads stable.
            self._drop_event()
            self.state = NEED_BASELINE
            return []

        # A real switch. The server has already suspended the previous
        # owner's open event; no later reading may be used for it.
        if self.state == CUP_PRESENT:
            self.state = IGNORE_NEXT_LIFT
        elif self.state == IGNORE_NEXT_LIFT:
            pass  # the old cup is still on the scale
        else:
            self.state = NEED_BASELINE
        self._drop_event()
        return []

    # --------------------------------------------------------------- readings
    def on_weight(self, weight: Optional[float]) -> List[Action]:
        """Feed one reading; None means unstable or rejected samples."""
        if weight is None:
            self.count = 0
            return []

        cfg = self.config
        present = weight > cfg.cup_present_g
        removed = weight < cfg.cup_removed_g

        if self.state == NO_OWNER:
            return []

        if self.state == NEED_BASELINE:
            self.count = self.count + 1 if present else 0
            if self.count >= cfg.present_reads:
                self.count = 0
                self.before = weight
                self.state = CUP_PRESENT
                return [Action("baseline", self.version, weight)]
            return []

        if self.state == IGNORE_NEXT_LIFT:
            self.count = self.count + 1 if removed else 0
            if self.count >= cfg.removed_reads:
                self.count = 0
                self.state = NEED_BASELINE
            return []

        if self.state == CUP_PRESENT:
            if removed:
                self.count += 1
                if self.count >= cfg.removed_reads:
                    self.count = 0
                    self.event_id = self.new_event_id()
                    self.registered = True  # until the API says otherwise
                    self.state = LIFTED
                    return [Action("start", self.version, self.before, self.event_id)]
            else:
                self.count = 0
                if present:
                    self.before = weight
            return []

        if self.state == LIFTED:
            self.count = self.count + 1 if present else 0
            if self.count >= cfg.present_reads:
                self.count = 0
                actions = []
                if self.registered:
                    actions.append(Action("return", self.version, weight, self.event_id))
                # Unregistered (start refused): the lift is quarantined and
                # nothing is sent; the reading simply becomes the new `before`.
                self.before = weight
                self._drop_event()
                self.state = CUP_PRESENT
                return actions
            return []

        raise AssertionError(f"unknown state {self.state}")

    # ---------------------------------------------------------- API feedback
    def on_start_refused(self, event_id: str) -> None:
        """The API refused `start` (UNBOUND, VERSION_CONFLICT, no baseline)."""
        if self.event_id == event_id:
            self.registered = False

    def request_baseline(self) -> None:
        """The server has no baseline for this owner any more.

        Happens when a return is refused (the event was cancelled from the
        10-minute reminder, or its start never registered) or a start is
        refused with NO_BASELINE. The server clears the baseline at start, so
        without a new one every later lift would be refused. The next stable
        cup placement becomes the new baseline.
        """
        if self.state in (NO_OWNER, IGNORE_NEXT_LIFT):
            return
        self._drop_event()
        self.count = 0
        self.state = NEED_BASELINE

    def _drop_event(self) -> None:
        self.event_id = None
        self.registered = False
