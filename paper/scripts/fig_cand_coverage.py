"""TESS coverage of TIC 28245562, ``figures/cand_coverage.pdf``.

Top: the sectors that observed the star, on the mission's time axis, with
the event; the follow-up's sector table lists no future sector. Below: the
light curve of each sector in both FFI products, with the event and the
other dip the follow-up's scan found.

Read: the follow-up run's ``sectors.csv`` (sectors, products, dates,
future), ``followup.json`` (the event's fitted mid-time, F1), ``events.csv``
(dips found by the scan) and its light-curve table of the star.
"""

import json

import numpy as np
import pandas as pd
from astropy.time import Time

import paperlib
from golge.followup.archives import BTJD_ZERO

SCALE_BAR = 0.01  # relative flux of the depth scale bar


def main() -> None:  # noqa: PLR0915 - one figure, panel by panel
    """Write ``figures/cand_coverage.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    sectors = pd.read_csv(paperlib.followup_file("sectors.csv").path)
    dips = pd.read_csv(paperlib.followup_file("events.csv").path)
    points = pd.read_parquet(
        paperlib.followup_file(f"lightcurves/tic{paperlib.CANDIDATE_TIC}_points.parquet").path
    )
    t0 = float(summary["event"]["t0_btjd"][1])
    t0_year = float(Time(t0 + BTJD_ZERO, format="jd", scale="tdb").decimalyear)

    observed = sectors["sector"].astype(int).tolist()
    fig = plt.figure(figsize=(paperlib.PAGE_IN, 3.6))
    grid = fig.add_gridspec(2, len(observed), height_ratios=[0.8, 2.2], hspace=0.55, wspace=0.18)
    top = fig.add_subplot(grid[0, :])
    for _, row in sectors.iterrows():
        start = float(Time(str(row["start"])).decimalyear)
        stop = float(Time(str(row["stop"])).decimalyear)
        top.axvspan(start, stop, color=paperlib.COLOURS["blue"], alpha=0.85)
        top.text(0.5 * (start + stop), 0.62, f"S{int(row['sector'])}", ha="center", fontsize=7)
    top.plot([t0_year], [0.25], marker="v", ms=6, color=paperlib.COLOURS["vermilion"], ls="none")
    first = float(Time(str(sectors["start"].min())).decimalyear)
    last = float(Time(str(sectors["stop"].max())).decimalyear)
    margin = 0.08 * (last - first)
    top.set_xlim(first - margin, last + margin)
    top.set_ylim(0.0, 1.0)
    top.set_yticks([])
    top.set_xlabel("year")
    future = summary["F1"]["future_sectors"]
    top.text(
        0.5,
        0.62,
        "future sectors: " + (", ".join(str(s) for s in future) if future else "none listed"),
        transform=top.transAxes,
        ha="center",
        fontsize=7,
    )

    products = sorted(points["source_product"].unique())
    shift = {p: i for i, p in enumerate(products)}
    for col, sector in enumerate(observed):
        ax = fig.add_subplot(grid[1, col])
        here = points[(points["sector"] == sector) & (points["quality"] == 0)]
        step = None
        for product in products:
            p = here[here["source_product"] == product].sort_values("time_btjd")
            flux = p["flux_norm"].to_numpy(dtype=float)
            if step is None:
                low, high = np.nanpercentile(flux, [1.0, 99.0])
                step = 1.6 * (high - low)
            ax.plot(
                p["time_btjd"],
                flux - shift[product] * step,
                ".",
                ms=0.8,
                color=paperlib.COLOURS["blue" if shift[product] == 0 else "green"],
                rasterized=True,
            )
            ax.text(
                float(here["time_btjd"].min()),
                float(np.nanmedian(flux)) - shift[product] * step + 0.42 * step,
                product,
                fontsize=7,
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5},
            )
        # A depth scale between the two products, at the right of the panel.
        first = here[here["source_product"] == products[0]]["flux_norm"].to_numpy(dtype=float)
        middle = float(np.nanmedian(first)) - 0.5 * (step or 0.0)
        x_lo, x_hi = ax.get_xlim()
        x_bar = x_hi - 0.03 * (x_hi - x_lo)
        ax.plot(
            [x_bar, x_bar],
            [middle - SCALE_BAR / 2, middle + SCALE_BAR / 2],
            color=paperlib.COLOURS["black"],
            lw=1.2,
        )
        ax.text(
            x_bar - 0.01 * (x_hi - x_lo),
            middle,
            f"{1000 * SCALE_BAR:.0f} ppt",
            ha="right",
            va="center",
            fontsize=7,
        )
        ax.set_xlim(x_lo, x_hi)
        ax.set_xlabel("BTJD")
        ax.set_yticks([])
        if col == 0:
            ax.set_ylabel("rel. flux (offset by product)")
        lo = ax.get_ylim()[0]
        if p["time_btjd"].min() <= t0 <= p["time_btjd"].max():
            ax.plot(
                [t0],
                [lo],
                marker="^",
                ms=6,
                color=paperlib.COLOURS["vermilion"],
                ls="none",
                clip_on=False,
            )
        for _, dip in dips[dips["sector"] == sector].iterrows():
            ax.plot(
                [float(dip["time_btjd"])],
                [lo],
                marker="^",
                ms=6,
                mfc="none",
                mec=paperlib.COLOURS["black"],
                ls="none",
                clip_on=False,
            )
        ax.set_title(f"S{sector}")
    print(paperlib.save(fig, "cand_coverage"))


if __name__ == "__main__":
    main()
