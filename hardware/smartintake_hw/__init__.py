"""SmartIntake hardware package: HX711 reading, calibration, stability and food scale flow.

Modules do not touch GPIO at import time. Only ``HX711.open()`` imports ``lgpio``
and claims pins, so tests and simulations run on any computer.
"""
