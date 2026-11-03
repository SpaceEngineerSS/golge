"""Benchmark scoring of the search on published long-period signals (not the P3 gate).

Targets are the Hawthorn et al. (2024) duotransit candidates and long-period
TOIs from FFIs. A published transit is recovered when a single event, or an
event of a duo TCE, lies within ``tc_tolerance_days`` of it.

For Hawthorn duos, ``n_alias`` in their table is the number of allowed period
aliases, and ``period_marg_days`` (P_marg) the marginalised period. The alias
closest to P_marg is n = round((Tc2 - Tc1) / P_marg); the score records
whether that alias survives our pruning, and our surviving alias count next to
theirs. (Before 2026-11-03 the score compared their alias count with our alias
index, which was wrong.)
"""

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd


def hawthorn_targets(hawthorn: pd.DataFrame) -> pd.DataFrame:
    """Return the Hawthorn candidates as benchmark targets."""
    out = hawthorn[
        ["tic_id", "tc1_btjd", "tc2_btjd", "sector1", "sector2", "n_alias", "period_marg_days"]
    ].copy()
    out["source"] = "hawthorn2024"
    out["label"] = "Hawthorn " + hawthorn["hawthorn_id"].astype(str)
    return out


def toi_query_text(cfg: Mapping[str, Any]) -> str:
    """Return the selection rule for benchmark TOIs, as recorded with the results."""
    return (
        f"exofop_toi: 'Period (days)' > {cfg['toi_min_period_days']}, "
        f"{cfg['toi_tmag_min']} <= 'TESS Mag' <= {cfg['toi_tmag_max']}, "
        f"'TFOPWG Disposition' in {list(cfg['toi_dispositions'])}, ordered by TOI; "
        f"first {cfg['n_tois']} with no 2-min or 20-s data"
    )


def toi_candidates(tois: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return TOIs matching the benchmark rule, before the FFI-only test, ordered by TOI."""
    keep = (
        (tois["Period (days)"] > float(cfg["toi_min_period_days"]))
        & tois["TESS Mag"].between(float(cfg["toi_tmag_min"]), float(cfg["toi_tmag_max"]))
        & tois["TFOPWG Disposition"].isin(list(cfg["toi_dispositions"]))
    )
    picked = tois[keep].sort_values("TOI")
    return pd.DataFrame(
        {
            "tic_id": picked["TIC ID"].astype(int),
            "toi": picked["TOI"].astype(float),
            "period_days": picked["Period (days)"].astype(float),
            "epoch_btjd": picked["Epoch (BJD)"].astype(float) - 2457000.0,
            "duration_hours": picked["Duration (hours)"].astype(float),
        }
    )


def _events(tces: pd.DataFrame) -> np.ndarray:
    singles = tces.loc[tces["kind"] == "single", "t0_btjd"].to_numpy(dtype=float)
    duos = tces.loc[tces["kind"] == "duo", ["t0_btjd", "t0_2_btjd"]].to_numpy(dtype=float).ravel()
    return np.concatenate([singles, duos])


def score_hawthorn(
    target: Mapping[str, Any], tces: pd.DataFrame, cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Score one Hawthorn candidate against our TCEs."""
    tol = float(cfg["tc_tolerance_days"])
    events = _events(tces)
    found1 = bool(np.any(np.abs(events - target["tc1_btjd"]) <= tol))
    found2 = bool(np.any(np.abs(events - target["tc2_btjd"]) <= tol))
    duo_match = None
    alias_contains = None
    survivors = None
    for row in tces[tces["kind"] == "duo"].to_dict("records"):
        if (
            abs(row["t0_btjd"] - target["tc1_btjd"]) <= tol
            and abs(row["t0_2_btjd"] - target["tc2_btjd"]) <= tol
        ):
            duo_match = row
            break
    gap = float(target["tc2_btjd"]) - float(target["tc1_btjd"])
    n_marg = round(gap / float(target["period_marg_days"]))
    if duo_match is not None:
        alive = [a for a in duo_match["aliases"] if not a["pruned"]]
        survivors = len(alive)
        alias_contains = any(int(a["n"]) == n_marg for a in alive)
    return {
        "event1_recovered": found1,
        "event2_recovered": found2,
        "duo_recovered": duo_match is not None,
        "n_aliases_surviving": survivors,
        "n_aliases_published": int(target["n_alias"]),
        "published_alias_n": n_marg,
        "published_alias_in_set": alias_contains,
    }


def score_toi(
    target: Mapping[str, Any], tces: pd.DataFrame, data_time: np.ndarray, cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Score one TOI: transits recovered among those in our data, and a period or alias match."""
    tol = float(cfg["tc_tolerance_days"])
    period, epoch = float(target["period_days"]), float(target["epoch_btjd"])
    if data_time.size == 0:
        return {"transits_in_data": 0, "transits_recovered": 0, "period_match": False}
    m = np.arange(
        np.ceil((data_time.min() - epoch) / period),
        np.floor((data_time.max() - epoch) / period) + 1,
    )
    predicted = epoch + m * period
    in_data = [t for t in predicted if np.min(np.abs(data_time - t)) < tol]
    events = _events(tces)
    recovered = sum(bool(np.any(np.abs(events - t) <= tol)) for t in in_data)
    rel = float(cfg["period_rel_tolerance"])
    periodic = tces[tces["kind"] == "periodic"]["period_days"].to_numpy(dtype=float)
    match = bool(np.any(np.abs(periodic - period) / period <= rel))
    for row in tces[tces["kind"] == "duo"].to_dict("records"):
        if any(
            not a["pruned"] and abs(a["period_days"] - period) / period <= rel
            for a in row["aliases"]
        ):
            match = True
    return {
        "transits_in_data": len(in_data),
        "transits_recovered": recovered,
        "period_match": match,
    }


def tces_at(
    events: pd.DataFrame,
    duo_candidates: pd.DataFrame,
    tces: pd.DataFrame,
    threshold: float | Mapping[str, float],
) -> pd.DataFrame:
    """Return the TCEs a star would have at another single-event threshold.

    Built from the recorded search-pass events and the duo candidates of the
    run (both kept down to ``detection_floor_snr``), so no new search is
    needed. ``threshold`` is one SNR for every product or one per product.
    Periodic TCEs are taken from the run unchanged.
    """
    from golge.search.pipeline import promoted  # noqa: PLC0415

    def limit(product: str) -> float:
        return float(threshold[product]) if isinstance(threshold, Mapping) else float(threshold)

    singles = pd.DataFrame(columns=["kind", "t0_btjd"])
    if len(events):
        keep = events["snr"].to_numpy() >= events["product"].map(limit).to_numpy()
        singles = events.loc[keep, ["t0_btjd"]].assign(kind="single")
    duos = pd.DataFrame(columns=["kind", "t0_btjd", "t0_2_btjd", "aliases"])
    if len(duo_candidates):
        limits = {p: limit(p) for p in ("TESS-SPOC", "QLP", "TGLC")}
        records = [{str(k): v for k, v in r.items()} for r in duo_candidates.to_dict("records")]
        rows = [r for r in records if promoted(r, limits)]
        if rows:
            duos = pd.DataFrame(rows)
    periodic = tces[tces["kind"] == "periodic"] if len(tces) else tces
    return pd.concat([singles, duos, periodic], ignore_index=True)
