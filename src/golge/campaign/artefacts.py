"""Report-level measures of what surrounds a promoted event (configs/exploratory.toml [triage]).

Columns of the triage report only: the search does not see them, no cadence
and no TCE is removed and no search threshold changes. Written after the
readings of campaigns 4 to 6 (2026-12-11), whose survivors were of three
kinds the first rules did not catch: a background excursion at the event, a
moving object beside it, and events of sectors searched without a
cotrending basis.

- ``background_excursion``: how far the product's own background departs,
  inside the event, from a line through the background on both sides, in
  units of the scatter about that line. Works for an event of two cadences,
  where a correlation coefficient has nothing to work with.
- ``flux_shape``: the flux just after (and just before) the event against a
  line through the flux further out: a sustained overshoot after the dip,
  and the largest single brightening beside it.
- ``orbit_position``: where the event lies in its stretch of unbroken data
  (the spacecraft orbit, between gaps).

Every window is measured from the event's edges, in durations with a floor
in cadences or days, so that a one-hour event at a 30-minute cadence still
has cadences to compare with.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

MAD_TO_SIGMA = 1.4826
MEDIAN_ERROR_FACTOR = 1.2533  # standard error of a median over that of a mean (normal noise)
NOT_MEASURED = "not measured"
MEASURED = "measured"


def _cadence(offset: np.ndarray, reach: float) -> float:
    """Return the median step of the cadences within ``reach`` of the event (NaN under two)."""
    near = np.sort(offset[np.abs(offset) <= reach])
    return float(np.median(np.diff(near))) if near.size > 1 else float("nan")


def _line(offset: np.ndarray, values: np.ndarray, far: np.ndarray) -> tuple[np.ndarray, float]:
    """Return the residuals about a line through the far cadences and their robust scatter.

    A line needs far cadences on both sides of the event; with one side only
    (an event next to a gap) the level is their median.
    """
    both = bool((offset[far] < 0).any() and (offset[far] > 0).any())
    if both:
        slope, level = np.polyfit(offset[far], values[far], 1)
        residual = values - (level + slope * offset)
    else:
        residual = values - float(np.median(values[far]))
    centre = float(np.median(residual[far]))
    return residual, MAD_TO_SIGMA * float(np.median(np.abs(residual[far] - centre)))


def background_excursion(
    time: np.ndarray,
    background: np.ndarray,
    t0: float,
    duration_days: float,
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the size of the background's excursion inside an event against its local scatter.

    ``time`` and ``background`` are the unflagged cadences of the event's own
    product. Inside: the cadences within half a duration of the event plus
    half a cadence. Beside: from one cadence beyond that out to
    ``side_durations`` durations, at least ``side_min_days``, on both sides.
    A line through the cadences beside is taken off; ``sigma`` is the
    residual inside of the largest absolute value over the robust scatter of
    the residuals beside (signed: positive for a rise of the background), and
    ``fraction`` the same residual over the line's value at the event.

    ``state`` is "not measured" with fewer than ``min_side_points`` cadences
    beside, none inside, or a background without scatter; ``flag`` is set
    when measured and the absolute ``sigma`` is at least ``min_sigma``.
    """
    missing = {
        "state": NOT_MEASURED,
        "sigma": float("nan"),
        "fraction": float("nan"),
        "flag": False,
    }
    level = np.asarray(background, dtype=float)
    offset = np.asarray(time, dtype=float) - float(t0)
    finite = np.isfinite(level) & np.isfinite(offset)
    level, offset = level[finite], offset[finite]
    reach = max(float(cfg["side_durations"]) * duration_days, float(cfg["side_min_days"]))
    half = 0.5 * duration_days
    step = _cadence(offset, half + reach)
    if not np.isfinite(step):
        return missing
    inside = np.abs(offset) <= half + 0.5 * step
    beside = (np.abs(offset) > half + 1.5 * step) & (np.abs(offset) <= half + reach)
    if not inside.any() or beside.sum() < int(cfg["min_side_points"]):
        return missing
    residual, scatter = _line(offset, level, beside)
    if not scatter > 0:
        return missing
    worst = residual[inside][int(np.argmax(np.abs(residual[inside])))]
    base = float(np.median(level[beside]))
    sigma = float(worst / scatter)
    return {
        "state": MEASURED,
        "sigma": sigma,
        "fraction": float(worst / abs(base)) if base != 0 else float("nan"),
        "flag": bool(abs(sigma) >= float(cfg["min_sigma"])),
    }


def flux_shape(
    time: np.ndarray,
    flux: np.ndarray,
    event: tuple[float, float, float],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the overshoot after an event and the largest brightening beside it, for one product.

    ``time`` and ``flux`` are the unflagged cadences of one product in the
    event's sector, ``event`` the event's time, duration and depth (the
    TCE's). Inside: within half a duration of the event. Adjacent: from
    there out to ``adjacent_durations`` durations, at least
    ``adjacent_min_cadences`` cadences, before and after. Far: beyond that,
    out to ``far_durations`` durations, at least ``far_min_days``. A line
    through the far cadences is taken off and their robust scatter is the
    unit.

    - ``dip``: minus the median residual inside (positive for a dimming).
    - ``overshoot_sigma``: the median residual of the adjacent cadences after
      the event over its error; ``overshoot_ratio``: that median over
      ``dip`` (NaN without a dimming). ``before_sigma`` and ``before_ratio``:
      the same before the event.
    - ``spike_sigma``: the largest single adjacent residual, before or
      after, over the scatter; ``spike_ratio``: the same over the TCE's depth.

    ``state`` is "not measured" with fewer than ``min_far_points`` far
    cadences, no adjacent cadence after the event, none inside, or a flux
    without scatter.
    """
    names = (
        "dip",
        "overshoot_sigma",
        "overshoot_ratio",
        "before_sigma",
        "before_ratio",
        "spike_sigma",
        "spike_ratio",
    )
    missing: dict[str, Any] = {"state": NOT_MEASURED, **dict.fromkeys(names, float("nan"))}
    t0, duration_days, depth = event
    values = np.asarray(flux, dtype=float)
    offset = np.asarray(time, dtype=float) - float(t0)
    finite = np.isfinite(values) & np.isfinite(offset)
    values, offset = values[finite], offset[finite]
    half = 0.5 * duration_days
    reach = max(float(cfg["far_durations"]) * duration_days, float(cfg["far_min_days"]))
    step = _cadence(offset, half + reach)
    if not np.isfinite(step):
        return missing
    width = max(
        float(cfg["adjacent_durations"]) * duration_days,
        float(cfg["adjacent_min_cadences"]) * step,
    )
    inside = np.abs(offset) <= half
    after = (offset > half) & (offset <= half + width)
    before = (offset < -half) & (offset >= -half - width)
    far = (np.abs(offset) > half + width) & (np.abs(offset) <= half + width + reach)
    if not inside.any() or not after.any() or far.sum() < int(cfg["min_far_points"]):
        return missing
    residual, scatter = _line(offset, values, far)
    if not scatter > 0:
        return missing
    dip = -float(np.median(residual[inside]))

    def side(mask: np.ndarray) -> tuple[float, float]:
        if not mask.any():
            return float("nan"), float("nan")
        level = float(np.median(residual[mask]))
        error = MEDIAN_ERROR_FACTOR * scatter / np.sqrt(mask.sum())
        return level / error, (level / dip if dip > 0 else float("nan"))

    over = side(after)
    pre = side(before)
    spike = float(np.max(residual[after | before]))
    return {
        "state": MEASURED,
        "dip": dip,
        "overshoot_sigma": float(over[0]),
        "overshoot_ratio": float(over[1]),
        "before_sigma": float(pre[0]),
        "before_ratio": float(pre[1]),
        "spike_sigma": spike / scatter,
        "spike_ratio": spike / depth if depth > 0 else float("nan"),
    }


def orbit_position(time: np.ndarray, t0: float, gap_days: float) -> dict[str, float]:
    """Return where an event lies in its stretch of unbroken data.

    ``time`` holds the unflagged cadences of the searched product in the
    event's sector; a stretch ends at a gap longer than ``gap_days`` (the
    spacecraft's orbits are separated by such gaps). ``from_start`` and
    ``to_end`` are the days from the stretch's first cadence and to its
    last, ``phase`` the first over their sum. NaN for an event outside the
    data or in a gap.
    """
    nothing = {"from_start": float("nan"), "to_end": float("nan"), "phase": float("nan")}
    ordered = np.sort(np.asarray(time, dtype=float))
    ordered = ordered[np.isfinite(ordered)]
    if ordered.size == 0:
        return nothing
    jumps = np.flatnonzero(np.diff(ordered) > gap_days)
    starts = np.concatenate([ordered[:1], ordered[jumps + 1]])
    ends = np.concatenate([ordered[jumps], ordered[-1:]])
    inside = (starts <= t0) & (t0 <= ends)
    if not inside.any():
        return nothing
    start, end = float(starts[inside][0]), float(ends[inside][0])
    length = end - start
    return {
        "from_start": float(t0 - start),
        "to_end": float(end - t0),
        "phase": float((t0 - start) / length) if length > 0 else float("nan"),
    }


def basis_state(sector: int, product: str, summary: Mapping[str, Any] | None) -> str:
    """Return the cotrending state of an event's sector as the star was searched.

    From the star's search summary: "basis" (the sector is among its
    ``cotrended_sectors``), "no basis" (among its ``uncotrended_sectors``:
    searched as it was, at the uncotrended threshold), "not cotrended
    product" (neither: a product that is never cotrended), or "unknown"
    without a summary.
    """
    if summary is None:
        return "unknown"
    if int(sector) in {int(s) for s in summary.get("cotrended_sectors", [])}:
        return "basis"
    if int(sector) in {int(s) for s in summary.get("uncotrended_sectors", [])}:
        return "no basis"
    return f"not cotrended product ({product})"


def event_artefacts(  # noqa: C901, PLR0915 - one pass over a TCE's events and their products
    points: pd.DataFrame,
    chosen: Mapping[int, str],
    tce: tuple[Sequence[float], float, float],
    cfg: Mapping[str, Mapping[str, Any]],
    summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the artefact columns of a TCE from its star's fetched points ([triage]; report only).

    ``points`` is the star's points table (every product), ``chosen`` the
    product searched in each sector, ``tce`` the TCE's event times (one for
    a single event, two for a duo, the first for a periodic TCE), duration
    and depth, ``cfg`` the ``[triage]`` table and ``summary`` the star's
    search summary. Each event is looked up in the sector whose searched
    product has a cadence within a duration of it.

    Over the events: the background excursion of the largest absolute sigma
    (``background_excursion_*``); the largest overshoot after an event in
    the searched product (``overshoot_*``; the rule needs both its levels at
    one event); the largest adjacent brightening in any product
    (``adjacent_spike_*``, with the product; the rule needs both its levels
    in one product at one event); the orbit position of the first and the
    second event; and the cotrending state of each event's sector
    (``event_basis_state``; ``event_no_basis`` when any event lies in a
    sector searched without a basis).
    """
    epochs, duration_days, depth = tce
    unflagged = points[points["quality"] == 0]
    clean = unflagged[np.isfinite(unflagged["flux_norm"])]
    excursions: list[dict[str, Any]] = []
    shapes: list[dict[str, Any]] = []
    spikes: list[tuple[str, dict[str, Any]]] = []
    orbits: list[dict[str, float]] = []
    states: list[str] = []
    gap = float(cfg["edge"]["gap_days"])
    for t0 in epochs:
        near = clean[np.abs(clean["time_btjd"] - float(t0)) <= duration_days]
        sectors = [
            int(s)
            for s in near["sector"].unique()
            if chosen.get(int(s)) is not None
            and (near.loc[near["sector"] == s, "source_product"] == chosen[int(s)]).any()
        ]
        if not sectors:
            orbits.append(orbit_position(np.empty(0), float(t0), gap))
            states.append("no data")
        for sector in sectors:
            part = clean[clean["sector"] == sector]
            own = part[part["source_product"] == chosen[sector]]
            # The background is read on every unflagged cadence of the product,
            # also where the flux is not a number.
            whole = unflagged[
                (unflagged["sector"] == sector) & (unflagged["source_product"] == chosen[sector])
            ]
            excursions.append(
                background_excursion(
                    whole["time_btjd"].to_numpy(),
                    whole["background"].to_numpy(),
                    float(t0),
                    duration_days,
                    cfg["background_excursion"],
                )
            )
            event = (float(t0), duration_days, depth)
            for product, rows in part.groupby("source_product"):
                shape = flux_shape(
                    rows["time_btjd"].to_numpy(),
                    rows["flux_norm"].to_numpy(),
                    event,
                    cfg["flux_shape"],
                )
                if shape["state"] != MEASURED:
                    continue
                spikes.append((str(product), shape))
                if str(product) == chosen[sector]:
                    shapes.append(shape)
            orbits.append(orbit_position(own["time_btjd"].to_numpy(), float(t0), gap))
            states.append(basis_state(sector, chosen[sector], summary))
    out: dict[str, Any] = {}
    measured = [e for e in excursions if e["state"] == MEASURED]
    worst = max(measured, key=lambda e: abs(e["sigma"]), default=None)
    out["background_excursion_state"] = MEASURED if measured else NOT_MEASURED
    out["background_excursion_sigma"] = worst["sigma"] if worst else float("nan")
    out["background_excursion_fraction"] = worst["fraction"] if worst else float("nan")
    out["triage_background_excursion"] = any(e["flag"] for e in measured)

    over_cfg = cfg["overshoot"]

    def overshoots(shape: Mapping[str, Any]) -> bool:
        return bool(
            shape["overshoot_sigma"] >= float(over_cfg["min_sigma"])
            and shape["overshoot_ratio"] >= float(over_cfg["min_ratio"])
        )

    def ratio_of(shape: Mapping[str, Any]) -> float:
        value = float(shape["overshoot_ratio"])
        return value if np.isfinite(value) else -np.inf

    top = max(shapes, key=lambda s: (overshoots(s), ratio_of(s)), default=None)
    out["flux_shape_state"] = MEASURED if shapes else NOT_MEASURED
    out["overshoot_sigma"] = top["overshoot_sigma"] if top else float("nan")
    out["overshoot_ratio"] = top["overshoot_ratio"] if top else float("nan")
    out["before_sigma"] = top["before_sigma"] if top else float("nan")
    out["before_ratio"] = top["before_ratio"] if top else float("nan")
    out["triage_overshoot"] = any(overshoots(s) for s in shapes)

    spike_cfg = cfg["adjacent_brightening"]

    def brightens(shape: Mapping[str, Any]) -> bool:
        return bool(
            shape["spike_sigma"] >= float(spike_cfg["min_sigma"])
            and shape["spike_ratio"] >= float(spike_cfg["min_ratio"])
        )

    def spike_of(item: tuple[str, Mapping[str, Any]]) -> tuple[bool, float]:
        value = float(item[1]["spike_ratio"])
        return brightens(item[1]), value if np.isfinite(value) else -np.inf

    first = max(spikes, key=spike_of, default=None)
    out["adjacent_spike_sigma"] = first[1]["spike_sigma"] if first else float("nan")
    out["adjacent_spike_ratio"] = first[1]["spike_ratio"] if first else float("nan")
    out["adjacent_spike_product"] = first[0] if first else None
    out["triage_adjacent_brightening"] = any(brightens(s) for _, s in spikes)

    for index, suffix in enumerate(("", "_2")):
        orbit = orbits[index] if index < len(orbits) and index < len(epochs) else None
        out[f"orbit_days_from_start{suffix}"] = orbit["from_start"] if orbit else float("nan")
        out[f"orbit_days_to_end{suffix}"] = orbit["to_end"] if orbit else float("nan")
        out[f"orbit_phase{suffix}"] = orbit["phase"] if orbit else float("nan")
    out["event_basis_state"] = "; ".join(dict.fromkeys(states))
    out["event_no_basis"] = any(s == "no basis" for s in states)
    return out
