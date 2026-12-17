"""Own cup after a switch (decision: one "換成我" button, docs/team/h4-decisions.md).

The worker remembers each owner's last cup baseline (memory + local file, never
sent to the API). After a switch, a stable cup within 2 g of the new owner's
own baseline is their untouched cup: it becomes the baseline at once and the
first lift counts. Anything else keeps the rule: the first lift is ignored.
"""

import json
import os
import tempfile
import unittest

from water_worker.client import H4Client
from water_worker.fsm import (CHECK_OWN_CUP, CUP_PRESENT, IGNORE_NEXT_LIFT, NEED_BASELINE,
                              WaterFSM)
from water_worker.runner import Worker

A, B = "user-a", "user-b"
LIFT = (0, 0)


def ids():
    n = iter(range(1, 100))
    return lambda: f"e{next(n)}"


def feed(fsm, *weights):
    out = []
    for w in weights:
        out += [(a.kind, a.version, round(a.weight_g, 2), a.event_id) for a in fsm.on_weight(w)]
    return out


def a_has_cup_on_scale():
    fsm = WaterFSM(new_event_id=ids())
    fsm.on_binding(1, A)
    assert feed(fsm, 450, 450, 450) == [("baseline", 1, 450, None)]
    return fsm


class TestOwnCup(unittest.TestCase):
    def test_a_cup_untouched_while_b_used_food_scale_then_a_drinks(self):
        fsm = a_has_cup_on_scale()
        fsm.on_binding(2, B)                              # B switches, uses only the food scale
        self.assertEqual(fsm.state, IGNORE_NEXT_LIFT)     # B has no cup here
        self.assertEqual(feed(fsm, 450, 450, 450), [])    # A's cup sits untouched
        fsm.on_binding(3, A)                              # A switches back
        self.assertEqual(fsm.state, CHECK_OWN_CUP)
        self.assertEqual(feed(fsm, 450.4, 450.6, 450.5), [("baseline", 3, 450.5, None)])
        self.assertEqual(fsm.state, CUP_PRESENT)
        self.assertEqual(feed(fsm, *LIFT, 400, 400, 400),  # first sip counts, for A
                         [("start", 3, 450.5, "e1"), ("return", 3, 400, "e1")])

    def test_b_takes_a_cup_and_puts_own_cup_first_lift_not_a_drink(self):
        for b_known in (False, True):
            with self.subTest(b_known=b_known):
                fsm = a_has_cup_on_scale()
                if b_known:
                    fsm.last_baseline[B] = 300.0          # B used the scale before, own cup 300 g
                fsm.on_binding(2, B)
                self.assertEqual(feed(fsm, 450, 450, 450), [])   # still A's cup: no match for B
                self.assertEqual(fsm.state, IGNORE_NEXT_LIFT)
                self.assertEqual(feed(fsm, *LIFT), [])           # removing A's cup: not a drink
                self.assertEqual(fsm.state, NEED_BASELINE)
                self.assertEqual(feed(fsm, 300, 300, 300), [("baseline", 2, 300, None)])
                self.assertEqual(feed(fsm, *LIFT)[0][:3], ("start", 2, 300))

    def test_b_lifts_a_cup_before_it_reads_stable(self):
        fsm = a_has_cup_on_scale()
        fsm.last_baseline[B] = 450.0                      # even a same-weight cup...
        fsm.on_binding(2, B)
        self.assertEqual(fsm.state, CHECK_OWN_CUP)
        self.assertEqual(feed(fsm, 450, *LIFT), [])        # ...taken away before 3 stable reads
        self.assertEqual(fsm.state, NEED_BASELINE)

    def test_a_returns_cup_differs_more_than_2_g(self):
        fsm = a_has_cup_on_scale()
        fsm.on_binding(2, B)
        fsm.on_binding(3, A)
        self.assertEqual(feed(fsm, 452.1, 452.1, 452.1), [])   # 2.1 g away: original rule
        self.assertEqual(fsm.state, IGNORE_NEXT_LIFT)
        self.assertEqual(feed(fsm, *LIFT), [])
        self.assertEqual(fsm.state, NEED_BASELINE)

    def test_exactly_2_g_counts_as_own_cup(self):
        fsm = a_has_cup_on_scale()
        fsm.on_binding(2, B)
        fsm.on_binding(3, A)
        self.assertEqual(feed(fsm, 448, 448, 448), [("baseline", 3, 448, None)])

    def test_baseline_follows_drinks_and_refills(self):
        fsm = a_has_cup_on_scale()
        feed(fsm, *LIFT, 400, 400, 400)
        self.assertEqual(fsm.last_baseline[A], 400)
        feed(fsm, 520, 520)                                # refilled in place
        self.assertEqual(fsm.last_baseline[A], 520)

    def test_without_owner_id_original_rule(self):
        fsm = WaterFSM(new_event_id=ids())
        fsm.on_binding(1)
        feed(fsm, 450, 450, 450)
        fsm.on_binding(2)
        fsm.on_binding(3)
        self.assertEqual(fsm.state, IGNORE_NEXT_LIFT)
        self.assertEqual(fsm.last_baseline, {})


class FakeApi:
    """Answers the five sensor endpoints; owner_id in the binding is optional."""

    def __init__(self):
        self.binding = {"state": "active", "session_id": "s1", "session_version": 1, "owner_id": A}
        self.requests = []

    def __call__(self, method, url, headers, body):
        self.requests.append((method, url, body))
        if url.endswith("/binding"):
            return 200, dict(self.binding)
        if url.endswith("/complete"):
            return 200, {"outcome": "pending", "record_id": "r1", "amount_ml": 50,
                         "recipient_discord_id": "100000000000000001"}
        if url.endswith("/baseline"):
            return 200, {"resumed": None}
        return 201, {}


class TestWorkerMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api = FakeApi()

    def tearDown(self):
        self.tmp.cleanup()

    def worker(self):
        w = Worker(H4Client("http://api", "k", transport=self.api), self.tmp.name,
                   fsm=WaterFSM(new_event_id=ids()))
        w.poll_binding()
        return w

    def switch(self, w, version, owner):
        self.api.binding.update(session_version=version, session_id=f"s{version}", owner_id=owner)
        w.poll_binding()

    def test_memory_saved_locally_survives_restart_and_is_not_sent(self):
        w = self.worker()
        for x in (450, 450, 450):
            w.on_weight(x)
        self.switch(w, 2, B)
        path = os.path.join(self.tmp.name, "cup-baselines.json")
        with open(path) as fh:
            self.assertEqual(json.load(fh), {A: 450})
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

        w = self.worker()                                  # restart: memory reloaded from the file
        self.assertEqual(w.fsm.last_baseline, {A: 450})
        self.switch(w, 3, A)
        for x in (450, 450, 450, 0, 0, 400, 400, 400):
            w.on_weight(x)
        kinds = [k for k, _ in w.events if k in ("baseline", "start", "return")]
        self.assertEqual(kinds[-3:], ["baseline", "start", "return"])
        sent = json.dumps([b for _, _, b in self.api.requests if b])
        self.assertNotIn(A, sent)                          # owner ids and memory never sent
        self.assertNotIn("user-", sent)

    def test_api_without_owner_id_keeps_original_rule(self):
        del self.api.binding["owner_id"]
        w = self.worker()
        for x in (450, 450, 450):
            w.on_weight(x)
        self.api.binding.update(session_version=2, session_id="s2")
        w.poll_binding()
        self.assertEqual(w.fsm.state, IGNORE_NEXT_LIFT)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "cup-baselines.json")))


if __name__ == "__main__":
    unittest.main()
