"""The archive photometry of TIC 28245562, ``figures/cand_archives.pdf``.

One row per archive that kept points after its cuts (F3): left, the kept
points against time; middle, the points folded at the TESS-allowed period of
the archive's highest in-transit depth over error, around the transit that
period predicts from the event, with the event's depth for comparison;
right, per bin of log period, the share of the grid periods the archive
tested and the share it excluded, with the share of the posterior mass it
excludes. Archives without a kept point (the follow-up lists the reason) get
no row.

Read: the follow-up run's ``followup.json`` (the event's fitted mid-time and
depth, the TCE's duration, F3 per archive), ``archive_<name>.csv`` (the
kept, normalised points of each archive), ``period_grid.parquet`` (the
periods each archive tested and excluded) and ``posterior_samples.parquet``.
"""

import json

import numpy as np
import pandas as pd
from matplotlib.axes import Axes

import paperlib
from golge.followup import arrays, periods

HOURS_PER_DAY = 24.0
FOLD_HALF_T14 = 5.0  # the run's fold figure shows +-5 T14 around the predicted transit
BINS_PER_DECADE = 30


def _exclusions(ax: Axes, grid: pd.DataFrame, name: str, nearest: np.ndarray) -> None:
    """Draw the share of grid periods ``name`` tested and excluded per bin of log period.

    ``nearest`` gives each posterior sample's grid period; the title gives the
    share of the samples on periods ``name`` excludes.
    """
    mass = float(np.mean(grid[f"excluded_{arrays.column(name)}"].to_numpy(dtype=bool)[nearest]))
    grid_p = grid["period_days"].to_numpy(dtype=float)
    edges = np.logspace(
        np.log10(grid_p[0]),
        np.log10(grid_p[-1]),
        round(np.log10(grid_p[-1] / grid_p[0]) * BINS_PER_DECADE) + 1,
    )
    index = np.clip(np.digitize(grid_p, edges) - 1, 0, len(edges) - 2)
    counts = np.bincount(index, minlength=len(edges) - 1)
    for kind, colour, style, label in (
        ("tested", "0.5", ":", "tested"),
        ("excluded", paperlib.COLOURS["vermilion"], "-", "excluded"),
    ):
        hits = np.bincount(
            index,
            weights=grid[f"{kind}_{arrays.column(name)}"].to_numpy(dtype=float),
            minlength=len(edges) - 1,
        )
        with np.errstate(invalid="ignore", divide="ignore"):
            share = np.where(counts > 0, hits / counts, np.nan)
        ax.stairs(share, edges, color=colour, ls=style, lw=1.0, label=label)
    ax.set_xscale("log")
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("share of periods")
    ax.set_title(f"excludes {100 * mass:.1f} % of the posterior mass", fontsize=7, pad=3)


def _posterior_on_grid() -> tuple[pd.DataFrame, np.ndarray]:
    """Return the period grid and, per posterior sample, the index of its grid period."""
    grid = pd.read_parquet(paperlib.followup_file(arrays.GRID).path)
    samples = pd.read_parquet(paperlib.followup_file(arrays.SAMPLES).path)["period"].to_numpy(
        dtype=float
    )
    return grid, periods.nearest_index(grid["period_days"].to_numpy(dtype=float), samples)


def main() -> None:
    """Write ``figures/cand_archives.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    t0 = float(summary["event"]["t0_btjd"][1])
    depth = float(summary["event"]["depth"][0])
    t14 = float(summary["tce"]["duration_days"])
    names = [n for n, v in summary["F3"].items() if isinstance(v, dict) and int(v["points"]) > 0]
    grid, nearest = _posterior_on_grid()
    fig, axes = plt.subplots(
        len(names),
        3,
        figsize=(paperlib.PAGE_IN, 1.55 * len(names) + 0.3),
        gridspec_kw={"width_ratios": [1.5, 1.0, 1.0], "hspace": 0.5, "wspace": 0.3},
        squeeze=False,
    )
    for (left, right, third), name in zip(axes, names, strict=True):
        info = summary["F3"][name]
        _exclusions(third, grid, name, nearest)
        kept = pd.read_csv(paperlib.followup_file(f"archive_{name.replace(' ', '_')}.csv").path)
        time = kept["time_btjd"].to_numpy(dtype=float)
        flux = kept["flux"].to_numpy(dtype=float)
        left.plot(time, flux, ".", ms=1.0, color="0.35", rasterized=True)
        low, high = np.nanpercentile(flux, [0.5, 99.5])
        pad = 0.2 * (high - low)
        left.set_ylim(low - pad, high + pad)
        left.set_ylabel("rel. flux")
        left.text(0.02, 0.85, name, transform=left.transAxes, fontsize=7)
        if time.min() <= t0 <= time.max():
            left.plot([t0], [low - 0.6 * pad], "^", ms=5, color=paperlib.COLOURS["vermilion"])
        best = info.get("best_period_days")
        if best is None:
            right.set_axis_off()
            continue
        period = float(best)
        phase = ((time - t0 + 0.5 * period) % period) - 0.5 * period
        near = np.abs(phase) <= FOLD_HALF_T14 * t14
        hours = HOURS_PER_DAY * phase[near]
        right.plot(hours, flux[near], ".", ms=1.2, color="0.65", rasterized=True)
        width = 0.5 * HOURS_PER_DAY * t14
        index = np.floor(hours / width + 0.5).astype(int)
        groups = [i for i in np.unique(index) if np.count_nonzero(index == i) > 2]  # noqa: PLR2004 - a scatter needs three points
        right.errorbar(
            [width * i for i in groups],
            [float(np.mean(flux[near][index == i])) for i in groups],
            yerr=[
                float(
                    np.std(flux[near][index == i], ddof=1) / np.sqrt(np.count_nonzero(index == i))
                )
                for i in groups
            ],
            fmt="o",
            ms=2.6,
            color="black",
            elinewidth=0.8,
        )
        right.axvspan(
            -0.5 * HOURS_PER_DAY * t14,
            0.5 * HOURS_PER_DAY * t14,
            color=paperlib.COLOURS["sky"],
            alpha=0.3,
            lw=0,
        )
        centre = float(np.nanmedian(flux[near])) if near.any() else 1.0
        right.axhline(centre - depth, color=paperlib.COLOURS["vermilion"], ls="--", lw=0.9)
        right.axhline(centre, color="black", lw=0.5)
        if near.any():
            lo, hi = np.nanpercentile(flux[near], [1.0, 99.0])
            span = max(hi - lo, 2.5 * depth)
            right.set_ylim(centre - 0.75 * span, centre + 0.6 * span)
        right.set_xlim(-HOURS_PER_DAY * FOLD_HALF_T14 * t14, HOURS_PER_DAY * FOLD_HALF_T14 * t14)
        right.text(0.02, 0.85, f"P = {period:.3f} d", transform=right.transAxes, fontsize=7)
    axes[-1, 0].set_xlabel("BTJD")
    axes[-1, 1].set_xlabel("hours from predicted transit")
    axes[-1, 2].set_xlabel("period (days)")
    axes[0, 2].legend(loc="center right", handlelength=1.6)
    print(paperlib.save(fig, "cand_archives"))


if __name__ == "__main__":
    main()
