import contextlib
import io
import json
import unittest
from datetime import datetime, timezone

from fakes import FakeClock  # noqa: F401  (also puts smartintake_hw on sys.path)

from smartintake_hw.calibration import Calibration
from smartintake_hw.live import (
    EMPTY, LOADED, SETTLING, BindingPoller, LiveMonitor, LivePublisher, LiveSample, classify,
)
from smartintake_hw.scale import Scale, StabilityConfig
from smartintake_hw.simulated import SimulatedHX711


def make_monitor(noise=0.0, window=3, empty_g=5.0):
    sim = SimulatedHX711(noise_counts=noise, seed=1)
    cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
    scale = Scale(sim, cal, StabilityConfig(window=window), sleep=lambda s: None)
    return sim, LiveMonitor(scale, empty_g=empty_g)


class Recorder:
    """Fake transport: records calls, answers with queued (status, json) or raises."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body, timeout))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class ClassifyTest(unittest.TestCase):
    def test_states(self):
        self.assertEqual(classify(None, False), SETTLING)
        self.assertEqual(classify(300.0, False), SETTLING)
        self.assertEqual(classify(0.4, True), EMPTY)
        self.assertEqual(classify(-12.0, True), EMPTY)
        self.assertEqual(classify(4.99, True, empty_g=5.0), EMPTY)
        self.assertEqual(classify(5.0, True, empty_g=5.0), LOADED)


def make_tracking(**kw):
    sim = SimulatedHX711(noise_counts=0)
    cal = Calibration(offset=sim.offset, counts_per_gram=sim.counts_per_gram)
    scale = Scale(sim, cal, StabilityConfig(window=3), sleep=lambda s: None)
    now = [0.0]
    mon = LiveMonitor(scale, clock=lambda: now[0], **kw)

    def run(load_g, seconds):
        """Hold a load for ``seconds``, one reading a second; return the last sample."""
        sim.set_load_g(load_g)
        for _ in range(seconds):
            now[0] += 1.0
            sample = mon.step()
        return sample

    return mon, run


class ZeroTrackTest(unittest.TestCase):
    def test_empty_scale_is_rezeroed_after_the_hold(self):
        _, run = make_tracking()
        self.assertAlmostEqual(run(3.0, 8).weight_g, 3.0, delta=0.05)  # not yet 10 s
        self.assertAlmostEqual(run(3.0, 10).weight_g, 0.0, delta=0.05)

    def test_follows_slow_drift_past_the_window(self):
        mon, run = make_tracking()
        for drift in (3.0, 6.0, 9.0, 12.0):
            sample = run(drift, 20)
        self.assertEqual(sample.state, EMPTY)
        self.assertAlmostEqual(sample.weight_g, 0.0, delta=0.05)
        self.assertAlmostEqual(mon.zero_g, 12.0, delta=0.05)
        self.assertAlmostEqual(run(12.0 + 200.0, 5).weight_g, 200.0, delta=0.05)

    def test_a_load_is_never_zeroed(self):
        mon, run = make_tracking()
        self.assertAlmostEqual(run(5.5, 60).weight_g, 5.5, delta=0.05)
        self.assertAlmostEqual(run(16.0, 60).weight_g, 16.0, delta=0.05)
        self.assertEqual(mon.zero_g, 0.0)

    def test_a_load_restarts_the_timer(self):
        _, run = make_tracking()
        run(3.0, 9)
        run(100.0, 4)
        self.assertAlmostEqual(run(3.0, 8).weight_g, 3.0, delta=0.05)

    def test_never_moves_beyond_the_limit(self):
        mon, run = make_tracking(zero_limit_g=6.5)
        for drift in (3.0, 6.0, 9.0):
            sample = run(drift, 20)
        self.assertAlmostEqual(mon.zero_g, 6.0, delta=0.05)
        self.assertAlmostEqual(sample.weight_g, 3.0, delta=0.05)

    def test_off_when_hold_is_zero(self):
        mon, run = make_tracking(zero_track_s=0)
        self.assertAlmostEqual(run(3.0, 60).weight_g, 3.0, delta=0.05)
        self.assertEqual(mon.zero_g, 0.0)


class LiveMonitorTest(unittest.TestCase):
    def test_settles_after_window_and_tracks_load(self):
        sim, mon = make_monitor(window=3)
        sim.set_load_g(612.0)
        first = [mon.step() for _ in range(2)]
        self.assertTrue(all(s.state == SETTLING and s.weight_g is None for s in first))
        third = mon.step()
        self.assertTrue(third.stable)
        self.assertEqual(third.state, LOADED)
        self.assertAlmostEqual(third.weight_g, 612.0, delta=0.05)

    def test_change_makes_it_unstable_until_the_new_window_agrees(self):
        sim, mon = make_monitor(window=3)
        sim.set_load_g(612.0)
        for _ in range(3):
            mon.step()
        sim.set_load_g(0.0)
        self.assertEqual(mon.step().state, SETTLING)
        self.assertEqual(mon.step().state, SETTLING)
        last = mon.step()
        self.assertEqual(last.state, EMPTY)
        self.assertAlmostEqual(last.weight_g, 0.0, delta=0.05)

    def test_realistic_noise_still_settles(self):
        sim, mon = make_monitor(noise=20.0)  # about 0.05 g
        sim.set_load_g(227.0)
        samples = [mon.step() for _ in range(5)]
        self.assertTrue(samples[-1].stable)
        self.assertAlmostEqual(samples[-1].weight_g, 227.0, delta=0.5)


class BindingPollerTest(unittest.TestCase):
    def poller(self, transport, clock):
        return BindingPoller("http://api/", "k", "food_scale_01", transport=transport, clock=clock)

    def test_reads_version_and_caches_for_five_seconds(self):
        clock = FakeClock()
        t = Recorder((200, {"state": "active", "session_id": "s", "session_version": 7}))
        p = self.poller(t, clock)
        self.assertEqual(p.current(), 7)
        clock.sleep(4.9)
        self.assertEqual(p.current(), 7)
        self.assertEqual(len(t.calls), 1)
        clock.sleep(0.2)
        p.current()
        self.assertEqual(len(t.calls), 2)
        method, url, headers, body, timeout = t.calls[0]
        self.assertEqual((method, url, body), ("GET", "http://api/internal/sensor/devices/food_scale_01/binding", None))
        self.assertEqual(headers["X-SmartIntake-Sensor-Key"], "k")
        self.assertLessEqual(timeout, 1.0)

    def test_failures_and_unbound_give_none_not_a_stale_version(self):
        clock = FakeClock()
        t = Recorder((200, {"state": "active", "session_version": 3}), (403, None),
                     OSError("down"), (200, {"state": "unbound", "session_version": 4}),
                     (200, {"state": "active", "session_version": "5"}))
        p = self.poller(t, clock)
        self.assertEqual(p.current(), 3)
        for expected_status in (403, None, 200, 200):
            clock.sleep(5)
            self.assertIsNone(p.current())
            self.assertEqual(p.last_status, expected_status)


class LivePublisherTest(unittest.TestCase):
    def publisher(self, transport, clock):
        fixed = datetime(2026, 12, 16, 4, 5, 10, tzinfo=timezone.utc)
        return LivePublisher("http://api", "k", "food_scale_01", transport=transport, clock=clock,
                             now=lambda: fixed)

    def test_body_matches_scale_live_contract(self):
        t = Recorder((200, {"status": "ok"}))
        pub = self.publisher(t, FakeClock())
        self.assertTrue(pub.publish(LiveSample(612.04, True, LOADED), 7))
        method, url, headers, body, timeout = t.calls[0]
        self.assertEqual((method, url), ("POST", "http://api/internal/scales/live"))
        self.assertEqual(body, {
            "device_id": "food_scale_01", "kind": "food", "weight_g": 612.0, "stable": True,
            "state": "LOADED", "binding_version": 7, "observed_at": "2026-12-16T04:05:10.000+00:00",
        })
        self.assertLessEqual(timeout, 1.0)
        json.dumps(body)  # serialisable

    def test_unstable_sends_null_weight(self):
        t = Recorder((200, None))
        pub = self.publisher(t, FakeClock())
        pub.publish(LiveSample(None, False, SETTLING), None)
        self.assertIsNone(t.calls[0][3]["weight_g"])
        self.assertFalse(t.calls[0][3]["stable"])

    def test_same_value_is_throttled_but_changes_go_out_at_once(self):
        clock = FakeClock()
        t = Recorder((200, None))
        pub = self.publisher(t, clock)
        s = LiveSample(612.0, True, LOADED)
        self.assertTrue(pub.publish(s, 7))
        clock.sleep(0.2)
        self.assertFalse(pub.publish(LiveSample(612.02, True, LOADED), 7))  # rounds to the same 612.0
        self.assertTrue(pub.publish(s, 8))                                # binding changed
        clock.sleep(0.6)
        self.assertTrue(pub.publish(s, 8))                                # heartbeat
        self.assertEqual(len(t.calls), 3)

    def test_failures_are_counted_never_raised(self):
        clock = FakeClock()
        pub = self.publisher(Recorder(OSError("timeout"), (403, None), (200, None)), clock)
        results = []
        for weight in (1.0, 2.0, 3.0):
            results.append(pub.publish(LiveSample(weight, True, EMPTY), None))
        self.assertEqual(results, [False, False, True])
        self.assertEqual((pub.sent, pub.dropped, pub.last_status), (1, 2, 200))


class ScriptTest(unittest.TestCase):
    def run_script(self, *argv):
        import os
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import food_scale_live
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = food_scale_live.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_simulated_dry_run_plays_a_meal(self):
        code, out, _ = self.run_script("--simulate", "--dry-run", "--readings", "46", "--sample-interval-s", "0")
        self.assertEqual(code, 0)
        bodies = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(bodies), 46)
        self.assertTrue(all(b["kind"] == "food" and b["device_id"] == "food_scale_01" for b in bodies))
        loaded = [b["weight_g"] for b in bodies if b["state"] == LOADED]
        self.assertTrue(any(abs(w - 612) < 1 for w in loaded))
        self.assertTrue(any(abs(w - 227) < 1 for w in loaded))
        self.assertIn(EMPTY, {b["state"] for b in bodies})
        self.assertTrue(all(b["weight_g"] is None for b in bodies if b["state"] == SETTLING))

    def test_needs_a_key_unless_dry_run(self):
        import os
        old = os.environ.pop("SMARTINTAKE_SENSOR_KEY", None)
        try:
            code, _, err = self.run_script("--simulate", "--readings", "1")
        finally:
            if old is not None:
                os.environ["SMARTINTAKE_SENSOR_KEY"] = old
        self.assertEqual(code, 1)
        self.assertIn("SMARTINTAKE_SENSOR_KEY", err)


if __name__ == "__main__":
    unittest.main()
