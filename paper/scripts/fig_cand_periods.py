"""The periods TIC 28245562 may still have, ``figures/cand_periods.pdf``.

Top: the fit's period posterior that survives, as mass per bin of log
period: the share left by the TESS coverage (F2) and the share left once the
archives' folds exclude their periods too (F3). Bottom: the period ranges
each allows, so that the gaps are the excluded periods.

Read: the follow-up run's ``periods_allowed_tess.csv`` (ranges allowed by
TESS, with the posterior mass in each), ``periods_allowed.csv`` (ranges
allowed by TESS and the archives) and ``followup.json`` (F2, F3).

The posterior samples the run drew are not saved, so the mass the TESS
coverage excludes is not drawn as a distribution; F2 gives its total.
"""

import json

import numpy as np
import pandas as pd

import paperlib

BINS_PER_DECADE = 40


def _mass_per_bin(ranges: pd.DataFrame, edges: np.ndarray) -> np.ndarray:
    """Return the posterior mass of ``ranges`` per bin, each range shared by its log overlap."""
    out = np.zeros(len(edges) - 1)
    lo_e, hi_e = np.log(edges[:-1]), np.log(edges[1:])
    for lo, hi, mass in zip(
        np.log(ranges["period_min_days"].to_numpy(dtype=float)),
        np.log(ranges["period_max_days"].to_numpy(dtype=float)),
        ranges["mass"].to_numpy(dtype=float),
        strict=True,
    ):
        if hi <= lo:
            out[min(max(np.searchsorted(edges, np.exp(lo)) - 1, 0), len(out) - 1)] += mass
            continue
        overlap = np.clip(np.minimum(hi_e, hi) - np.maximum(lo_e, lo), 0.0, None)
        out += mass * overlap / (hi - lo)
    return out


def main() -> None:
    """Write ``figures/cand_periods.pdf``."""
    plt = paperlib.setup()
    tess = pd.read_csv(paperlib.followup_file("periods_allowed_tess.csv").path)
    both = pd.read_csv(paperlib.followup_file("periods_allowed.csv").path)
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    sampled = tess[tess["mass"] > 0]
    low = float(np.log10(sampled["period_min_days"].min()))
    high = float(np.log10(sampled["period_max_days"].max()))
    edges = np.logspace(
        np.floor(low * 10) / 10, np.ceil(high * 10) / 10, int((high - low) * BINS_PER_DECADE) + 2
    )

    fig = plt.figure(figsize=(paperlib.COLUMN_IN, 3.2))
    grid = fig.add_gridspec(2, 1, height_ratios=[3, 1], hspace=0.08)
    ax = fig.add_subplot(grid[0])
    strip = fig.add_subplot(grid[1], sharex=ax)
    m_tess = _mass_per_bin(tess[tess["mass"] > 0], edges)
    m_both = _mass_per_bin(both[both["mass"] > 0], edges)
    ax.stairs(m_tess, edges, fill=True, color=paperlib.COLOURS["sky"], label="allowed by TESS")
    ax.stairs(
        m_both,
        edges,
        color=paperlib.COLOURS["vermilion"],
        lw=1.0,
        label="allowed by TESS and the archives",
    )
    ax.set_xscale("log")
    ax.set_ylabel("posterior mass per bin")
    ax.tick_params(labelbottom=False)
    ax.legend(loc="upper left")
    excluded = float(summary["F2"]["mass_excluded_by_tess"])
    ax.text(
        0.97,
        0.62,
        f"excluded by TESS: {100 * excluded:.1f} %",
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=7,
    )
    for y, (ranges, colour) in enumerate(
        ((both, paperlib.COLOURS["vermilion"]), (tess, paperlib.COLOURS["sky"]))
    ):
        spans = list(
            zip(
                ranges["period_min_days"].to_numpy(dtype=float),
                (ranges["period_max_days"] - ranges["period_min_days"]).to_numpy(dtype=float),
                strict=True,
            )
        )
        strip.broken_barh(spans, (y + 0.15, 0.7), color=colour, linewidth=0)
    strip.set_yticks([0.5, 1.5], ["TESS + archives", "TESS"])
    strip.set_ylim(0, 2)
    strip.set_xlabel("period (days)")
    print(paperlib.save(fig, "cand_periods"))


if __name__ == "__main__":
    main()
