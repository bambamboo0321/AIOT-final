"""Live push: rate limit, null for rejected samples, never raises."""

import unittest

from water_worker.live import LivePublisher


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


class TestLive(unittest.TestCase):
    def setUp(self):
        self.calls, self.clock = [], Clock()

    def pub(self, fail=False):
        def post(url, headers, body, timeout):
            self.calls.append((url, headers, body, timeout))
            if fail:
                raise TimeoutError("slow")
            return 200
        return LivePublisher("http://api/", "k", "water_scale_01", post=post, clock=self.clock, timeout=5)

    def test_body_and_timeout_cap(self):
        self.assertTrue(self.pub().publish(512.34, "CUP_PRESENT", 3))
        url, headers, body, timeout = self.calls[0]
        self.assertEqual(url, "http://api/internal/scales/live")
        self.assertEqual(headers["X-SmartIntake-Sensor-Key"], "k")
        self.assertEqual((body["kind"], body["weight_g"], body["stable"], body["state"], body["binding_version"]),
                         ("water", 512.3, True, "CUP_PRESENT", 3))
        self.assertLessEqual(timeout, 1.0)

    def test_rejected_sample_sent_as_null(self):
        self.pub().publish(None, "LIFTED", 3)
        body = self.calls[0][2]
        self.assertIsNone(body["weight_g"])
        self.assertFalse(body["stable"])

    def test_rate_limit_and_change(self):
        p = self.pub()
        p.publish(500, "CUP_PRESENT", 1)
        p.publish(500.01, "CUP_PRESENT", 1)       # same after rounding, 0 s later
        self.clock.t = 0.2
        p.publish(500, "LIFTED", 1)               # state changed
        self.clock.t = 0.8
        p.publish(500, "LIFTED", 1)               # 0.6 s later -> heartbeat
        self.assertEqual(len(self.calls), 3)

    def test_failure_dropped(self):
        p = self.pub(fail=True)
        self.assertFalse(p.publish(500, "CUP_PRESENT", 1))
        self.assertEqual((p.sent, p.dropped), (0, 1))


if __name__ == "__main__":
    unittest.main()
