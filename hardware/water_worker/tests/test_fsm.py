"""State machine + fake server scenarios for the H4 water scale.

Run from the hardware folder (no hardware, no packages needed):
    cd hardware && python3 -m unittest discover -s water_worker/tests -t . -v
"""

import itertools
import unittest

from water_worker.fake_server import FakeServer
from water_worker.fsm import (
    CUP_PRESENT, IGNORE_NEXT_LIFT, LIFTED, NEED_BASELINE, NO_OWNER, WaterFSM,
)

EMPTY = 0.0


class Rig:
    """Wires the state machine to the fake server the way the worker will."""

    def __init__(self):
        ids = (f"e{i}" for i in itertools.count(1))
        self.fsm = WaterFSM(new_event_id=lambda: next(ids))
        self.server = FakeServer()
        self.sent = []

    def poll(self):
        self.fsm.on_binding(self.server.binding())

    def switch(self, user):
        self.server.switch_to(user)
        self.poll()

    def hold(self, weight, reads=3):
        """Feed `reads` stable readings of `weight` and deliver actions."""
        for _ in range(reads):
            for a in self.fsm.on_weight(weight):
                self.sent.append(a)
                if a.kind == "baseline":
                    self.server.baseline(a.version, a.weight_g)
                elif a.kind == "start":
                    if not self.server.start(a.event_id, a.version, a.weight_g):
                        self.fsm.on_start_refused(a.event_id)
                elif a.kind == "return":
                    self.server.ret(a.event_id, a.version, a.weight_g)

    def drink(self, before, after):
        self.hold(before)
        self.hold(EMPTY)
        self.hold(after)

    def records(self):
        return [(r.owner, r.amount_ml) for r in self.server.records]


class TestNormal(unittest.TestCase):
    def test_unbound_records_nothing(self):
        rig = Rig()
        rig.poll()
        rig.drink(450, 300)
        self.assertEqual(rig.fsm.state, NO_OWNER)
        self.assertEqual(rig.sent, [])

    def test_first_cup_is_baseline_then_drink(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        self.assertEqual(rig.fsm.state, CUP_PRESENT)
        self.assertEqual([a.kind for a in rig.sent], ["baseline"])
        rig.hold(EMPTY)
        self.assertEqual(rig.fsm.state, LIFTED)
        rig.hold(300)
        self.assertEqual(rig.records(), [("U1", 150.0)])
        self.assertEqual([a.kind for a in rig.sent], ["baseline", "start", "return"])

    def test_owner_fixed_at_lift_start_carries_weight_before(self):
        rig = Rig()
        rig.switch("U1")
        rig.drink(450, 300)
        start = next(a for a in rig.sent if a.kind == "start")
        self.assertEqual(start.weight_g, 450)

    def test_refill_and_noise_create_no_record(self):
        rig = Rig()
        rig.switch("U1")
        rig.drink(450, 500)   # refill
        rig.drink(500, 497)   # 3 g noise
        self.assertEqual(rig.records(), [])

    def test_record_minimum_10_g_no_upper_cap(self):
        rig = Rig()
        rig.switch("U1")
        rig.drink(800, 791)   # 9 g: noise
        rig.drink(791, 781)   # exactly 10
        rig.drink(900, 300)   # 600: no upper cap
        self.assertEqual(rig.records(), [("U1", 10.0), ("U1", 600.0)])

    def test_threshold_uses_raw_difference_not_rounded(self):
        rig = Rig()
        rig.switch("U1")
        rig.drink(400.0, 390.001)   # 9.999 g raw (would round to 10.00): no record
        rig.drink(390.001, 380.001) # 10.000 g raw: record
        self.assertEqual(rig.records(), [("U1", 10.0)])

    def test_unstable_readings_reset_counters(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450, reads=2)
        rig.fsm.on_weight(None)
        rig.hold(450, reads=2)
        self.assertEqual(rig.fsm.state, NEED_BASELINE)
        rig.hold(450, reads=1)
        self.assertEqual(rig.fsm.state, CUP_PRESENT)


class TestSwitch(unittest.TestCase):
    def test_switch_with_old_cup_on_scale_ignores_first_lift(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.switch("U2")
        self.assertEqual(rig.fsm.state, IGNORE_NEXT_LIFT)
        rig.hold(EMPTY)                 # U1's cup taken away: not a drink
        rig.hold(380)                   # U2's cup placed: baseline
        rig.drink(380, 280)
        self.assertEqual(rig.records(), [("U2", 100.0)])
        self.assertEqual([a.kind for a in rig.sent].count("start"), 1)

    def test_switch_while_lifted_suspends_and_resumes(self):
        """The decision example: 450 g lifted, switch away and back, 300 g."""
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.hold(EMPTY)                 # U1 lifts: event e1 owned by U1
        rig.switch("U2")                # e1 suspended, U1 notified
        self.assertEqual(rig.fsm.state, NEED_BASELINE)
        rig.hold(380)                   # U2 baseline, never used for e1
        rig.drink(380, 330)             # U2 drinks 50
        rig.switch("U1")                # U2's cup still on the scale
        rig.hold(EMPTY)                 # U2 removes cup: ignored
        rig.hold(300)                   # U1 puts back: baseline resumes e1
        self.assertEqual(sorted(rig.records()), [("U1", 150.0), ("U2", 50.0)])
        self.assertTrue(any(n.startswith("U1: switched to U2, suspended e1") for n in rig.server.notices))

    def test_resume_with_refill_creates_no_record(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.hold(EMPTY)
        rig.switch("U2")
        rig.switch("U1")                # back before U2 placed anything
        rig.hold(500)
        self.assertEqual(rig.records(), [])
        self.assertEqual(rig.fsm.before, 500)

    def test_suspended_not_resumed_same_day_becomes_incomplete(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.hold(EMPTY)
        rig.switch("U2")
        rig.hold(380)
        rig.server.end_of_day()
        rig.switch("U1")
        rig.hold(EMPTY)
        rig.hold(300)
        self.assertEqual(rig.records(), [])
        self.assertEqual(rig.server.events["e1"].state, "incomplete")

    def test_start_refused_quarantines_lift(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.server.baseline_ready = False   # e.g. server lost baseline
        rig.drink(450, 300)
        self.assertEqual(rig.records(), [])
        self.assertNotIn("return", [a.kind for a in rig.sent])

    def test_three_users_rotation_no_wrong_owner(self):
        rig = Rig()
        order = ["U1", "U2", "U3", "U1", "U3", "U2", "U1"]
        cup = {"U1": 450.0, "U2": 380.0, "U3": 520.0}
        expected = []
        for i, user in enumerate(order):
            rig.switch(user)
            if i:
                rig.hold(EMPTY)          # previous owner's cup removed
            rig.hold(cup[user])
            after = cup[user] - 100
            rig.drink(cup[user], after)
            cup[user] = after
            expected.append((user, 100.0))
        self.assertEqual(rig.records(), expected)

    def test_unbind_drops_open_event(self):
        rig = Rig()
        rig.switch("U1")
        rig.hold(450)
        rig.hold(EMPTY)
        rig.server.owner = None
        rig.poll()
        self.assertEqual(rig.fsm.state, NO_OWNER)
        rig.hold(300)
        self.assertEqual(rig.records(), [])


class TestRequestBaseline(unittest.TestCase):
    def test_after_refused_return_next_placement_is_baseline(self):
        from water_worker.fsm import WaterFSM, NEED_BASELINE, CUP_PRESENT
        fsm = WaterFSM()
        fsm.on_binding(1)
        for w in (450, 450, 450, 0, 0, 300, 300, 300):
            fsm.on_weight(w)
        self.assertEqual(fsm.state, CUP_PRESENT)
        fsm.request_baseline()
        self.assertEqual(fsm.state, NEED_BASELINE)
        acts = [a.kind for w in (300, 300, 300) for a in fsm.on_weight(w)]
        self.assertEqual(acts, ["baseline"])

    def test_ignored_when_unbound_or_old_cup(self):
        from water_worker.fsm import WaterFSM, NO_OWNER
        fsm = WaterFSM()
        fsm.request_baseline()
        self.assertEqual(fsm.state, NO_OWNER)


if __name__ == "__main__":
    unittest.main()
