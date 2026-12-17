"""E1 accuracy test for the food scale: reference items, repeated trials, error metrics.

Each trial weighs the empty scale, then the item, so two errors are kept:

* ``error_g`` = (loaded - empty) - reference: the tare-style net error, which
  cancels zero drift between trials (this is how the food flow measures);
* ``abs_error_g`` = loaded - reference: the error against the calibration
  offset alone, which also includes zero drift.

Only accepted trials count towards the metrics. Redone trials stay in the raw
data with ``accepted = False``.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Sequence


@dataclass(frozen=True)
class ReferenceItem:
    name: str
    ref_g: float
    ref_source: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("item name is empty")
        if not (self.ref_g > 0) or math.isinf(self.ref_g):
            raise ValueError(f"reference weight must be > 0 g: {self.name}")


def parse_item(text: str) -> ReferenceItem:
    """Parse ``name=grams`` or ``name=grams@source`` (e.g. ``water bottle=503.2@kitchen scale``)."""
    if "=" not in text:
        raise ValueError(f"expected NAME=GRAMS[@SOURCE], got {text!r}")
    name, rest = text.split("=", 1)
    grams, _, source = rest.partition("@")
    try:
        ref = float(grams)
    except ValueError:
        raise ValueError(f"reference weight is not a number: {grams!r}") from None
    return ReferenceItem(name=name.strip(), ref_g=ref, ref_source=source.strip())


@dataclass(frozen=True)
class Trial:
    item: str
    ref_g: float
    trial: int
    attempt: int
    empty_g: float
    loaded_g: float
    accepted: bool = True

    @property
    def measured_g(self) -> float:
        return self.loaded_g - self.empty_g

    @property
    def error_g(self) -> float:
        return self.measured_g - self.ref_g

    @property
    def abs_error_g(self) -> float:
        return self.loaded_g - self.ref_g

    def to_dict(self) -> Dict[str, object]:
        d = asdict(self)
        d.update(measured_g=self.measured_g, error_g=self.error_g, abs_error_g=self.abs_error_g)
        return d


@dataclass(frozen=True)
class Metrics:
    n: int
    mae_g: Optional[float]
    rmse_g: Optional[float]
    max_abs_error_g: Optional[float]
    bias_g: Optional[float]  # mean signed error
    sd_g: Optional[float]  # sample SD of the signed error (repeatability); None if n < 2

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def metrics(errors: Iterable[float]) -> Metrics:
    e = list(errors)
    n = len(e)
    if n == 0:
        return Metrics(0, None, None, None, None, None)
    return Metrics(
        n=n,
        mae_g=sum(abs(x) for x in e) / n,
        rmse_g=math.sqrt(sum(x * x for x in e) / n),
        max_abs_error_g=max(abs(x) for x in e),
        bias_g=sum(e) / n,
        sd_g=statistics.stdev(e) if n >= 2 else None,
    )


def summarize(trials: Sequence[Trial]) -> Dict[str, object]:
    """Metrics overall and per item, over accepted trials only, in item order of first appearance."""
    ok: List[Trial] = [t for t in trials if t.accepted]
    names: List[str] = []
    for t in ok:
        if t.item not in names:
            names.append(t.item)
    by_item = {}
    for name in names:
        ts = [t for t in ok if t.item == name]
        by_item[name] = {
            "ref_g": ts[0].ref_g,
            "net": metrics(t.error_g for t in ts).to_dict(),
            "abs": metrics(t.abs_error_g for t in ts).to_dict(),
            "mean_measured_g": sum(t.measured_g for t in ts) / len(ts),
        }
    return {
        "accepted_trials": len(ok),
        "redone_trials": len(trials) - len(ok),
        "overall": {
            "net": metrics(t.error_g for t in ok).to_dict(),
            "abs": metrics(t.abs_error_g for t in ok).to_dict(),
        },
        "by_item": by_item,
    }
