import unittest
from datetime import datetime, timedelta, timezone

from fakes import FakeClock

from smartintake_hw.calibration import Calibration
from smartintake_hw.food_scale import FoodScale, FoodScaleError, FoodScaleState
from smartintake_hw.scale import Scale, StabilityConfig, StabilityTimeout
from smartintake_hw.simulated import SimulatedHX711

CAL = Calibration(offset=478_930.0, counts_per_gram=397.49, dt_gpio=17, sck_gpio=27)
TAIPEI = timezone(timedelta(hours=8))


def make(noise=20.0, seed=1, **cfg):
    clock = FakeClock()
    sim = SimulatedHX711(offset=CAL.offset, counts_per_gram=CAL.counts_per_gram,
                         noise_counts=noise, seed=seed)
    scale = Scale(sim, CAL, StabilityConfig(**cfg), sleep=clock.sleep, clock=clock)
    return sim, scale, clock


class ScaleTest(unittest.TestCase):
    def test_reading_converts_to_grams(self):
        sim, scale, _ = make(noise=0)
        sim.set_load_g(100.0)
        r = scale.read()
        self.assertAlmostEqual(r.weight_g, 100.0, places=2)
        self.assertEqual(r.spread_g, 0.0)

    def test_stable_weight_with_normal_noise(self):
        sim, scale, _ = make()
        sim.set_load_g(145.0)
        stable = scale.wait_for_stable(timeout_s=10)
        self.assertAlmostEqual(stable.weight_g, 145.0, delta=0.3)
        self.assertEqual(stable.readings, 3)

    def test_waits_until_load_settles(self):
        sim, scale, _ = make(noise=0)
        # Food being placed: weight climbs for 10 samples, then holds.
        sim.script_loads([10, 40, 80, 120, 140, 144, 146, 145.5, 145.2, 145.0])
        stable = scale.wait_for_stable(timeout_s=10)
        self.assertAlmostEqual(stable.weight_g, 145.0, delta=0.1)
        self.assertGreater(stable.readings, 3)

    def test_timeout_when_never_stable(self):
        sim, scale, clock = make(noise=0)
        sim.script_loads(i * 5.0 for i in range(10_000))  # keeps drifting
        with self.assertRaises(StabilityTimeout) as ctx:
            scale.wait_for_stable(timeout_s=3)
        self.assertGreaterEqual(clock.t, 3)
        self.assertTrue(ctx.exception.last_readings)

    def test_outlier_spike_does_not_shift_weight(self):
        sim, scale, _ = make(noise=0, samples_per_reading=5, tolerance_g=2.0)
        spike = (CAL.offset + 145.0 * CAL.counts_per_gram + 300 - CAL.offset) / CAL.counts_per_gram
        # One spike inside the first reading makes it unstable; later readings are clean.
        sim.script_loads([145.0, 145.0, spike, 145.0, 145.0] + [145.0] * 50)
        stable = scale.wait_for_stable(timeout_s=10)
        self.assertAlmostEqual(stable.weight_g, 145.0, delta=0.05)


class FoodScaleTest(unittest.TestCase):
    def _food(self, **kw):
        sim, scale, _ = make(**kw)
        ids = iter(f"meas_{i}" for i in range(100))
        food = FoodScale(scale, now=lambda: datetime(2026, 12, 14, 22, 0, tzinfo=TAIPEI),
                         new_id=lambda: next(ids))
        return sim, food

    def test_tare_then_net_weight(self):
        sim, food = self._food()
        sim.set_load_g(120.0)  # empty lunch box
        tare = food.tare()
        self.assertAlmostEqual(tare.tare_g, 120.0, delta=0.3)
        self.assertEqual(food.state, FoodScaleState.TARED)

        sim.set_load_g(120.0 + 145.0)  # add food
        m = food.measure()
        self.assertAlmostEqual(m.net_g, 145.0, delta=0.5)
        self.assertEqual(m.warnings, ())
        self.assertEqual(food.state, FoodScaleState.MEASURED)

        d = m.to_dict()
        self.assertEqual(d["device_id"], "food_scale_01")
        self.assertEqual(d["measured_at"], "2026-12-14T22:00:00+08:00")
        self.assertEqual(d["event_type"], "food_weight_measured")
        self.assertEqual(d["measurement_id"], "meas_0")

    def test_measure_before_tare_refused(self):
        _, food = self._food()
        with self.assertRaises(FoodScaleError):
            food.measure()

    def test_nothing_placed_flags_near_zero(self):
        sim, food = self._food()
        sim.set_load_g(50.0)
        food.tare()
        m = food.measure()
        self.assertIn("near_zero", m.warnings)

    def test_removed_container_flags_negative(self):
        sim, food = self._food()
        sim.set_load_g(120.0)
        food.tare()
        sim.set_load_g(0.0)
        m = food.measure()
        self.assertIn("negative_net", m.warnings)
        self.assertLess(m.net_g, 0)

    def test_naive_clock_refused(self):
        sim, scale, _ = make()
        food = FoodScale(scale, now=lambda: datetime(2026, 12, 14))
        with self.assertRaises(FoodScaleError):
            food.tare()

    def test_reset(self):
        sim, food = self._food()
        food.tare()
        food.reset()
        self.assertEqual(food.state, FoodScaleState.IDLE)
        with self.assertRaises(FoodScaleError):
            food.measure()


if __name__ == "__main__":
    unittest.main()
