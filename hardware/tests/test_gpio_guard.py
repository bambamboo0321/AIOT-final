import unittest

import fakes  # noqa: F401  (sets sys.path)

from smartintake_hw.gpio_guard import PinBusyError, ensure_pins_free, parse_gpioinfo

# Captured on the Pi on 2026-12-14 (gpioinfo | grep GPIO 5/6/17/27), plus a non-GPIO line.
PI_OUTPUT = """gpiochip0 - 58 lines:
\tline   5:\t"GPIO5"         \tinput consumer="lg"
\tline   6:\t"GPIO6"         \toutput consumer="lg"
\tline  17:\t"GPIO17"        \tinput
\tline  27:\t"GPIO27"        \toutput
\tline  44:\t"SDA0"          \tinput
"""


class GpioGuardTest(unittest.TestCase):
    def test_parse(self):
        status = parse_gpioinfo(PI_OUTPUT)
        self.assertEqual(status, {5: "lg", 6: "lg", 17: None, 27: None})

    def test_food_pins_free(self):
        ensure_pins_free([17, 27], run=lambda: PI_OUTPUT)

    def test_busy_pins_refused(self):
        with self.assertRaises(PinBusyError):
            ensure_pins_free([5, 6], run=lambda: PI_OUTPUT)
        busy = PI_OUTPUT.replace('"GPIO17"        \tinput', '"GPIO17"        \tinput consumer="other"')
        with self.assertRaises(PinBusyError):
            ensure_pins_free([17, 27], run=lambda: busy)

    def test_unknown_pin_refused(self):
        with self.assertRaises(PinBusyError):
            ensure_pins_free([22], run=lambda: PI_OUTPUT)


if __name__ == "__main__":
    unittest.main()
