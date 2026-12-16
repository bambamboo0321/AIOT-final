"""Outlier filtering for raw HX711 counts.

Same rule as the lead's snapshot scripts: centre = median, drop values farther
than ``max(min_threshold, mad_k * MAD)`` from it. Rejected values are returned,
not discarded, so experiments can keep a record of them.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Sequence, Tuple

# Defaults copied from the reference scripts; not calibrated for hardware B.
DEFAULT_MIN_THRESHOLD_COUNTS = 250.0
DEFAULT_MAD_K = 8.0


@dataclass(frozen=True)
class FilteredSample:
    value: float  # mean of accepted counts
    accepted: Tuple[int, ...]
    rejected: Tuple[int, ...]
    center: float
    mad: float
    threshold: float


def robust_mean(
    values: Sequence[int],
    min_threshold: float = DEFAULT_MIN_THRESHOLD_COUNTS,
    mad_k: float = DEFAULT_MAD_K,
) -> FilteredSample:
    if not values:
        raise ValueError("robust_mean needs at least one value")
    center = statistics.median(values)
    mad = statistics.median(abs(v - center) for v in values)
    threshold = max(min_threshold, mad_k * mad)
    accepted = tuple(v for v in values if abs(v - center) <= threshold)
    rejected = tuple(v for v in values if abs(v - center) > threshold)
    return FilteredSample(
        value=statistics.mean(accepted),
        accepted=accepted,
        rejected=rejected,
        center=center,
        mad=mad,
        threshold=threshold,
    )
