"""Rules of the survey's second stage (docs/preregistration-2.md, Part A).

Pure functions for the rules of pre-registration 2, read from
``configs/exploratory.toml [prereg2.*]``. Stage 1 (campaigns 1 to 20) keeps
its own rules; nothing here changes them. Every result is labelled
exploratory, validation incomplete.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.explore import edge_distance

PASS, INCONCLUSIVE, FAIL = "PASS", "INCONCLUSIVE", "FAIL"


def edge_v2(
    time: np.ndarray,
    t0: float,
    duration_days: float,
    stage1: Mapping[str, Any],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the edge columns of one epoch in one sector under A1 and its fallback.

    ``time`` holds the unflagged cadences of the searched product in the
    sector. ``orbit_days`` is the stage-1 distance (gaps over
    ``stage1["gap_days"]``), ``short_days`` the distance with gaps over
    ``cfg["short_gap_days"]``. A1 sets the epoch when the smaller is below
    ``stage1["edge_days"]`` + half the duration; the fallback keeps the stage-1
    rule and adds a short-gap margin of ``cfg["short_gap_margin_days"]`` from
    the in-transit window.
    """
    orbit = edge_distance(time, t0, float(stage1["gap_days"]))
    short = edge_distance(time, t0, float(cfg["short_gap_days"]))
    margin = float(stage1["edge_days"]) + 0.5 * duration_days
    stage1_set = orbit < margin
    return {
        "orbit_days": orbit,
        "short_days": short,
        "edge_v2": bool(min(orbit, short) < margin),
        "edge_v2_fallback": bool(
            stage1_set or short < 0.5 * duration_days + float(cfg["short_gap_margin_days"])
        ),
        "edge_stage1": bool(stage1_set),
    }


def event_edge_v2(  # noqa: PLR0913, PLR0917 - the triage's own inputs
    points: pd.DataFrame,
    chosen: Mapping[int, str],
    epochs: Sequence[float],
    duration_days: float,
    stage1: Mapping[str, Any],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return a TCE's A1 edge columns over its epochs, as ``event_triage`` picks the sectors.

    Each epoch is read in every sector whose searched product has an
    unflagged, finite cadence within a day and a duration of it; an epoch
    with no such sector is set by every version (distance 0, as in stage 1).
    A column is set when any epoch in any sector sets it. ``edge_kind`` says
    which edge set A1: "orbit", "short gap" or "" (not set).
    """
    unflagged = points[points["quality"] == 0]
    clean = unflagged[np.isfinite(unflagged["flux_norm"])]
    reach = 1.0 + duration_days
    orbit_days, short_days = [], []
    stage1_set = v2_set = fallback_set = False
    for t0 in epochs:
        near = clean[np.abs(clean["time_btjd"] - float(t0)) <= reach]
        sectors = [
            int(s)
            for s in near["sector"].unique()
            if chosen.get(int(s)) is not None
            and (near.loc[near["sector"] == s, "source_product"] == chosen[int(s)]).any()
        ]
        if not sectors:
            orbit_days.append(0.0)
            short_days.append(0.0)
            stage1_set = v2_set = fallback_set = True
        for sector in sectors:
            own = clean[(clean["sector"] == sector) & (clean["source_product"] == chosen[sector])]
            one = edge_v2(own["time_btjd"].to_numpy(), float(t0), duration_days, stage1, cfg)
            orbit_days.append(one["orbit_days"])
            short_days.append(one["short_days"])
            stage1_set |= one["edge_stage1"]
            v2_set |= one["edge_v2"]
            fallback_set |= one["edge_v2_fallback"]
    kind = "" if not v2_set else ("orbit" if stage1_set else "short gap")
    return {
        "edge_orbit_days": min(orbit_days, default=0.0),
        "edge_short_days": min(short_days, default=0.0),
        "edge_stage1": stage1_set,
        "edge_v2": v2_set,
        "edge_v2_fallback": fallback_set,
        "edge_kind": kind,
    }


@dataclass(frozen=True, slots=True)
class Event:
    """One distinct event of a star: mid-time, its error, depth, its error, duration (days)."""

    t0: float
    t0_err: float
    depth: float
    depth_err: float
    duration: float


def _period(events: Sequence[Event], cfg: Mapping[str, Any]) -> tuple[float, float] | None:
    """Return the longest period that puts every event on an epoch, and its reference time."""
    times = np.sort(np.array([e.t0 for e in events]))
    smallest = float(np.min(np.diff(times)))
    width = float(np.median([e.duration for e in events]))
    for m in range(1, int(cfg["max_divisor"]) + 1):
        period = smallest / m
        tol = [
            max(
                float(cfg["phase_duration_fraction"]) * width,
                float(cfg["phase_t0_sigma"]) * e.t0_err if np.isfinite(e.t0_err) else 0.0,
            )
            for e in events
        ]
        # Least-squares reference: the mean residual of the events' cycle numbers.
        cycles = np.round((np.array([e.t0 for e in events]) - times[0]) / period)
        ref = float(np.mean(np.array([e.t0 for e in events]) - cycles * period))
        off = np.abs(np.array([e.t0 for e in events]) - (ref + cycles * period))
        if np.all(off <= np.array(tol)):
            return period, ref
    return None


def repeating_consistency(
    events: Sequence[Event],
    covered: Callable[[float, float], float],
    span: tuple[float, float],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return whether a star's repeats are consistent (A2) and which condition fails.

    ``covered(t, d)`` gives the share of the expected cadences of the searched
    product within ``t`` +- ``d``/2. ``span`` bounds the star's data. With
    fewer than ``min_events`` events the rule does not apply.
    """
    if len(events) < int(cfg["min_events"]):
        return {"applies": False, "consistent": False, "reason": "fewer events", "period": np.nan}
    depth = np.array([e.depth for e in events])
    err = np.array([e.depth_err for e in events])
    good = np.isfinite(err) & (err > 0)
    mean = (
        float(np.average(depth[good], weights=1 / err[good] ** 2))
        if good.any()
        else float(np.mean(depth))
    )
    sigma = float(cfg["depth_sigma"])
    if np.any(good & (np.abs(depth - mean) > sigma * np.where(good, err, np.inf))) or (
        float(np.max(depth)) > float(cfg["max_depth_ratio"]) * float(np.min(depth))
    ):
        return {"applies": True, "consistent": False, "reason": "depths", "period": np.nan}
    durations = [e.duration for e in events]
    if max(durations) > float(cfg["max_duration_ratio"]) * min(durations):
        return {"applies": True, "consistent": False, "reason": "durations", "period": np.nan}
    found = _period(events, cfg)
    if found is None:
        return {"applies": True, "consistent": False, "reason": "period", "period": np.nan}
    period, ref = found
    width = float(np.median(durations))
    first = int(np.ceil((span[0] - ref) / period))
    last = int(np.floor((span[1] - ref) / period))
    times = np.array([e.t0 for e in events])
    for n in range(first, last + 1):
        epoch = ref + n * period
        if np.min(np.abs(times - epoch)) <= width:
            continue
        if covered(epoch, width) >= float(cfg["epoch_min_coverage"]):
            return {
                "applies": True,
                "consistent": False,
                "reason": "missed epoch",
                "period": period,
            }
    return {"applies": True, "consistent": True, "reason": "", "period": period}


def coverage_share(time: np.ndarray, cadence_days: float) -> Callable[[float, float], float]:
    """Return ``covered(t, d)``: the share of expected cadences within ``t`` +- ``d``/2."""
    ordered = np.sort(np.asarray(time, dtype=float))

    def covered(t: float, d: float) -> float:
        n = np.searchsorted(ordered, t + d / 2) - np.searchsorted(ordered, t - d / 2)
        return float(min(1.0, n / max(d / cadence_days, 1.0)))

    return covered


def star_coverage(
    points: pd.DataFrame, chosen: Mapping[int, str]
) -> Callable[[float, float], float]:
    """Return ``covered(t, d)`` for a star: the share of ``t`` +- ``d``/2 filled by good cadences.

    Good cadences are the searched product's quality-0 cadences with a finite
    flux, each counted for its own sector's cadence (the median step), as
    ``golge.validation.injection.Coverage.fraction`` counts them.
    """
    good = points[(points["quality"] == 0) & np.isfinite(points["flux_norm"])]
    own = good[
        [
            chosen.get(int(s)) == p
            for s, p in zip(good["sector"], good["source_product"], strict=True)
        ]
    ]
    parts_t, parts_c = [], []
    for _, sector in own.groupby("sector"):
        t = np.sort(sector["time_btjd"].to_numpy(dtype=float))
        if t.size < 2:  # noqa: PLR2004 - a step needs two cadences
            continue
        parts_t.append(t)
        parts_c.append(np.full(t.size, float(np.median(np.diff(t)))))
    if not parts_t:
        return lambda _t, _d: 0.0
    time = np.concatenate(parts_t)
    order = np.argsort(time)
    time, step = time[order], np.concatenate(parts_c)[order]

    def covered(t: float, d: float) -> float:
        lo = int(np.searchsorted(time, t - d / 2, side="left"))
        hi = int(np.searchsorted(time, t + d / 2, side="right"))
        return float(min(1.0, np.sum(step[lo:hi]) / d)) if hi > lo else 0.0

    return covered


def star_events(tces: pd.DataFrame) -> list[Event]:
    """Return a star's distinct events from its promoted single and duo TCEs.

    Event times are grouped as ``distinct_events`` groups them (further apart
    than the longest duration of the TCEs). Each group is measured by its
    highest-SNR single TCE; a group reached only by a duo takes the duo's
    depth, duration and errors.
    """
    rows: list[tuple[float, bool, float, Event]] = []
    for _, tce in tces.iterrows():
        kind = str(tce["kind"])
        if kind not in {"single", "duo"}:
            continue
        times = [float(tce["t0_btjd"])]
        second = pd.to_numeric(pd.Series([tce.get("t0_2_btjd")]), errors="coerce").iloc[0]
        if kind == "duo" and np.isfinite(second):
            times.append(float(second))
        snr = float(tce.get("snr", np.nan))
        rows.extend(
            (
                t,
                kind == "single",
                snr if np.isfinite(snr) else -np.inf,
                Event(
                    t,
                    float(tce.get("t0_err_days", np.nan)),
                    float(tce["depth"]),
                    float(tce.get("depth_err", np.nan)),
                    float(tce["duration_days"]),
                ),
            )
            for t in times
        )
    if not rows:
        return []
    separation = float(tces["duration_days"].max())
    rows.sort(key=lambda r: r[0])
    groups: list[list[tuple[float, bool, float, Event]]] = []
    last = -np.inf
    for row in rows:
        if row[0] - last > separation:
            groups.append([])
        groups[-1].append(row)
        last = row[0]
    return [max(g, key=lambda r: (r[1], r[2]))[3] for g in groups]


def t3_side_coverage(  # noqa: PLR0913, PLR0917 - the event and its window
    time: np.ndarray,
    t0: float,
    duration: float,
    cadence_days: float,
    cfg: Mapping[str, Any],
    window_t14: float,
) -> dict[str, Any]:
    """Return A4's coverage condition: cadences before ingress and after egress in the window.

    Each side is [t0 - window x d, t0 - d] and [t0 + d, t0 + window x d]; it
    needs ``side_min_cadences`` cadences and ``side_min_fraction`` of the
    expected ones.
    """
    t = np.asarray(time, dtype=float)
    expected = (window_t14 - 1.0) * duration / cadence_days
    out: dict[str, Any] = {}
    for name, lo, hi in (
        ("before", t0 - window_t14 * duration, t0 - duration),
        ("after", t0 + duration, t0 + window_t14 * duration),
    ):
        n = int(np.sum((t >= lo) & (t <= hi)))
        out[f"{name}_cadences"] = n
        out[f"{name}_ok"] = bool(
            n >= int(cfg["side_min_cadences"]) and n >= float(cfg["side_min_fraction"]) * expected
        )
    out["coverage_ok"] = bool(out["before_ok"] and out["after_ok"])
    return out


def t3_v2(
    stage1_verdict: str, radius_rjup: Sequence[float], *, coverage_ok: bool, factor: float
) -> tuple[str, str]:
    """Return T3 under A4 from the stage-1 verdict, radius percentiles (2.5, 50, 97.5), coverage."""
    if not coverage_ok:
        return INCONCLUSIVE, "no flux on both sides of the event"
    if stage1_verdict != PASS:
        return stage1_verdict, "as stage 1"
    low, high = float(radius_rjup[0]), float(radius_rjup[-1])
    if not (low > 0 and high / low <= factor):
        return INCONCLUSIVE, f"radius 95 % interval wider than a factor {factor:g}"
    return PASS, ""


@dataclass(frozen=True, slots=True)
class Orbit:
    """A Gaia two-body orbit as T7 reads it (days; omega in degrees, the primary's)."""

    solution_type: str
    period: float
    period_error: float
    t_periastron_btjd: float
    t_periastron_error: float
    eccentricity: float
    eccentricity_error: float
    omega_deg: float
    omega_error_deg: float
    min_companion_msun: float


def conjunction_offsets(orbit: Orbit, event_btjd: float, draws: int, seed: int) -> dict[str, float]:
    """Return the event minus the nearest primary and secondary conjunction, and their spread.

    The elements are drawn from their published errors (Gaussian,
    independent); the conjunctions are at true anomaly 90 deg - omega
    (primary) and 270 deg - omega (secondary).
    """
    rng = np.random.default_rng(seed)

    def draw(value: float, error: float) -> np.ndarray:
        return rng.normal(value, error if np.isfinite(error) and error > 0 else 0.0, draws)

    period = np.clip(draw(orbit.period, orbit.period_error), 1e-3, None)
    tp = draw(orbit.t_periastron_btjd, orbit.t_periastron_error)
    e = np.clip(draw(orbit.eccentricity, orbit.eccentricity_error), 0.0, 0.97)
    omega = np.radians(draw(orbit.omega_deg, orbit.omega_error_deg))

    def conjunction(tp: np.ndarray, period: np.ndarray, e: np.ndarray, f: np.ndarray) -> np.ndarray:
        ecc_anom = 2 * np.arctan(np.sqrt((1 - e) / (1 + e)) * np.tan(f / 2))
        return np.asarray(tp + (ecc_anom - e * np.sin(ecc_anom)) / (2 * np.pi) * period)

    out: dict[str, float] = {}
    omega0 = np.radians(orbit.omega_deg)
    e0 = min(max(orbit.eccentricity, 0.0), 0.97)
    for name, shift in (("primary", np.pi / 2), ("secondary", 3 * np.pi / 2)):
        # The cycle count comes from the published elements, so the spread
        # is the timing error carried to the event, not a wrap of the phase.
        nominal = conjunction(
            *(np.array([v]) for v in (orbit.t_periastron_btjd, orbit.period, e0, shift - omega0))
        )
        cycles = float(np.round((event_btjd - nominal[0]) / orbit.period))
        when = conjunction(tp, period, e, shift - omega)
        offset = event_btjd - (when + cycles * period)
        out[f"{name}_median"] = float(np.median(offset))
        out[f"{name}_sigma"] = float(0.5 * (np.percentile(offset, 84) - np.percentile(offset, 16)))
    return out


def binarity_verdict(  # noqa: PLR0913 - the tables T7 reads
    orbits: Sequence[Orbit],
    event_btjd: float,
    *,
    sb2_or_eb: bool,
    acceleration: bool,
    rv: Mapping[str, float] | None,
    ruwe: float,
    cfg: Mapping[str, Any],
    use_ruwe: bool = True,
) -> tuple[str, str]:
    """Return T7 (A5): FAIL, INCONCLUSIVE or PASS, with the reason."""
    if sb2_or_eb:
        return FAIL, "SB2 or eclipsing-binary entry"
    reasons = []
    for i, orbit in enumerate(orbits):
        off = conjunction_offsets(orbit, event_btjd, int(cfg["draws"]), seed=i + 1)
        timing_ok = all(
            off[f"{n}_sigma"] < float(cfg["max_sigma_period_fraction"]) * orbit.period
            for n in ("primary", "secondary")
        )
        hit = any(
            abs(off[f"{n}_median"]) <= float(cfg["conjunction_sigma"]) * off[f"{n}_sigma"]
            for n in ("primary", "secondary")
        )
        stellar = orbit.min_companion_msun > float(cfg["min_companion_msun"])
        if stellar and timing_ok and hit:
            return (
                FAIL,
                f"{orbit.solution_type} orbit of {orbit.period:.1f} d; a conjunction at the event",
            )
        reasons.append(f"{orbit.solution_type} orbit of {orbit.period:.1f} d")
    if acceleration:
        reasons.append("astrometric acceleration")
    if rv is not None and (
        rv.get("transits", 0) >= float(cfg["katz_min_transits"])
        and rv.get("pvalue", 1.0) <= float(cfg["katz_max_pvalue"])
        and rv.get("gof", 0.0) > float(cfg["katz_min_gof"])
    ):
        reasons.append("radial velocity variable (Katz et al. 2023)")
    if use_ruwe and np.isfinite(ruwe) and ruwe > float(cfg["ruwe_max"]):
        reasons.append(f"RUWE {ruwe:.2f}")
    if reasons:
        return INCONCLUSIVE, "; ".join(reasons)
    return PASS, "astrometry only" if rv is None else ""


NOT_RUN = "NOT RUN"


def catalogue_snapshot(  # noqa: PLR0913 - the queries and the retry plan
    queries: Mapping[str, Callable[[], Any]],
    *,
    attempts: int,
    pause_s: float,
    retry_after_s: float,
    sleep: Callable[[float], None],
    now: Callable[[], str],
) -> dict[str, Any]:
    """Return A6's catalogue snapshot: each query's answer, retrieval time and sha256.

    Each query gets ``attempts`` tries ``pause_s`` apart; if none answers, one
    further round after ``retry_after_s``. A catalogue that still does not
    answer is marked incomplete, and so is the snapshot (fail-closed).
    """
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415

    def round_of(query: Callable[[], Any]) -> tuple[bool, Any, str]:
        error = ""
        for attempt in range(attempts):
            try:
                return True, query(), ""
            except Exception as exc:  # noqa: BLE001 - any failure of a service is recorded
                error = f"{type(exc).__name__}: {exc}"
                if attempt < attempts - 1:
                    sleep(pause_s)
        return False, None, error

    catalogues: dict[str, Any] = {}
    for name, query in queries.items():
        ok, answer, error = round_of(query)
        if not ok:
            sleep(retry_after_s)
            ok, answer, error = round_of(query)
        entry: dict[str, Any] = {"complete": ok, "retrieved_utc": now()}
        if ok:
            text = json.dumps(answer, sort_keys=True, default=str)
            entry |= {"answer": answer, "sha256": hashlib.sha256(text.encode()).hexdigest()}
        else:
            entry["error"] = error
        catalogues[name] = entry
    return {
        "complete": all(c["complete"] for c in catalogues.values()),
        "catalogues": catalogues,
    }


def t6_withheld(snapshot: Mapping[str, Any]) -> tuple[str, str] | None:
    """Return (NOT RUN, why) when the snapshot is incomplete; None when T6 may be judged."""
    missing = [n for n, c in snapshot["catalogues"].items() if not c["complete"]]
    if missing:
        return NOT_RUN, "snapshot incomplete: " + ", ".join(missing) + "; verdict withheld"
    return None
