"""Client, outbox and Discord DM (no network, no server)."""

import json
import os
import tempfile
import unittest

from water_worker.client import ApiError, H4Client, Unavailable
from water_worker.discord_dm import DiscordRejected, DiscordUnavailable, DmSender, confirm_message
from water_worker.outbox import Outbox


def transport_returning(status, body=None, calls=None):
    def t(method, url, headers, payload):
        if calls is not None:
            calls.append((method, url, headers, payload))
        if status is None:
            raise Unavailable("down")
        return status, body
    return t


class TestClient(unittest.TestCase):
    def test_request_shapes_and_headers(self):
        calls = []
        c = H4Client("http://api/", "k", transport=transport_returning(201, {"ok": 1}, calls))
        req = c.start_request("e1", 3, "s1", 450, "2026-12-16T00:00:00+00:00")
        self.assertEqual(req["body"]["weight_before_g"], 450.0)
        self.assertEqual(c.send(req), {"ok": 1})
        method, url, headers, body = calls[0]
        self.assertEqual((method, url), ("POST", "http://api/internal/sensor/events/start"))
        self.assertEqual(headers["X-SmartIntake-Sensor-Key"], "k")
        self.assertIn("User-Agent", headers)
        self.assertEqual(body["device_id"], "water_scale_01")

    def test_error_mapping(self):
        c = H4Client("http://api", "k", transport=transport_returning(409, {"detail": "NO_BASELINE"}))
        with self.assertRaises(ApiError) as ctx:
            c.binding()
        self.assertEqual((ctx.exception.status, ctx.exception.code), (409, "NO_BASELINE"))
        for status in (500, 503, 429, None):
            with self.subTest(status=status), self.assertRaises(Unavailable):
                H4Client("http://api", "k", transport=transport_returning(status)).binding()
        with self.assertRaises(ApiError) as ctx:
            H4Client("http://api", "k", transport=transport_returning(403, None)).binding()
        self.assertEqual(ctx.exception.code, "HTTP_403")

    def test_key_required(self):
        with self.assertRaises(ValueError):
            H4Client("http://api", "")


class TestOutbox(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = self.dir.name

    def tearDown(self):
        self.dir.cleanup()

    def box(self):
        return Outbox(self.root, (Unavailable,), (ApiError,))

    def test_order_stop_on_unavailable_and_persistence(self):
        box = self.box()
        for n in range(3):
            box.put("x", {"n": n})
        sent = []

        def flaky(item):
            if item["n"] == 1 and not sent[1:]:
                sent.append("fail")
                raise Unavailable("down")
            sent.append(item["n"])

        self.assertEqual(box.flush(flaky), 1)
        self.assertEqual(len(box), 2)
        again = self.box()                       # restart: same directory
        again.put("x", {"n": 3})
        again.flush(flaky)
        self.assertEqual(sent, [0, "fail", 1, 2, 3])
        self.assertEqual(len(again), 0)

    def test_rejected_goes_to_dead_and_queue_continues(self):
        box = self.box()
        box.put("a", {"n": 0})
        box.put("b", {"n": 1})
        dead, done = [], []

        def send(item):
            if item["n"] == 0:
                raise ApiError(409, "VERSION_CONFLICT")
            return "ok"

        box.flush(send, on_done=lambda i, r: done.append(i["n"]), on_dead=lambda i, e: dead.append(e.code))
        self.assertEqual((dead, done), (["VERSION_CONFLICT"], [1]))
        kept = json.loads(next(iter(sorted((box.dead).glob("*.json")))).read_text())
        self.assertEqual(kept["error"], "409 VERSION_CONFLICT")
        self.assertEqual(self.box().put("c", {}).name[:12], "000000000003")   # no reuse of dead seq

    def test_private_permissions(self):
        box = self.box()
        path = box.put("x", {})
        self.assertEqual(os.stat(box.pending).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


class TestDiscord(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.sent = os.path.join(self.dir.name, "sent.txt")
        self.calls = []

    def tearDown(self):
        self.dir.cleanup()

    def post(self, status=200):
        def p(url, token, body):
            self.calls.append((url, body))
            return status, {"id": "555"}
        return p

    ITEM = {"record_id": "r1", "amount_ml": 150.0, "recipient_discord_id": "100000000000000001"}

    def test_buttons_and_dedup_across_restart(self):
        dm = DmSender("t", self.sent, post=self.post())
        self.assertEqual(dm.send(self.ITEM), "sent")
        self.assertEqual(DmSender("t", self.sent, post=self.post()).send(self.ITEM), "duplicate")
        self.assertEqual(len(self.calls), 2)        # open channel + message, once
        ids = [b["custom_id"] for b in self.calls[1][1]["components"][0]["components"]]
        self.assertEqual(ids, ["si:confirm:r1", "si:reject:r1"])
        self.assertIn("150 ml", self.calls[1][1]["content"])

    def test_errors(self):
        with self.assertRaises(DiscordUnavailable):
            DmSender("t", self.sent, post=self.post(503)).send(self.ITEM)
        with self.assertRaises(DiscordRejected):
            DmSender("t", self.sent, post=self.post(403)).send(self.ITEM)
        with self.assertRaises(DiscordRejected):
            DmSender("t", self.sent, post=self.post()).send(dict(self.ITEM, recipient_discord_id="@everyone"))

    def test_message_rounding(self):
        self.assertIn("12.3 ml", confirm_message("r", 12.34)["content"])


if __name__ == "__main__":
    unittest.main()
