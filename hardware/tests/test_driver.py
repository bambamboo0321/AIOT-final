import unittest

from fakes import FakeClock, FakeLgpio, FakeLgpioError

from smartintake_hw.hx711_driver import HX711, HX711Timeout, ReservedPinError, check_pins


class PinGuardTest(unittest.TestCase):
    def test_refuses_water_scale_pins(self):
        for dt, sck in [(5, 27), (17, 6), (5, 6)]:
            with self.assertRaises(ReservedPinError):
                HX711(dt=dt, sck=sck, gpio=FakeLgpio([]))

    def test_refuses_same_pin(self):
        with self.assertRaises(ValueError):
            check_pins(17, 17)

    def test_food_scale_pins_allowed(self):
        HX711(dt=17, sck=27, gpio=FakeLgpio([]))


class ReadRawTest(unittest.TestCase):
    def _adc(self, values, **kw):
        clock = FakeClock()
        gpio = FakeLgpio(values, **kw)
        return HX711(dt=17, sck=27, gpio=gpio, sleep=clock.sleep, clock=clock), gpio

    def test_reads_positive_and_negative_values(self):
        adc, gpio = self._adc([478_932, -1, 0x7FFFFF, -(1 << 23)])
        with adc:
            self.assertEqual(adc.read_raw(), 478_932)
            self.assertEqual(adc.read_raw(), -1)
            self.assertEqual(adc.read_raw(), 0x7FFFFF)
            self.assertEqual(adc.read_raw(), -(1 << 23))
        self.assertEqual(gpio.closed, [42])

    def test_waits_while_not_ready(self):
        adc, _ = self._adc([123], ready_after=10)
        with adc:
            self.assertEqual(adc.read_raw(), 123)

    def test_timeout_when_dout_stays_high(self):
        adc, gpio = self._adc([])  # never ready
        with self.assertRaises(HX711Timeout):
            with adc:
                adc.read_raw()
        self.assertEqual(gpio.closed, [42])

    def test_busy_pin_releases_chip_and_raises(self):
        adc, gpio = self._adc([1], busy_pin=17)
        with self.assertRaises(FakeLgpioError):
            adc.open()
        self.assertEqual(gpio.closed, [42])

    def test_read_requires_open(self):
        adc, _ = self._adc([1])
        with self.assertRaises(RuntimeError):
            adc.read_raw()


if __name__ == "__main__":
    unittest.main()
