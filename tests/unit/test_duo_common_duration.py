"""The duo depth test at a common trial duration (design correction of 2026-12-01).

Light curves and events are synthetic, made up here: two transits of one
planet (10,000 ppm, 0.30 d with slow ingress and egress) in two seasons,
whose masked-pass boxes were chosen at different trial durations.
"""

from dataclasses import replace

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.search import single
from golge.search.duo import common_duration_depths, pair_events
from golge.search.far import duo_pairs
from golge.search.pipeline import trials_json
from golge.search.single import SingleEvent

SEARCH = load_config("search")
MASKED = load_config("detrend")["masked"]
SEASONS = {13: 0, 40: 1}
CADENCE = 600 / 86400
# The rule as it was, and the corrected rule with a small same-product term.
OLD = {
    k: v
    for k, v in SEARCH["duo"].items()
    if k not in ("depth_at_common_duration", "same_product_depth_frac")
}
NEW = {**OLD, "depth_at_common_duration": True, "same_product_depth_frac": 0.03}
DURATIONS = single.duration_grid(SEARCH["single"], 1.0)


def _sector(t0: float, depth: float, seed: int) -> tuple[np.ndarray, np.ndarray, float]:
    """Return one sector's cadences and flux with a slow-edged transit at ``t0``."""
    time = np.arange(t0 - 6.0, t0 + 6.0, CADENCE)
    x = np.abs(time - t0)
    shape = np.clip((0.15 - x) / 0.09, 0.0, 1.0)  # T14 0.30 d, ingress 0.09 d
    noise = np.random.default_rng(seed).normal(0.0, 1e-4, time.size)
    return time, 1.0 - depth * shape + noise, CADENCE


def _detection(
    t0: float, sector: int, depth: float, own: float, seed: int
) -> tuple[SingleEvent, tuple[tuple[float, float, float, float], ...]]:
    """Return an event measured at the trial duration nearest ``own``, and its trials."""
    duration = min(DURATIONS, key=lambda d: abs(d - own))
    search = SingleEvent(
        t0_btjd=t0,
        duration_days=duration,
        depth=depth,
        depth_err=1e-4,
        snr=50.0,
        coverage=1.0,
        n_points=40,
        sector=sector,
        product="TESS-SPOC",
        sigma_w=1e-4,
        sigma_r=0.0,
        window_days=2.0,
    )
    trials = single.duration_trials(
        _sector(t0, depth, seed), search, DURATIONS, (SEARCH["single"], MASKED)
    )
    mine = next(t for t in trials if t[0] == duration)
    return replace(search, depth=mine[1], depth_err=mine[2], snr=mine[3]), trials


def _pairs(cfg: dict[str, object], *found: tuple[SingleEvent, object]) -> int:
    events = [event for event, _ in found]
    trials = dict(found)
    return len(pair_events(events, SEASONS, SEARCH["single"], cfg, None, trials=trials))  # type: ignore[arg-type]


def test_a_box_wider_than_the_transit_measures_a_shallower_depth() -> None:
    _, trials = _detection(1680.0, 13, 0.0100, 0.25, seed=1)
    depths = {round(d, 3): depth for d, depth, _, _ in trials}
    narrow, wide = min(depths), max(depths)
    assert depths[wide] < 0.9 * depths[narrow]


def test_a_true_pair_at_different_search_durations_passes_at_the_common_duration() -> None:
    first = _detection(1680.0, 13, 0.0100, 0.20, seed=1)
    second = _detection(2400.0, 40, 0.0100, 0.31, seed=2)
    assert first[0].duration_days != second[0].duration_days
    assert abs(first[0].depth - second[0].depth) > 5 * np.hypot(
        first[0].depth_err, second[0].depth_err
    )
    assert _pairs(OLD, first, second) == 0  # as measured: the two boxes differ in depth
    assert _pairs(NEW, first, second) == 1
    pair = pair_events(
        [first[0], second[0]], SEASONS, SEARCH["single"], NEW, None, trials=dict([first, second])
    )[0]
    assert pair.depth_duration_days in {t[0] for t in first[1]} & {t[0] for t in second[1]}
    # The pair's reported values are still each event's own measurement.
    assert (pair.first.depth, pair.second.depth) == (first[0].depth, second[0].depth)


def test_a_depth_mismatched_false_pair_still_fails_at_the_common_duration() -> None:
    first = _detection(1680.0, 13, 0.0100, 0.25, seed=1)
    second = _detection(2400.0, 40, 0.0060, 0.25, seed=2)
    assert _pairs(OLD, first, second) == 0
    assert _pairs(NEW, first, second) == 0
    other = _detection(2400.0, 40, 0.0060, 0.31, seed=2)
    assert _pairs(NEW, first, other) == 0


def test_the_common_duration_has_the_largest_combined_snr() -> None:
    first = [(0.2, 0.010, 1e-4, 30.0), (0.25, 0.0098, 1e-4, 40.0), (0.31, 0.009, 1e-4, 35.0)]
    second = [(0.25, 0.0097, 1e-4, 20.0), (0.31, 0.0091, 1e-4, 45.0), (0.39, 0.008, 1e-4, 50.0)]
    shared = common_duration_depths(first, second)
    assert shared == (0.31, (0.009, 1e-4), (0.0091, 1e-4))
    assert common_duration_depths(first[:1], second[2:]) is None


def test_events_without_a_common_duration_or_trials_are_compared_as_measured() -> None:
    first = _detection(1680.0, 13, 0.0100, 0.25, seed=1)
    second = _detection(2400.0, 40, 0.0100, 0.25, seed=2)
    events = [first[0], second[0]]
    as_measured = pair_events(events, SEASONS, SEARCH["single"], NEW, None)
    assert as_measured[0].depth_duration_days is None
    disjoint = {first[0]: first[1][:1], second[0]: second[1][-1:]}
    assert (
        pair_events(events, SEASONS, SEARCH["single"], NEW, None, trials=disjoint)[
            0
        ].depth_duration_days
        is None
    )


def test_null_pairs_use_the_stored_trials() -> None:
    first = _detection(1680.0, 13, 0.0100, 0.20, seed=1)
    second = _detection(2400.0, 40, 0.0100, 0.31, seed=2)
    rows = []
    for event, trials in (first, second):
        row = {"tic_id": 1, "realization": 0, "search_snr": 50.0}
        row.update({f"masked_{k}": getattr(event, k) for k in SingleEvent.__dataclass_fields__})
        row["masked_trials"] = trials_json(trials)
        rows.append(row)
    table = pd.DataFrame(rows)
    seasons = {1: SEASONS}
    assert len(duo_pairs(table, seasons, SEARCH["single"], NEW)) == 1
    assert len(duo_pairs(table.drop(columns="masked_trials"), seasons, SEARCH["single"], NEW)) == 0
