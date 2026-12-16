"""pi_reader against fake Pi modules (no GPIO): call shape, logging, None passthrough."""

import importlib
import os
import sys
import tempfile
import textwrap
import unittest

FAKES = {
    "lgpio.py": """
        calls = []
        def gpiochip_open(c): calls.append(("open", c)); return 7
        def gpio_claim_output(h, p, v): calls.append(("out", p, v))
        def gpio_claim_input(h, p): calls.append(("in", p))
        def gpiochip_close(h): calls.append(("close", h))
    """,
    "hx711_auto.py": """
        CHIP, SCK, DT = 0, 6, 5
        _seq = iter([(450.0, 0), (None, 3), (float("nan"), 0)])
        def read_stable_weight(handle):
            assert handle == 7
            return next(_seq)
    """,
    "hx711_quality.py": """
        LOG = []
        def log_window(state, weight, rejected): LOG.append((state, weight, rejected))
    """,
    "hx711_runtime_log.py": """
        class SummaryLogger:
            def __init__(self, interval_s): self.rows = []
            def record(self, s, w, r): self.rows.append((s, w, r))
    """,
}


class TestPiReader(unittest.TestCase):
    def test_reads_logs_and_filters(self):
        with tempfile.TemporaryDirectory() as d:
            for name, body in FAKES.items():
                with open(os.path.join(d, name), "w") as fh:
                    fh.write(textwrap.dedent(body))
            os.environ["WATER_HX711_DIR"] = d
            for m in ["water_worker.pi_reader", *[n[:-3] for n in FAKES]]:
                sys.modules.pop(m, None)
            try:
                reader = importlib.import_module("water_worker.pi_reader")
                reader.bind_state(lambda: "CUP_PRESENT")
                self.assertEqual([reader.read(), reader.read(), reader.read()], [450.0, None, None])
                import hx711_quality, lgpio
                self.assertEqual(hx711_quality.LOG[1], ("CUP_PRESENT", None, 3))   # rejected window logged
                self.assertEqual(lgpio.calls[:3], [("open", 0), ("out", 6, 0), ("in", 5)])
                reader._ctx.close()
                self.assertEqual(lgpio.calls[-1], ("close", 7))
            finally:
                os.environ.pop("WATER_HX711_DIR", None)
                sys.path.remove(d)
                for m in ["water_worker.pi_reader", *[n[:-3] for n in FAKES]]:
                    sys.modules.pop(m, None)


if __name__ == "__main__":
    unittest.main()
