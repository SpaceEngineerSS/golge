"""The periods TIC 28245562 may have, ``figures/cand_periods.pdf``.

Top: the fit's whole period posterior, as samples per bin of log period,
with the samples left once the TESS coverage excludes its periods (F2) and
once the archives' folds exclude theirs too (F3). A sample belongs to the
grid period nearest it in ln P, as in the run. Bottom: the share of the grid
periods in each bin that TESS, and TESS with the archives, exclude.

Read: the follow-up run's ``posterior_samples.parquet`` (the samples),
``period_grid.parquet`` (the grid and the periods each data set excludes)
and ``followup.json`` (F2 and F3, whose shares the samples reproduce).
"""

import json

import numpy as np
import pandas as pd

import paperlib
from golge.followup import arrays, periods

BINS_PER_DECADE = 30
TOLERANCE = 1e-9  # the shares from the saved arrays must equal the run's


def main() -> None:
    """Write ``figures/cand_periods.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    samples = pd.read_parquet(paperlib.followup_file(arrays.SAMPLES).path)["period"].to_numpy(
        dtype=float
    )
    grid = pd.read_parquet(paperlib.followup_file(arrays.GRID).path)
    grid_p = grid["period_days"].to_numpy(dtype=float)
    tess = grid["excluded_TESS"].to_numpy(dtype=bool)
    every = np.logical_or.reduce(
        [grid[c].to_numpy(dtype=bool) for c in grid.columns if c.startswith("excluded_")]
    )
    nearest = periods.nearest_index(grid_p, samples)
    shares = (float(np.mean(tess[nearest])), float(np.mean(every[nearest])))
    reported = (
        float(summary["F2"]["mass_excluded_by_tess"]),
        float(summary["F3_mass_excluded_total"]),
    )
    if max(abs(a - b) for a, b in zip(shares, reported, strict=True)) > TOLERANCE:
        msg = f"the saved arrays give {shares}, the run reported {reported}"
        raise ValueError(msg)

    low = np.floor(np.log10(samples.min()) * 10) / 10
    high = np.ceil(np.log10(samples.max()) * 10) / 10
    edges = np.logspace(low, high, round((high - low) * BINS_PER_DECADE) + 1)
    fig = plt.figure(figsize=(paperlib.COLUMN_IN, 3.7))
    layout = fig.add_gridspec(2, 1, height_ratios=[2.4, 1], hspace=0.08)
    ax = fig.add_subplot(layout[0])
    below = fig.add_subplot(layout[1], sharex=ax)
    ax.hist(samples, bins=edges, histtype="step", color="black", lw=0.9, label="posterior")
    ax.hist(
        samples[~tess[nearest]],
        bins=edges,
        color=paperlib.COLOURS["sky"],
        label=f"allowed by TESS ({100 * (1 - shares[0]):.1f} %)",
    )
    ax.hist(
        samples[~every[nearest]],
        bins=edges,
        histtype="step",
        color=paperlib.COLOURS["vermilion"],
        lw=1.0,
        ls="--",
        label=f"and by the archives ({100 * (1 - shares[1]):.1f} %)",
    )
    ax.set_xscale("log")
    ax.set_ylabel("samples per bin")
    ax.tick_params(labelbottom=False)
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), borderaxespad=0.0)

    index = np.digitize(grid_p, edges) - 1
    keep = (index >= 0) & (index < len(edges) - 1)
    counts = np.bincount(index[keep], minlength=len(edges) - 1)
    for mask, colour, style, label in (
        (tess, paperlib.COLOURS["sky"], "-", "TESS"),
        (every, paperlib.COLOURS["vermilion"], "--", "TESS + archives"),
    ):
        hits = np.bincount(index[keep], weights=mask[keep], minlength=len(edges) - 1)
        with np.errstate(invalid="ignore", divide="ignore"):
            share = np.where(counts > 0, hits / counts, np.nan)
        below.stairs(share, edges, color=colour, ls=style, lw=1.0, label=label)
    below.legend(loc="upper right", handlelength=1.6)
    below.set_ylim(0, 1.05)
    below.set_ylabel("periods\nexcluded")
    below.set_xlabel("period (days)")
    print(paperlib.save(fig, "cand_periods"))


if __name__ == "__main__":
    main()
