"""Background-coincidence flag for vetting: TCE events that overlap a background excursion.

ADR 0004 found that the QLP null events of TIC 31604227 Sector 93 followed
scattered-light ramps of the per-cadence background. The background-ramp mask
was not adopted (no candidate k met the pre-registered rule), so such events
still reach the TCE table. This flag marks them for vetting and removes
nothing: the search, its statistics and its thresholds do not see it.

An event overlaps an excursion when any cadence within its duration (centred
on its mid-time) lies in a background excursion
(``golge.detrend.masks.background_excursions``, with ``configs/search.toml
[background_flag]``).
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from golge.detrend.masks import background_excursions, quality_mask
from golge.search.stitch import StarLightCurve


def excursion_cadences(
    lc: StarLightCurve, masks_cfg: Mapping[str, Any], flag_cfg: Mapping[str, Any]
) -> np.ndarray | None:
    """Return the cadences in a background excursion, or None without any background.

    The segment statistics use the cadences with no bad quality bit, as the
    ADR 0004 background rule did.
    """
    if lc.background is None or not np.isfinite(lc.background).any():
        return None
    usable = ~quality_mask(lc, masks_cfg)
    margin_days = float(flag_cfg["margin_hours"]) / 24.0
    return background_excursions(lc, usable, float(flag_cfg["k"]), margin_days)


def event_windows(row: Mapping[str, Any], span: tuple[float, float]) -> list[tuple[float, float]]:
    """Return the (mid-time, duration) of every event of a TCE row.

    Single: its event. Duo: both events. Periodic: every epoch from ``t0`` by
    the period that falls within ``span`` (the light curve's first and last
    times).
    """
    duration = float(row["duration_days"])
    t0 = float(row["t0_btjd"])
    kind = str(row["kind"])
    if kind == "duo":
        return [(t0, duration), (float(row["t0_2_btjd"]), duration)]
    if kind == "periodic":
        period = float(row["period_days"])
        first = int(np.ceil((span[0] - t0) / period))
        last = int(np.floor((span[1] - t0) / period))
        return [(t0 + n * period, duration) for n in range(first, last + 1)]
    return [(t0, duration)]


def flag_rows(
    rows: Sequence[dict[str, Any]], lc: StarLightCurve, excursion: np.ndarray | None
) -> list[dict[str, Any]]:
    """Return the TCE rows with ``background_flag`` and ``background_events`` set.

    ``background_events`` counts the events with an excursion cadence within
    their duration; ``background_flag`` is whether there is any. Both are None
    when the light curve has no background column (nothing to check).
    """
    out = []
    span = (float(np.min(lc.time)), float(np.max(lc.time))) if lc.time.size else (0.0, 0.0)
    times = lc.time[excursion] if excursion is not None else np.array([])
    times = np.sort(times)
    for row in rows:
        if excursion is None:
            out.append({**row, "background_flag": None, "background_events": None})
            continue
        hits = 0
        for mid, duration in event_windows(row, span):
            lo = np.searchsorted(times, mid - duration / 2, side="left")
            hi = np.searchsorted(times, mid + duration / 2, side="right")
            hits += int(hi > lo)
        out.append({**row, "background_flag": hits > 0, "background_events": hits})
    return out
