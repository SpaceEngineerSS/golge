"""Draw the eclipsing-binary candidates that no catalogue knows.

One panel per star of every campaign's eclipsing-binary side report: the
unflagged light curve of the product that carries the star's strongest
single event (or, without one, the first event of its strongest duo), with
one-hour bins, in days from the event. Where the report gives the event's
ecliptic latitude (from code ``e82f712`` on), the panel says whether the
star lies in the ecliptic band the report flags.

Reads ``previews/campaign-<N>[@<commit>]/eb_candidates/eb_candidates.csv``
(newest tagged run, through ``paperlib.preview_file``) and
``campaigns/campaign-<N>/lightcurves/tic<TIC>_points.parquet``.
"""

import ast
import math
from typing import Any

import numpy as np
import pandas as pd

import paperlib

BIN_DAYS = 1.0 / 24.0
COLUMNS = 5


def _products(cell: object) -> list[str]:
    """Return the product names of a table cell such as ``['QLP' 'TESS-SPOC']``."""
    return [str(p) for p in ast.literal_eval(str(cell).replace("' '", "', '"))]


def _stars() -> list[tuple[int, "pd.Series[Any]"]]:
    """Return (campaign, strongest event row) for every candidate star, in campaign order."""
    out = []
    for campaign in (*paperlib.LOCAL_CAMPAIGNS, *paperlib.TIKE_CAMPAIGNS):
        source = paperlib.preview_file(campaign, "eb_candidates/eb_candidates.csv")
        if source is None:
            continue
        table = pd.read_csv(source.path)
        for _, rows in table.groupby("tic_id", sort=False):
            singles = rows[rows["kind"] == "single"]
            pick = (singles if not singles.empty else rows).sort_values("snr", ascending=False)
            out.append((campaign, pick.iloc[0]))
    return out


def _binned(t: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return one-hour medians of a light curve."""
    index = np.floor((t - t.min()) / BIN_DAYS).astype(int)
    keys = np.unique(index)
    return (
        np.array([np.median(t[index == i]) for i in keys]),
        np.array([np.median(f[index == i]) for i in keys]),
    )


def main() -> None:
    """Draw the figure."""
    stars = _stars()
    rows = math.ceil(len(stars) / COLUMNS)
    plt = paperlib.setup()
    fig, axes = plt.subplots(
        rows,
        COLUMNS,
        figsize=(paperlib.PAGE_IN, 1.45 * rows + 0.2),
        constrained_layout=True,
        squeeze=False,
    )
    for ax, (campaign, row) in zip(axes.flat, stars, strict=False):
        tic = int(str(row["tic_id"]))
        t0 = float(str(row["t0_btjd"]))
        half = max(4.0 * float(str(row["duration_days"])), 0.6)
        product = _products(row["products"])[0]
        source = paperlib.campaign_file(campaign, f"lightcurves/tic{tic}_points.parquet")
        points = pd.read_parquet(source.path)
        keep = (
            (points["quality"] == 0)
            & np.isfinite(points["flux_norm"])
            & (points["source_product"] == product)
            & (np.abs(points["time_btjd"] - t0) <= half)
        )
        t = points.loc[keep, "time_btjd"].to_numpy(float) - t0
        f = points.loc[keep, "flux_norm"].to_numpy(float)
        ax.plot(t, f, ".", color="0.72", ms=1.2, rasterized=True)
        if t.size:
            bt, bf = _binned(t, f)
            ax.plot(bt, bf, "o", color=paperlib.COLOURS["blue"], ms=2.2, mfc="white", mew=0.6)
        note = product
        flag = str(row["in_ecliptic_band"]) if "in_ecliptic_band" in row.index else ""
        if flag in {"True", "False"}:
            band = "in band" if flag == "True" else "outside band"
            note += f", $\\beta$ = {float(str(row['ecl_lat_deg'])):.1f}$^\\circ$, {band}"
        ax.set_title(f"TIC {tic} (c{campaign})\n{note}", fontsize=6, loc="left")
        ax.tick_params(labelsize=6)
    for ax in axes.flat[len(stars) :]:
        ax.set_visible(False)
    for ax in axes[-1]:
        ax.set_xlabel("Days from the event", fontsize=7)
    for ax in axes[:, 0]:
        ax.set_ylabel("Normalised flux", fontsize=7)
    paperlib.save(fig, "eb")


if __name__ == "__main__":
    main()
