"""Calibration file: converts raw HX711 counts to grams.

File format matches the lead's ``food_scale_calibration.json``::

    {"offset": ..., "counts_per_gram": ..., "calibration_weight_g": ...,
     "dt_gpio": 17, "sck_gpio": 27}
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional, Union


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True)
class Calibration:
    offset: float
    counts_per_gram: float
    calibration_weight_g: Optional[float] = None
    dt_gpio: Optional[int] = None
    sck_gpio: Optional[int] = None

    def __post_init__(self) -> None:
        if abs(self.counts_per_gram) < 1:
            raise CalibrationError("Invalid calibration factor (|counts_per_gram| < 1)")

    def to_grams(self, raw: float) -> float:
        return (raw - self.offset) / self.counts_per_gram

    def counts_to_grams(self, counts: float) -> float:
        """Convert a count *difference* (spread, delta) to grams, always positive scale."""
        return counts / abs(self.counts_per_gram)

    def check_pins(self, dt: int, sck: int) -> None:
        """Refuse a calibration recorded for other pins (i.e. another scale)."""
        if self.dt_gpio is not None and self.dt_gpio != dt:
            raise CalibrationError(f"Calibration is for DT GPIO {self.dt_gpio}, not {dt}")
        if self.sck_gpio is not None and self.sck_gpio != sck:
            raise CalibrationError(f"Calibration is for SCK GPIO {self.sck_gpio}, not {sck}")

    @classmethod
    def load(cls, path: Union[str, Path]) -> "Calibration":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        try:
            return cls(
                offset=float(data["offset"]),
                counts_per_gram=float(data["counts_per_gram"]),
                calibration_weight_g=_opt_float(data.get("calibration_weight_g")),
                dt_gpio=_opt_int(data.get("dt_gpio")),
                sck_gpio=_opt_int(data.get("sck_gpio")),
            )
        except KeyError as e:
            raise CalibrationError(f"Calibration file missing key: {e}") from None

    def save(self, path: Union[str, Path]) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


def _opt_float(v: object) -> Optional[float]:
    return None if v is None else float(v)  # type: ignore[arg-type]


def _opt_int(v: object) -> Optional[int]:
    return None if v is None else int(v)  # type: ignore[arg-type]
