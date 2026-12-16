import json
import os
import tempfile
import unittest

import fakes  # noqa: F401  (sets sys.path)

from smartintake_hw.calibration import Calibration, CalibrationError
from smartintake_hw.filters import robust_mean

# Hardware B calibration from 2026-12-11 (lead's snapshot) and the 2026-12-14 raw test.
REAL_CAL = {
    "offset": 478932.625,
    "counts_per_gram": 397.4882226980728,
    "calibration_weight_g": 233.5,
    "dt_gpio": 17,
    "sck_gpio": 27,
}


class CalibrationTest(unittest.TestCase):
    def test_load_and_convert(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cal.json")
            with open(path, "w") as f:
                json.dump(REAL_CAL, f)
            cal = Calibration.load(path)
        # 2026-12-14 raw test: empty 478926.9, loaded 536826.5, item about 145 g.
        net = cal.to_grams(536826.5) - cal.to_grams(478926.9)
        self.assertAlmostEqual(net, 145.66, places=1)

    def test_rejects_tiny_factor(self):
        with self.assertRaises(CalibrationError):
            Calibration(offset=0, counts_per_gram=0.5)

    def test_missing_key(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cal.json")
            with open(path, "w") as f:
                json.dump({"offset": 1}, f)
            with self.assertRaises(CalibrationError):
                Calibration.load(path)

    def test_pin_mismatch_refused(self):
        cal = Calibration(**REAL_CAL)
        cal.check_pins(17, 27)
        with self.assertRaises(CalibrationError):
            cal.check_pins(5, 6)

    def test_save_roundtrip(self):
        cal = Calibration(**REAL_CAL)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cal.json")
            cal.save(path)
            self.assertEqual(Calibration.load(path), cal)


class RobustMeanTest(unittest.TestCase):
    def test_keeps_rejected_values(self):
        values = [1000, 1002, 998, 1001, 999, 5000]
        r = robust_mean(values)
        self.assertEqual(r.rejected, (5000,))
        self.assertAlmostEqual(r.value, 1000.0)
        self.assertEqual(len(r.accepted) + len(r.rejected), len(values))

    def test_min_threshold_keeps_normal_noise(self):
        # Real hardware B empty readings (2026-12-14): spread about 90 counts, nothing rejected.
        values = [478956, 478948, 478929, 478928, 478941, 478898, 478869, 478946]
        r = robust_mean(values)
        self.assertEqual(r.rejected, ())
        self.assertEqual(r.threshold, 250.0)

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            robust_mean([])


if __name__ == "__main__":
    unittest.main()
