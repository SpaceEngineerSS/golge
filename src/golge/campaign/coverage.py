"""Light-curve coverage of a campaign sample, per product, Tmag bin and sector."""

from collections.abc import Mapping, Sequence
from itertools import pairwise

import numpy as np
import pandas as pd

from golge.campaign.select import SectorDates, baseline_days
from golge.data.mast import PRODUCTS


def sector_column(product: str) -> str:
    """Return the selection column holding a product's sector list."""
    return f"sectors_{product.lower().replace('-', '_')}"


def default_columns() -> dict[str, str]:
    """Return the coverage label to sector-list column mapping for the HLSP products."""
    return {product: sector_column(product) for product in PRODUCTS}


def add_tglc_target_lists(selected: pd.DataFrame, lists: pd.DataFrame) -> pd.DataFrame:
    """Add ``sectors_tglc_all``: API-indexed TGLC sectors plus target-list sectors.

    Parameters
    ----------
    selected
        Selected stars with ``sectors_tglc`` from the MAST API.
    lists
        Output of ``golge tglc-lists``: one row per (star, sector) checked.
    """
    listed = (
        lists[lists["listed"]]
        .groupby("tic_id")["sector"]
        .apply(lambda s: sorted(int(x) for x in s))
    )
    out = selected.copy()
    out["sectors_tglc_all"] = [
        sorted({int(x) for x in api} | set(listed.get(int(tic), [])))
        for tic, api in zip(out["tic_id"], out["sectors_tglc"], strict=True)
    ]
    return out


def _bin_labels(edges: Sequence[float]) -> list[str]:
    labels = [f"[{low:g}, {high:g})" for low, high in pairwise(edges)]
    labels[-1] = labels[-1][:-1] + "]"
    return labels


def coverage_by_bin(
    selected: pd.DataFrame, edges: Sequence[float], columns: Mapping[str, str]
) -> pd.DataFrame:
    """Return, per product and Tmag bin, the fraction of stars with a light curve.

    Parameters
    ----------
    selected
        Selected stars, with ``tmag_bin`` and one sector-list column per product.
    edges
        Tmag bin edges.
    columns
        Coverage label to sector-list column, for example ``default_columns()``.

    Returns
    -------
    pandas.DataFrame
        Columns ``product``, ``tmag_bin``, ``n_stars``, ``n_with_lc``,
        ``fraction_with_lc``, ``median_sectors_per_star`` (over all stars in
        the bin) and ``median_sectors_if_any`` (over stars with a light curve).
    """
    labels = _bin_labels(edges)
    records = []
    for product, column in columns.items():
        for index, label in enumerate(labels):
            group = selected[selected["tmag_bin"] == index]
            counts = np.array([len(s) for s in group[column]], dtype=float)
            with_lc = counts[counts > 0]
            records.append(
                {
                    "product": product,
                    "tmag_bin": label,
                    "n_stars": len(group),
                    "n_with_lc": int(with_lc.size),
                    "fraction_with_lc": float(with_lc.size / len(group)) if len(group) else np.nan,
                    "median_sectors_per_star": float(np.median(counts)) if counts.size else np.nan,
                    "median_sectors_if_any": float(np.median(with_lc)) if with_lc.size else np.nan,
                }
            )
    return pd.DataFrame.from_records(records)


def coverage_by_sector(
    selected: pd.DataFrame, edges: Sequence[float], columns: Mapping[str, str]
) -> pd.DataFrame:
    """Return, per product, sector and Tmag bin, the fraction of observed stars with a light curve.

    A star counts as observed in a sector when TESScut lists that sector for
    its position.
    """
    labels = _bin_labels(edges)
    records: list[dict[str, object]] = []
    for product, column in columns.items():
        for index, label in enumerate(labels):
            group = selected[selected["tmag_bin"] == index]
            observed: dict[int, int] = {}
            covered: dict[int, int] = {}
            for observed_sectors, product_sectors in zip(
                group["observed_sectors"], group[column], strict=True
            ):
                product_set = {int(s) for s in product_sectors}
                for sector in observed_sectors:
                    observed[int(sector)] = observed.get(int(sector), 0) + 1
                    covered[int(sector)] = covered.get(int(sector), 0) + (
                        int(sector) in product_set
                    )
            records.extend(
                {
                    "product": product,
                    "tmag_bin": label,
                    "sector": sector,
                    "n_observed": observed[sector],
                    "n_with_lc": covered[sector],
                    "fraction_with_lc": covered[sector] / observed[sector],
                }
                for sector in sorted(observed)
            )
    return pd.DataFrame.from_records(records)


def multi_year_pairs(
    selected: pd.DataFrame,
    edges: Sequence[float],
    columns: Mapping[str, str],
    dates: SectorDates,
    min_days: float,
) -> pd.DataFrame:
    """Return, per product and Tmag bin, the fraction of stars with a cross-year pair.

    A star has a cross-year pair for a product when two of its light-curve
    sectors from that product are at least ``min_days`` apart (midpoints), the
    minimum for a cross-year duo-transit (``configs/selection.toml``).
    """
    labels = _bin_labels(edges)
    records = []
    for product, column in columns.items():
        for index, label in enumerate(labels):
            group = selected[selected["tmag_bin"] == index]
            hits = sum(baseline_days([int(x) for x in s], dates) >= min_days for s in group[column])
            records.append(
                {
                    "product": product,
                    "tmag_bin": label,
                    "n_stars": len(group),
                    "n_multi_year_pair": int(hits),
                    "fraction_multi_year_pair": hits / len(group) if len(group) else np.nan,
                }
            )
    return pd.DataFrame.from_records(records)
