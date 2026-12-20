"""Draw what the triage keeps of injected transits that the search recovered and promoted.

Four panels: the share that survives the triage against the injected depth,
the injected duration, the companion radius and the distance to the sector
edge (minus half the duration), with 95 % Clopper-Pearson intervals; all
measured events, and those whose companion is at most the depth rule's
radius. The depth rule's radius and the edge rule's distance are marked.

Reads ``data:triage_recovery/events.parquet`` (one row per recovered and
promoted injected event, with its triage columns), and the levels of
``configs/exploratory.toml [triage]``. Events on stars that match a known
object are left out, as in ``recovery.json``; the totals are checked against it.
"""

import itertools
import json

import numpy as np
import pandas as pd
from matplotlib.ticker import FixedLocator, FormatStrFormatter, NullFormatter

import paperlib
from golge.config import load_config
from golge.validation.injection import clopper_pearson

EVENTS = paperlib.Source("data", "triage_recovery/events.parquet")
SUMMARY = paperlib.Source("data", "triage_recovery/recovery.json")
MIN_EVENTS = 8


def _binned(
    values: np.ndarray, survives: np.ndarray, edges: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return bin centres, shares and their interval of the surviving events per bin."""
    centres, shares, lows, highs = [], [], [], []
    for lo, hi in itertools.pairwise(edges):
        inside = (values >= lo) & (values < hi)
        n = int(inside.sum())
        if n < MIN_EVENTS:
            continue
        k = int(survives[inside].sum())
        low, high = clopper_pearson(k, n)
        centres.append(float(np.sqrt(lo * hi)) if lo > 0 else float(0.5 * (lo + hi)))
        shares.append(k / n)
        lows.append(low)
        highs.append(high)
    return np.array(centres), np.array(shares), np.array(lows), np.array(highs)


def main() -> None:
    """Draw the figure."""
    events = pd.read_parquet(EVENTS.path)
    summary = json.loads(SUMMARY.path.read_text(encoding="utf-8"))
    triage = load_config("exploratory")["triage"]
    max_radius = float(triage["depth"]["max_radius_rjup"])
    edge_days = float(triage["edge"]["edge_days"])

    measured = events[~events["known_object"]]
    planet = measured[measured["companion_radius_rjup"] <= max_radius]
    if (len(measured), int(measured["survives"].sum())) != (
        summary["survive"]["n"],
        summary["survive"]["k"],
    ) or len(planet) != summary["survive_among_planet_sized"]["n"]:
        msg = "events.parquet does not give the totals of recovery.json"
        raise SystemExit(msg)

    panels: list[tuple[str, float, np.ndarray, str, list[float] | None]] = [
        (
            "injected_depth",
            1e3,
            np.geomspace(1.0, 40.0, 11),
            "Injected depth (ppt)",
            [1, 2, 5, 10, 20, 40],
        ),
        (
            "injected_duration_days",
            24.0,
            np.geomspace(2.4, 62.0, 11),
            "Injected duration (h)",
            [3, 6, 12, 24, 48],
        ),
        (
            "companion_radius_rjup",
            1.0,
            np.geomspace(0.33, 7.3, 11),
            r"Companion radius ($R_\mathrm{J}$)",
            [0.5, 1, 2, 4],
        ),
        (
            "edge_days",
            1.0,
            np.array([0.0, 0.15, 0.3, edge_days, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 13.0]),
            "Distance to an edge minus\nhalf the duration (d)",
            None,
        ),
    ]
    plt = paperlib.setup()
    fig, axes = plt.subplots(
        1, 4, figsize=(paperlib.PAGE_IN, 1.9), sharey=True, constrained_layout=True
    )
    groups = [
        (measured, "all measured events", "blue", "o", 0.97),
        (planet, rf"companion $\leq$ {max_radius:g} $R_\mathrm{{J}}$", "vermilion", "s", 1.03),
    ]
    for ax, (column, scale, edges, label, ticks) in zip(axes, panels, strict=True):
        log = ticks is not None
        for frame, name, colour, marker, shift in groups:
            x, share, low, high = _binned(
                frame[column].to_numpy(float) * scale, frame["survives"].to_numpy(bool), edges
            )
            x = x * shift if log else x + (shift - 1.0) * 2.0
            ax.errorbar(
                x,
                share,
                yerr=[share - low, high - share],
                fmt=marker,
                color=paperlib.COLOURS[colour],
                mfc="white" if marker == "s" else paperlib.COLOURS[colour],
                ms=3.2,
                capsize=1.5,
                elinewidth=0.7,
                label=name,
            )
        if ticks is not None:
            ax.set_xscale("log")
            ax.xaxis.set_major_locator(FixedLocator(ticks))
            ax.xaxis.set_major_formatter(FormatStrFormatter("%g"))
            ax.xaxis.set_minor_formatter(NullFormatter())
        if column == "companion_radius_rjup":
            ax.axvline(max_radius, color="0.3", ls="--", lw=0.8)
            ax.text(
                max_radius * 1.07,
                0.98,
                "depth rule",
                rotation=90,
                va="top",
                fontsize=6,
                color="0.3",
            )
        if column == "edge_days":
            ax.axvline(edge_days, color="0.3", ls=":", lw=0.9)
            # Below the points, with an arrow to the line, so the label covers no data.
            ax.annotate(
                "edge rule",
                xy=(edge_days, 0.06),
                xytext=(2.2, 0.06),
                va="center",
                fontsize=6,
                color="0.3",
                arrowprops={"arrowstyle": "->", "color": "0.3", "lw": 0.6},
            )
            ax.set_xlim(-0.3, 9.5)
        ax.set_xlabel(label)
        ax.set_ylim(0.0, 1.02)
    axes[0].set_ylabel("Share kept by the triage")
    axes[0].legend(loc="lower left", handletextpad=0.3, borderaxespad=0.2)
    paperlib.save(fig, "recovery")


if __name__ == "__main__":
    main()
