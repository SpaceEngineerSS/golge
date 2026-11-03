"""Time-clustering veto: times when unrelated stars on one CCD show events together.

After the Skye metric of the Kepler DR25 Robovetter (Thompson et al. 2018,
ApJS 235, 38, Appendix A.3.7.4): individual events are binned in time per
group (there a skygroup; here a TESS sector, camera and CCD), the mean rate R
per bin is computed, and bins above R + N sqrt(R) are flagged, with R
re-estimated after rejecting flagged bins until it converges. Here a bin
counts distinct stars, so one star's cluster of events cannot flag a bin, and
N is calibrated on the pilot itself by shifting each star's event times at
random (``calibrate``), which keeps every star's own events and removes
coincidences between stars.

Flagged bins are bad data for every star on that sector, camera and CCD.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

GROUP = ["sector", "camera", "ccd"]


def _threshold(counts: np.ndarray, n_sigma: float, max_iter: int) -> float:
    keep = np.ones(counts.size, dtype=bool)
    threshold = float("inf")
    for _ in range(max_iter):
        rate = float(counts[keep].mean()) if keep.any() else 0.0
        new = rate + n_sigma * np.sqrt(rate)
        if new == threshold:
            break
        threshold = new
        keep = counts <= threshold
    return threshold


def flag_bins(
    events: pd.DataFrame,
    spans: Mapping[int, tuple[float, float]],
    cfg: Mapping[str, Any],
    n_sigma: float,
) -> pd.DataFrame:
    """Return every bin with its distinct-star count, threshold and flag.

    Parameters
    ----------
    events
        One row per event: ``tic_id``, ``sector``, ``camera``, ``ccd``,
        ``t0_btjd``.
    spans
        Sector (start, stop) in BTJD.
    cfg
        The ``[veto]`` table of ``configs/search.toml``.
    """
    width = float(cfg["bin_days"])
    rows: list[dict[str, Any]] = []
    for (sector, camera, ccd), group in _groups(events, GROUP):
        if sector not in spans:
            continue
        start, stop = spans[sector]
        n_bins = max(1, int(np.ceil((stop - start) / width)))
        times = group["t0_btjd"].to_numpy(dtype=float)
        index = np.clip(((times - start) // width).astype(int), 0, n_bins - 1)
        pairs = pd.DataFrame({"bin": index, "tic_id": group["tic_id"].to_numpy()})
        stars = pairs.drop_duplicates().groupby("bin").size()
        counts = np.zeros(n_bins)
        counts[stars.index.to_numpy()] = stars.to_numpy()
        threshold = _threshold(counts, n_sigma, int(cfg["max_iter"]))
        flagged = (counts > threshold) & (counts >= int(cfg["min_stars"]))
        rows.extend(
            {
                "sector": sector,
                "camera": camera,
                "ccd": ccd,
                "start_btjd": start + b * width,
                "stop_btjd": start + (b + 1) * width,
                "n_stars": int(counts[b]),
                "threshold": threshold,
                "flagged": bool(flagged[b]),
                "group_stars": int(group["tic_id"].nunique()),
            }
            for b in range(n_bins)
        )
    return pd.DataFrame(rows)


def shifted(
    events: pd.DataFrame, spans: Mapping[int, tuple[float, float]], rng: np.random.Generator
) -> pd.DataFrame:
    """Shift each star's events in each sector by one random offset, wrapping in the sector."""
    out = events.copy()
    times = out["t0_btjd"].to_numpy(dtype=float).copy()
    for (_, sector), group in _groups(out, ["tic_id", "sector"]):
        start, stop = spans.get(sector, (0.0, 0.0))
        length = stop - start
        if length <= 0:
            continue
        rows = out.index.get_indexer(group.index)
        offset = rng.uniform(0.0, length)
        times[rows] = start + (times[rows] - start + offset) % length
    out["t0_btjd"] = times
    return out


def _groups(frame: pd.DataFrame, keys: list[str]) -> list[tuple[tuple[int, ...], pd.DataFrame]]:
    """Return (integer key tuple, rows) for each group of ``frame`` by ``keys``."""
    return [
        (tuple(int(v) for v in np.atleast_1d(np.asarray(key))), group)
        for key, group in frame.groupby(keys)
    ]


def calibrate(
    events: pd.DataFrame,
    spans: Mapping[int, tuple[float, float]],
    cfg: Mapping[str, Any],
    seed: int,
) -> tuple[float, pd.DataFrame]:
    """Return the smallest N whose null false-flag fraction is within the target.

    The null shifts every star's events at random (``shifted``) ``n_trials``
    times; the false-flag fraction is the mean fraction of bins flagged.
    """
    rng = np.random.default_rng(seed)
    trials = [shifted(events, spans, rng) for _ in range(int(cfg["n_trials"]))]
    rows = []
    for n_sigma in cfg["n_sigma_grid"]:
        fractions = [
            float(flag_bins(t, spans, cfg, float(n_sigma))["flagged"].mean()) for t in trials
        ]
        observed = flag_bins(events, spans, cfg, float(n_sigma))
        rows.append(
            {
                "n_sigma": float(n_sigma),
                "null_flagged_fraction": float(np.mean(fractions)),
                "null_flagged_fraction_p95": float(np.quantile(fractions, 0.95)),
                "observed_flagged_fraction": float(observed["flagged"].mean()),
            }
        )
    table = pd.DataFrame(rows)
    target = float(cfg["max_null_flagged_fraction"])
    passing = table[table["null_flagged_fraction"] <= target]
    chosen = float(passing["n_sigma"].min()) if not passing.empty else float("nan")
    return chosen, table


def intervals_for(
    veto: pd.DataFrame, placements: Sequence[Sequence[int]]
) -> dict[int, list[tuple[float, float]]]:
    """Return the flagged intervals per sector for a star's (sector, camera, ccd) list."""
    if veto.empty:
        return {}
    flagged = veto[veto["flagged"]]
    out: dict[int, list[tuple[float, float]]] = {}
    for sector, camera, ccd in placements:
        hit = flagged[
            (flagged["sector"] == sector) & (flagged["camera"] == camera) & (flagged["ccd"] == ccd)
        ]
        if not hit.empty:
            out[int(sector)] = [
                (float(a), float(b))
                for a, b in zip(hit["start_btjd"], hit["stop_btjd"], strict=True)
            ]
    return out
