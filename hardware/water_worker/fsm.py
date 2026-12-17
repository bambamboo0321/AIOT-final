"""Water scale state machine for H4 (shared session, owner fixed at lift).

Pure logic: no GPIO, no network, no clock of its own. The worker feeds it
stable weight readings and the current binding version, and sends the
actions it returns to the API. Decisions: claude/SmartIntake-H4-Decisions.md
and contracts/h4-session.md v0.2.

States
  NO_OWNER          station unbound; nothing is recorded
  NEED_BASELINE     waiting for the first stable cup placement of the owner
  CHECK_OWN_CUP     a switch happened while a cup was on the scale and the new
                    owner has a remembered baseline: wait for stable readings;
                    within `own_cup_g` of that baseline -> it is the new owner's
                    own untouched cup, so it becomes the baseline at once and
                    the first lift counts; otherwise -> IGNORE_NEXT_LIFT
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
from typing import Callable, Dict, List, Optional

NO_OWNER = "NO_OWNER"
NEED_BASELINE = "NEED_BASELINE"
CHECK_OWN_CUP = "CHECK_OWN_CUP"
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
    # A cup on the scale after a switch is the new owner's own cup when its
    # stable weight is within this of the owner's last baseline.
    own_cup_g: float = 2.0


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
    gone: int = 0
    owner: Optional[str] = None
    # owner -> last cup weight seen as that owner's baseline. Kept by the
    # worker in memory / a local file only; never sent to the API.
    last_baseline: Dict[str, float] = field(default_factory=dict)

    # ---------------------------------------------------------------- binding
    def on_binding(self, version: Optional[int], owner: Optional[str] = None) -> List[Action]:
        """Feed the binding version (None = unbound) and, if the API gives it, the owner id."""
        if version == self.version:
            return []

        first_bind = self.version is None
        self.version = version
        self.owner = owner if version is not None else None
        self.count = 0
        self.gone = 0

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
        if self.state in (CUP_PRESENT, IGNORE_NEXT_LIFT, CHECK_OWN_CUP):
            # A cup is on the scale. If the new owner left their own cup here
            # untouched, give it back to them; otherwise ignore its removal.
            known = self.owner is not None and self.owner in self.last_baseline
            self.state = CHECK_OWN_CUP if known else IGNORE_NEXT_LIFT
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
                self._set_before(weight)
                self.state = CUP_PRESENT
                return [Action("baseline", self.version, weight)]
            return []

        if self.state == CHECK_OWN_CUP:
            if removed:
                # Taken away before it read stable: treat it as the previous
                # owner's cup (not a drink); the next placement is the baseline.
                self.count = 0
                self.gone += 1
                if self.gone >= cfg.removed_reads:
                    self.gone = 0
                    self.state = NEED_BASELINE
                return []
            self.gone = 0
            self.count = self.count + 1 if present else 0
            if self.count >= cfg.present_reads:
                self.count = 0
                if abs(weight - self.last_baseline[self.owner]) <= cfg.own_cup_g:
                    self._set_before(weight)
                    self.state = CUP_PRESENT
                    return [Action("baseline", self.version, weight)]
                self.state = IGNORE_NEXT_LIFT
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
                    self._set_before(weight)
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
                self._set_before(weight)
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
        if self.state in (NO_OWNER, IGNORE_NEXT_LIFT, CHECK_OWN_CUP):
            return
        self._drop_event()
        self.count = 0
        self.state = NEED_BASELINE

    def _set_before(self, weight: float) -> None:
        self.before = weight
        if self.owner is not None:
            self.last_baseline[self.owner] = weight

    def _drop_event(self) -> None:
        self.event_id = None
        self.registered = False
