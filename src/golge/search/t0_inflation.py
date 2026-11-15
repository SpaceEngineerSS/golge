"""Empirical inflation of the masked-pass mid-time uncertainty (operator decision, 2026-11-15).

The P3.0d calibration found t0_err underestimated in long-duration bins. The
factor per (product, cadence, duration) bin makes the timing_z = 3 pruning
window reach 99.73 % coverage on labelled-synthetic injections
(``configs/search.toml [t0_calibration] inflation``,
``scripts/p3_t0_inflation.py``). It is applied wherever t0_err is used (TCE
rows and alias pruning), never to the measurement, so the calibration's own
refit check still compares like with like.
"""

import bisect
from collections.abc import Mapping, Sequence
from typing import Any

HOURS_PER_DAY = 24.0


def _duration_bin(duration_hours: float, edges: Sequence[float]) -> str:
    """Return the label of the duration bin, clipping to the first and last bins."""
    index = bisect.bisect_right(list(edges), duration_hours) - 1
    index = min(max(index, 0), len(edges) - 2)
    return f"{edges[index]:g}-{edges[index + 1]:g} h"


def factor(cfg: Mapping[str, Any], product: str, cadence_s: float, duration_days: float) -> float:
    """Return the inflation factor of an event (1 for an uncalibrated product).

    The cadence takes the nearest calibrated cadence of the same product and
    duration bin; ``cfg`` is ``[t0_calibration]``.
    """
    label = _duration_bin(
        duration_days * HOURS_PER_DAY, [float(e) for e in cfg["duration_bins_hours"]]
    )
    rows = [
        r
        for r in cfg.get("inflation", [])
        if str(r["product"]) == product and str(r["duration_bin"]) == label
    ]
    if not rows:
        return 1.0
    nearest = min(rows, key=lambda r: abs(float(r["cadence_s"]) - cadence_s))
    return max(1.0, float(nearest["factor"]))
