import math
import unittest

import fakes  # noqa: F401  (sets sys.path)

from smartintake_hw.accuracy import ReferenceItem, Trial, metrics, parse_item, summarize


class ParseItemTest(unittest.TestCase):
    def test_name_and_grams(self):
        self.assertEqual(parse_item("砝碼=233.5"), ReferenceItem("砝碼", 233.5, ""))

    def test_with_source(self):
        item = parse_item(" 水瓶 = 503.2 @ 廚房秤 0.1 g ")
        self.assertEqual((item.name, item.ref_g, item.ref_source), ("水瓶", 503.2, "廚房秤 0.1 g"))

    def test_rejects_bad_input(self):
        for bad in ["no-equals", "x=abc", "x=0", "x=-5", "=10", "x=inf", "x=nan"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_item(bad)


class MetricsTest(unittest.TestCase):
    def test_known_values(self):
        m = metrics([1.0, -1.0, 2.0, -2.0])
        self.assertEqual(m.n, 4)
        self.assertAlmostEqual(m.mae_g, 1.5)
        self.assertAlmostEqual(m.rmse_g, math.sqrt(2.5))
        self.assertAlmostEqual(m.max_abs_error_g, 2.0)
        self.assertAlmostEqual(m.bias_g, 0.0)
        self.assertAlmostEqual(m.sd_g, math.sqrt(10 / 3))

    def test_empty_and_single(self):
        self.assertIsNone(metrics([]).mae_g)
        one = metrics([-0.5])
        self.assertEqual((one.n, one.mae_g, one.max_abs_error_g, one.bias_g), (1, 0.5, 0.5, -0.5))
        self.assertIsNone(one.sd_g)


class TrialAndSummaryTest(unittest.TestCase):
    def test_trial_errors(self):
        t = Trial("A", 100.0, 1, 1, empty_g=0.4, loaded_g=100.9)
        self.assertAlmostEqual(t.measured_g, 100.5)
        self.assertAlmostEqual(t.error_g, 0.5)
        self.assertAlmostEqual(t.abs_error_g, 0.9)
        d = t.to_dict()
        self.assertAlmostEqual(d["error_g"], 0.5)
        self.assertTrue(d["accepted"])

    def test_summary_ignores_redone_trials(self):
        trials = [
            Trial("A", 100.0, 1, 1, 0.0, 150.0, accepted=False),  # redone: bumped the scale
            Trial("A", 100.0, 1, 2, 0.0, 101.0),
            Trial("A", 100.0, 2, 1, 0.0, 99.0),
            Trial("B", 50.0, 1, 1, 1.0, 51.5),
        ]
        s = summarize(trials)
        self.assertEqual((s["accepted_trials"], s["redone_trials"]), (3, 1))
        self.assertEqual(list(s["by_item"]), ["A", "B"])
        self.assertAlmostEqual(s["by_item"]["A"]["net"]["mae_g"], 1.0)
        self.assertAlmostEqual(s["by_item"]["A"]["net"]["bias_g"], 0.0)
        self.assertAlmostEqual(s["by_item"]["B"]["net"]["mae_g"], 0.5)
        self.assertAlmostEqual(s["by_item"]["B"]["abs"]["mae_g"], 1.5)
        self.assertEqual(s["overall"]["net"]["n"], 3)
        self.assertAlmostEqual(s["overall"]["net"]["max_abs_error_g"], 1.0)


if __name__ == "__main__":
    unittest.main()
