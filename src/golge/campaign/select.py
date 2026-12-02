"""Target selection: FFI-only test, multi-year baseline and novelty-axis tags.

Implements the search sample and novelty axes of ADR 0001; every threshold is
read from ``configs/selection.toml``.
"""

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import combinations, pairwise
from typing import Any

import numpy as np
import pandas as pd

from golge.catalog.tic import TICv82
from golge.data import mast, target_lists

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SectorDates:
    """Start and stop dates of the regular TESS sectors."""

    start: Mapping[int, date]
    stop: Mapping[int, date]

    @classmethod
    def from_config(cls, config: Mapping[str, Any], non_regular: Iterable[int]) -> "SectorDates":
        """Build from the parsed ``configs/tess_sectors.toml``, dropping non-regular entries."""
        skip = set(non_regular)
        start: dict[int, date] = {}
        stop: dict[int, date] = {}
        for key, entry in config["sector"].items():
            number = int(key)
            if number in skip:
                continue
            start[number] = date.fromisoformat(entry["start"])
            stop[number] = date.fromisoformat(entry["stop"])
        return cls(start, stop)

    def midpoint_days(self, sector: int) -> float:
        """Return the sector midpoint as days since the start of Sector 1."""
        origin = self.start[min(self.start)]
        half = (self.stop[sector] - self.start[sector]).days / 2
        return (self.start[sector] - origin).days + half


def tmag_bin(tmag: float, edges: Sequence[float]) -> int | None:
    """Return the index of the half-open bin ``[edge_i, edge_i+1)`` holding tmag.

    The last bin is closed on the right. Values outside all bins give None.
    """
    for index, (low, high) in enumerate(pairwise(edges)):
        last = index == len(edges) - 2
        if low <= tmag < high or (last and tmag == high):
            return index
    return None


def baseline_days(sectors: Iterable[int], dates: SectorDates) -> float:
    """Return the separation of the first and last sector midpoints, in days."""
    regular = [s for s in sectors if s in dates.start]
    if len(regular) < 2:  # noqa: PLR2004
        return 0.0
    return dates.midpoint_days(max(regular)) - dates.midpoint_days(min(regular))


def has_new_baseline(
    sectors: Iterable[int], used: set[int], dates: SectorDates, min_days: float
) -> bool:
    """Return whether some sector pair spans ``min_days`` without both being in ``used``."""
    regular = sorted(s for s in sectors if s in dates.start)
    for first, second in combinations(regular, 2):
        if first in used and second in used:
            continue
        if dates.midpoint_days(second) - dates.midpoint_days(first) >= min_days:
            return True
    return False


@dataclass(frozen=True, slots=True)
class StarFacts:
    """What the novelty tags need to know about one star.

    Parameters
    ----------
    tmag, teff_k, lumclass
        TIC magnitude, effective temperature and luminosity class.
    lc_sectors
        Sectors with a light curve from any product (QLP, TESS-SPOC, or TGLC
        including its target lists).
    tess_spoc_sectors
        Sectors with a TESS-SPOC light curve (the product Hawthorn et al. searched).
    in_hawthorn
        Whether the star is one of the Hawthorn et al. (2024) candidates.
    """

    tmag: float
    teff_k: float | None
    lumclass: str | None
    lc_sectors: Sequence[int]
    tess_spoc_sectors: Sequence[int]
    in_hawthorn: bool


def novelty_tags(
    star: StarFacts, dates: SectorDates, selection: Mapping[str, Any]
) -> dict[str, bool]:
    """Return the four ADR 0001 novelty axes for one star.

    Parameters
    ----------
    star
        Facts about the star.
    dates
        Sector dates.
    selection
        Parsed ``configs/selection.toml``.

    Returns
    -------
    dict
        ``faint``, ``km_dwarf``, ``new_baseline`` and ``outside_prior_samples``.
    """
    novelty = selection["novelty"]
    used = set(novelty["hawthorn_sectors"])
    if star.in_hawthorn:
        used |= set(novelty["cycle5_sectors"])
    km = (
        star.teff_k is not None
        and np.isfinite(star.teff_k)
        and star.teff_k < novelty["km_dwarf_teff_max_k"]
        and star.lumclass == novelty["km_dwarf_lumclass"]
    )
    return {
        "faint": novelty["faint_tmag_min"] <= star.tmag <= novelty["faint_tmag_max"],
        "km_dwarf": bool(km),
        # A cross-year pair of sectors that both have a light curve, at least
        # one of them outside the sectors Hawthorn et al. used (ADR 0001).
        "new_baseline": has_new_baseline(
            star.lc_sectors, used, dates, float(selection["baseline"]["min_days"])
        ),
        "outside_prior_samples": not star.in_hawthorn
        and not set(star.tess_spoc_sectors) & set(novelty["hawthorn_sectors"]),
    }


def candidate_pool(tic: TICv82, selection: Mapping[str, Any]) -> pd.DataFrame:
    """Query the TIC around the configured fields and return a shuffled, filtered pool."""
    sample = selection["sample"]
    tic_filter = selection["tic_filter"]
    frames = []
    for field in sample["fields"]:
        radius = float(sample["field_radius_deg"])
        tile = float(sample.get("tile_deg", radius))
        rows = (
            tic.region_tiled(float(field["ra"]), float(field["dec"]), radius, tile)
            if radius > tile
            else tic.region(float(field["ra"]), float(field["dec"]), radius)
        )
        frame = rows.to_pandas()
        frame["field_ra"] = float(field["ra"])
        frame["field_dec"] = float(field["dec"])
        frames.append(frame)
    pool = pd.concat(frames, ignore_index=True).drop_duplicates(subset="ID")
    disposition = pool["disposition"].astype("string").fillna("")
    keep = (
        (pool["objType"].astype("string") == tic_filter["obj_type"])
        & ~disposition.isin(tic_filter["exclude_dispositions"])
        & pool["Tmag"].between(float(sample["tmag_min"]), float(sample["tmag_max"]))
    )
    pool = pool[keep].copy()
    edges = [float(e) for e in sample["tmag_bins"]]
    pool["tmag_bin"] = [tmag_bin(float(t), edges) for t in pool["Tmag"]]
    rng = np.random.default_rng(int(sample["seed"]))
    shuffled: pd.DataFrame = pool.iloc[rng.permutation(len(pool))].reset_index(drop=True)
    # Applied after shuffling, so excluding a class never reorders the rest.
    lumclass = shuffled["lumclass"].astype("string")
    excluded = lumclass.isin(tic_filter["exclude_lumclass"]).fillna(value=False)
    kept: pd.DataFrame = shuffled[~excluded].reset_index(drop=True)
    return kept


def evaluate_star(
    row: Mapping[str, Any],
    *,
    selection: Mapping[str, Any],
    dates: SectorDates,
    hawthorn_tics: set[int],
) -> dict[str, Any]:
    """Run the FFI-only test and the baseline test, and record light-curve sectors.

    Novelty tags are added later by :func:`tag_novelty`, once the TGLC target
    lists have been checked, because axis 3 depends on light-curve availability.
    """
    tic_id = int(row["ID"])
    queried = datetime.now(UTC)
    short = target_lists.short_cadence_sectors(
        [tic_id], [float(x) for x in selection["ffi_only"]["short_cadence_exptimes_s"]]
    )[tic_id]
    record: dict[str, Any] = {
        "tic_id": tic_id,
        "ra_deg": float(row["ra"]),
        "dec_deg": float(row["dec"]),
        "tmag": float(row["Tmag"]),
        "teff_k": None if pd.isna(row["Teff"]) else float(row["Teff"]),
        "lumclass": None if pd.isna(row["lumclass"]) else str(row["lumclass"]),
        "gaia_dr2_id": None if pd.isna(row["GAIA"]) else int(row["GAIA"]),
        "tmag_bin": int(row["tmag_bin"]),
        "queried_utc": queried.isoformat(timespec="seconds"),
        "short_cadence_sectors": short,
        "ffi_only": not short,
        "observed_sectors": [],
        "baseline_days": 0.0,
        "multi_year": False,
        "in_hawthorn": tic_id in hawthorn_tics,
        "flag": selection["tic_filter"]["flag_missing_lumclass"]
        if pd.isna(row["lumclass"])
        else "",
        "observed_ccds": [],
        "selected": False,
    }
    if short:
        return record
    ccds = mast.observed_ccds(record["ra_deg"], record["dec_deg"])
    observed = sorted({sector for sector, _, _ in ccds})
    record["observed_ccds"] = [list(entry) for entry in ccds]
    baseline = baseline_days(observed, dates)
    record["observed_sectors"] = observed
    record["baseline_days"] = baseline
    record["multi_year"] = baseline >= float(selection["baseline"]["min_days"])
    if not record["multi_year"]:
        return record
    per_product = mast.product_sectors(mast.product_observations(tic_id))
    for product, sectors in per_product.items():
        record[f"sectors_{product.lower().replace('-', '_')}"] = sectors
    record["selected"] = True
    return record


def select(
    pool: pd.DataFrame,
    *,
    selection: Mapping[str, Any],
    dates: SectorDates,
    hawthorn_tics: set[int],
    resume: tuple[Mapping[int, dict[str, Any]], Callable[[dict[str, Any]], None]] | None = None,
) -> pd.DataFrame:
    """Evaluate pool stars bin by bin until each bin holds ``per_bin`` selected stars.

    ``resume`` is (done, keep): ``done`` holds earlier evaluations by TIC (a
    resumed run reuses them, so the order and the result are unchanged), and
    ``keep`` is called with each new evaluation, so a stopped run can resume.

    Returns
    -------
    pandas.DataFrame
        One row per evaluated star, selected or not, so the report can count
        how many were queried and why each was rejected.
    """
    sample = selection["sample"]
    per_bin = int(sample["per_bin"])
    cap = int(sample["max_tested_per_bin"])
    records = []
    for bin_index in range(len(sample["tmag_bins"]) - 1):
        chosen = tested = 0
        for raw in pool[pool["tmag_bin"] == bin_index].to_dict("records"):
            row = {str(key): value for key, value in raw.items()}
            if chosen >= per_bin or tested >= cap:
                break
            tic = int(row["ID"])
            if resume is not None and tic in resume[0]:
                record = dict(resume[0][tic])
            else:
                record = evaluate_star(
                    row, selection=selection, dates=dates, hawthorn_tics=hawthorn_tics
                )
                if resume is not None:
                    resume[1](record)
            records.append(record)
            tested += 1
            chosen += int(record["selected"])
        _LOG.info("Tmag bin %d: %d selected of %d tested", bin_index, chosen, tested)
    frame = pd.DataFrame.from_records(records)
    frame["gaia_dr2_id"] = id_column(frame["gaia_dr2_id"])
    return frame


def id_column(values: Iterable[Any]) -> pd.Series:
    """Return identifiers as a nullable 64-bit integer column.

    Gaia source IDs have 19 digits; a float64 column keeps only about 16, so
    IDs must never pass through floating point.
    """
    return pd.Series(
        pd.array([None if v is None or pd.isna(v) else int(v) for v in values], dtype="Int64")
    )


def attach_dr3_matches(evaluated: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    """Join Gaia DR3 matches onto the selection without losing identifier precision.

    Parameters
    ----------
    evaluated
        Selection table with ``gaia_dr2_id``.
    matches
        Output of :func:`golge.catalog.gaia.best_dr3_match` as a DataFrame.

    Returns
    -------
    pandas.DataFrame
        ``evaluated`` with ``gaia_dr3_id``, ``gaia_match_distance_mas``,
        ``gaia_match_dmag`` and ``gaia_match_candidates``; identifiers stay
        exact integers, with missing values where a star has no match.
    """
    renamed = matches.rename(
        columns={
            "dr2_source_id": "gaia_dr2_id",
            "dr3_source_id": "gaia_dr3_id",
            "angular_distance": "gaia_match_distance_mas",
            "magnitude_difference": "gaia_match_dmag",
            "n_candidates": "gaia_match_candidates",
        }
    )
    left = evaluated.copy()
    left["gaia_dr2_id"] = id_column(left["gaia_dr2_id"]).array
    for column in ("gaia_dr2_id", "gaia_dr3_id", "gaia_match_candidates"):
        renamed[column] = id_column(renamed[column]).array
    return left.merge(renamed, on="gaia_dr2_id", how="left")


LC_COLUMNS = ("sectors_qlp", "sectors_tess_spoc", "sectors_tglc_all")


def tag_novelty(
    selected: pd.DataFrame, dates: SectorDates, selection: Mapping[str, Any]
) -> pd.DataFrame:
    """Add the four ADR 0001 novelty-axis columns to selected stars.

    Parameters
    ----------
    selected
        Selected stars with ``sectors_qlp``, ``sectors_tess_spoc`` and
        ``sectors_tglc_all`` (see ``golge.campaign.coverage.add_tglc_target_lists``).
    dates
        Sector dates.
    selection
        Parsed ``configs/selection.toml``.
    """
    out = selected.copy()
    tags: dict[str, list[bool]] = {
        "faint": [],
        "km_dwarf": [],
        "new_baseline": [],
        "outside_prior_samples": [],
    }
    for row in out.to_dict("records"):
        lc = sorted({int(s) for column in LC_COLUMNS for s in row[column]})
        facts = StarFacts(
            tmag=float(row["tmag"]),
            teff_k=None if pd.isna(row["teff_k"]) else float(row["teff_k"]),
            lumclass=None if pd.isna(row["lumclass"]) else str(row["lumclass"]),
            lc_sectors=lc,
            tess_spoc_sectors=[int(s) for s in row["sectors_tess_spoc"]],
            in_hawthorn=bool(row["in_hawthorn"]),
        )
        for key, value in novelty_tags(facts, dates, selection).items():
            tags[key].append(value)
    for key, values in tags.items():
        out[key] = values
    return out
