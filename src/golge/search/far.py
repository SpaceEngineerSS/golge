"""False-alarm curves from searches of null light curves.

For each null variant (``inverted``, ``orbit_shift``) the false-alarm rate at
a threshold is the number of detections at or above it per star searched. The
adopted curve is the larger of the variants at every threshold, and the
threshold is the lowest one whose adopted rate is at or below the target.
"""

import dataclasses
import json
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from golge.search.duo import pair_events
from golge.search.single import SingleEvent


def far_curve(
    values: pd.DataFrame, value_column: str, thresholds: np.ndarray, n_stars: Mapping[str, int]
) -> pd.DataFrame:
    """Return false alarms per star against threshold, one column per variant.

    Parameters
    ----------
    values
        Detection statistics with a ``variant`` column.
    value_column
        Column holding the statistic (SNR or SDE).
    thresholds
        Thresholds to evaluate.
    n_stars
        Stars searched per variant.
    """
    out = pd.DataFrame({"threshold": thresholds})
    for variant, stars in n_stars.items():
        column = np.asarray(values.loc[values["variant"] == variant, value_column], dtype=float)
        out[variant] = [float(np.sum(column >= t)) / stars for t in thresholds]
    out["adopted"] = out[list(n_stars)].max(axis=1)
    return out


def choose_threshold(curve: pd.DataFrame, target: float) -> float:
    """Return the lowest threshold whose adopted rate is at or below the target."""
    passing = curve[curve["adopted"] <= target]
    return float(passing["threshold"].min()) if len(passing) else float("nan")


def poisson_interval(count: np.ndarray, level: float = 0.95) -> tuple[np.ndarray, np.ndarray]:
    """Return the exact (Garwood) two-sided Poisson interval for observed counts."""
    alpha = 1.0 - level
    count = np.asarray(count, dtype=float)
    lower = np.where(count > 0, stats.chi2.ppf(alpha / 2, 2 * count) / 2, 0.0)
    upper = stats.chi2.ppf(1 - alpha / 2, 2 * count + 2) / 2
    return lower, upper


def rate_curve(
    values: pd.DataFrame,
    exposure: pd.Series,
    thresholds: np.ndarray,
    n_boot: int,
    seed: int,
) -> pd.DataFrame:
    """Return false alarms per star-equivalent against threshold, with intervals.

    Parameters
    ----------
    values
        One row per null detection: ``tic_id`` and ``value`` (SNR or SDE).
    exposure
        Star-equivalents (realizations searched) per ``tic_id``.
    thresholds
        Thresholds to evaluate.
    n_boot
        Star-bootstrap resamples. Realizations of one star share its noise, so
        resampling stars gives the interval for the population of stars; the
        Poisson interval assumes independent star-equivalents.
    seed
        Bootstrap seed.
    """
    stars = exposure.index.to_numpy()
    counts = np.zeros((stars.size, thresholds.size))
    position = {int(t): i for i, t in enumerate(stars)}
    for tic, group in values.groupby("tic_id"):
        if int(str(tic)) not in position:
            continue
        v = np.sort(group["value"].to_numpy(dtype=float))
        counts[position[int(str(tic))]] = v.size - np.searchsorted(v, thresholds, side="left")
    total_exposure = float(exposure.sum())
    total = counts.sum(axis=0)
    lower, upper = poisson_interval(total)
    rng = np.random.default_rng(seed)
    weights = exposure.to_numpy(dtype=float)
    boot = np.empty((n_boot, thresholds.size))
    for b in range(n_boot):
        pick = rng.integers(0, stars.size, stars.size)
        boot[b] = counts[pick].sum(axis=0) / max(weights[pick].sum(), 1.0)
    return pd.DataFrame(
        {
            "threshold": thresholds,
            "count": total,
            "star_equivalents": total_exposure,
            "stars": stars.size,
            "rate": total / total_exposure,
            "poisson_lo": lower / total_exposure,
            "poisson_hi": upper / total_exposure,
            "boot_lo": np.quantile(boot, 0.025, axis=0),
            "boot_hi": np.quantile(boot, 0.975, axis=0),
        }
    )


def product_targets(star_products: Mapping[int, Sequence[str]], target: float) -> float:
    """Return the per-product rate target so that the rates sum to ``target`` per star.

    A star searched in several products contributes false alarms from each;
    with f_p the fraction of stars searched in product p, an equal rate r in
    every product gives sum_p f_p r false alarms per star, so r = target /
    sum_p f_p.
    """
    n = max(len(star_products), 1)
    usage = sum(len(set(p)) for p in star_products.values()) / n
    return target / usage if usage > 0 else target


def _trials(
    events: Sequence[SingleEvent], group: pd.DataFrame
) -> dict[SingleEvent, list[tuple[float, float, float, float]]]:
    """Return each event's per-duration boxes from the detections' ``masked_trials`` text."""
    out = {}
    for event, text in zip(events, group["masked_trials"], strict=True):
        if not isinstance(text, str):
            continue
        boxes = [(float(t[0]), float(t[1]), float(t[2]), float(t[3])) for t in json.loads(text)]
        if boxes:
            out[event] = boxes
    return out


def duo_pairs(
    detections: pd.DataFrame,
    season_of: Mapping[int, Mapping[int, int]],
    single_cfg: Mapping[str, Any],
    duo_cfg: Mapping[str, Any],
    from_sector: int | None = None,
) -> pd.DataFrame:
    """Return every null duo that passes pairing and the consistency tests.

    Pairs are formed per star and realization from masked-pass values, exactly
    as in the search. A pair exists at a single-event threshold t when both
    events have search-pass SNR >= t, so its ``value`` is the smaller SNR.
    Alias pruning is not applied here. ``from_sector``: the sector from which
    QLP has its own depth scale (``golge.search.duo.pair_events``); the
    search passes ``configs/products.toml [qlp] tglc_photometry_from_sector``.
    """
    fields = [f.name for f in dataclasses.fields(SingleEvent)]
    usable = detections.dropna(subset=["masked_snr"])
    rows = []
    for (tic, realization), group in usable.groupby(["tic_id", "realization"]):
        tic_id = int(float(str(tic)))
        events = [
            SingleEvent(**{f: row[f"masked_{f}"] for f in fields if f"masked_{f}" in row})
            for _, row in group.iterrows()
        ]
        search_snr = {
            (float(row["masked_t0_btjd"]), int(row["masked_sector"])): float(row["search_snr"])
            for _, row in group.iterrows()
        }
        # The per-duration boxes, where the detections carry them (the duo
        # depth test at a common duration).
        trials = _trials(events, group) if "masked_trials" in group else None
        for pair in pair_events(
            events, season_of[tic_id], single_cfg, duo_cfg, from_sector, trials=trials
        ):
            value = min(
                search_snr[(pair.first.t0_btjd, pair.first.sector)],
                search_snr[(pair.second.t0_btjd, pair.second.sector)],
            )
            rows.append(
                {
                    "tic_id": tic_id,
                    "realization": int(float(str(realization))),
                    "value": value,
                    "cross_product": pair.cross_product,
                    "snr_1": search_snr[(pair.first.t0_btjd, pair.first.sector)],
                    "snr_2": search_snr[(pair.second.t0_btjd, pair.second.sector)],
                    "product_1": pair.first.product,
                    "product_2": pair.second.product,
                }
            )
    columns = ["tic_id", "realization", "value", "cross_product"]
    columns += ["snr_1", "snr_2", "product_1", "product_2"]
    return pd.DataFrame(rows, columns=columns)
