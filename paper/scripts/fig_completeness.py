"""Draw the search's recovery of injected transits in the injection campaign.

Two panels: the recovered fraction against the injected radius ratio and
against the injected period, for single events, duos and periodic signals,
with 95 % Clopper-Pearson intervals. Only injections with at least one
transit in the light curve count, as in the campaign's own completeness
table, against whose totals per mode the figure is checked.

A single event counts as recovered only by a promoted single TCE. The
injection campaign put up to ten single events on a star in one search, and
two of them could be found together as one duo TCE; the campaign's own table
counts those, but a real lone transit cannot be found that way.

A fourth curve gives the single events whose event lies in a sector with a
TESS-SPOC light curve (rate_limit.single_sectors, which draws them again
from their seeds): single events are promoted only from TESS-SPOC light
curves, so this is the recovery Section 8's limit uses, there without the
coverage cut. In QLP-only sectors deep single events are recovered, if at
all, only through a duo with another injected event, which the single curve
does not count.

Reads ``data:campaigns/injection/injection_recovery.parquet`` (one row per
injected signal) and ``completeness_mode.parquet`` beside it.
"""

import itertools

import numpy as np
import pandas as pd
from matplotlib.ticker import FixedLocator, FormatStrFormatter, NullFormatter

import paperlib
import rate_limit
from golge.validation.injection import clopper_pearson

RECOVERY = paperlib.Source("data", "campaigns/injection/injection_recovery.parquet")
BY_MODE = paperlib.Source("data", "campaigns/injection/completeness_mode.parquet")
MODES = [
    ("single", "single events", "blue", "o", "-"),
    ("duo", "duos", "vermilion", "s", "--"),
    ("periodic", "periodic", "green", "^", ":"),
    ("single_spoc", "single, TESS-SPOC", "black", "D", "-."),
]


def _curve(
    frame: pd.DataFrame, column: str, edges: np.ndarray, *, log: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return bin centres, recovered fractions and their interval."""
    values = frame[column].to_numpy(float)
    hit = frame["recovered"].to_numpy(bool)
    centres, fractions, lows, highs = [], [], [], []
    for lo, hi in itertools.pairwise(edges):
        inside = (values >= lo) & (values < hi)
        n = int(inside.sum())
        if n == 0:
            continue
        k = int(hit[inside].sum())
        low, high = clopper_pearson(k, n)
        centres.append(float(np.sqrt(lo * hi)) if log else float(0.5 * (lo + hi)))
        fractions.append(k / n)
        lows.append(low)
        highs.append(high)
    return np.array(centres), np.array(fractions), np.array(lows), np.array(highs)


def main() -> None:
    """Draw the figure."""
    rows = pd.read_parquet(RECOVERY.path)
    covered = rows[rows["n_covered"] > 0]
    table = pd.read_parquet(BY_MODE.path)
    totals = {
        str(mode): (int(n), int(k))
        for mode, n, k in table[["mode", "n", "recovered"]].itertuples(index=False)
    }
    for mode, *_ in MODES[:3]:
        part = covered[covered["mode"] == mode]
        if (len(part), int(part["recovered"].sum())) != totals[mode]:
            msg = f"injection_recovery.parquet does not give the {mode} totals of the table"
            raise SystemExit(msg)
    covered = covered.copy()
    lone = covered["mode"] == "single"
    covered.loc[lone, "recovered"] = (
        covered.loc[lone, "recovered_as"].astype(str).str.contains("single")
    )
    spoc = covered.join(rate_limit.single_sectors())
    spoc = spoc[lone & spoc["spoc_sector"].eq(other=True)].copy()
    spoc["mode"] = "single_spoc"
    covered = pd.concat([covered, spoc])

    panels: list[tuple[str, np.ndarray, bool, str, list[float] | None]] = [
        ("radius_ratio", np.linspace(0.02, 0.2, 10), False, "Injected radius ratio", None),
        (
            "period_days",
            np.geomspace(20.0, 1000.0, 9),
            True,
            "Injected period (d)",
            [20, 50, 100, 200, 500, 1000],
        ),
    ]
    plt = paperlib.setup()
    fig, axes = plt.subplots(
        1, 2, figsize=(paperlib.COLUMN_IN, 1.8), sharey=True, constrained_layout=True
    )
    for ax, (column, edges, log, label, ticks) in zip(axes, panels, strict=True):
        for mode, name, colour, marker, line in MODES:
            x, frac, low, high = _curve(covered[covered["mode"] == mode], column, edges, log=log)
            ax.fill_between(x, low, high, color=paperlib.COLOURS[colour], alpha=0.15, lw=0)
            ax.plot(
                x,
                frac,
                ls=line,
                marker=marker,
                color=paperlib.COLOURS[colour],
                mfc="white",
                ms=3,
                label=name,
            )
        if log:
            ax.set_xscale("log")
            ax.xaxis.set_major_locator(FixedLocator(ticks or []))
            ax.xaxis.set_major_formatter(FormatStrFormatter("%g"))
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.set_xlim(edges[0], edges[-1])
        ax.set_xlabel(label)
        ax.set_ylim(0.0, None)
    axes[0].set_ylabel("Recovered fraction")
    handles, labels = axes[0].get_legend_handles_labels()
    axes[1].legend(handles, labels, loc="center", bbox_to_anchor=(0.5, 0.47), handlelength=2.2)
    paperlib.save(fig, "completeness")


if __name__ == "__main__":
    main()
