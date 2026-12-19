"""Draw one real example of each class of false positive the survey met.

Each example is an event whose reading is written down in the repository;
the panel shows the star's light curve (unflagged cadences of the product
that carries the event, and one-hour bins) around it:

- background excursion: campaign 4, TIC 441573915, a triage survivor with a
  background excursion 43.8 times the local scatter
  (docs/reports/p3-triage-recovery.md, Part C); the background is drawn too;
- orbit-start ramp: campaign 14, TIC 393675255, on the second-look list, "the
  flux is low after the mid-sector gap and recovers over about 40 h"
  (docs/reports/p3-second-look.md, B7);
- same-time cluster: campaign 7, the six second-look events in Sector 76,
  camera 1, CCD 1, 0.1 d after the orbit start (p3-second-look.md, Part C);
- stellar variability: campaign 7, TIC 198152175, a survivor read as a
  "spotted rotator, 2 to 4 % modulation in every sector"
  (p3-triage-recovery.md, Part D);
- neighbour blend: campaign 19, TIC 176968859, a survivor whose vetting put
  the centroid on a Gaia neighbour 27 arcsec away and found the QLP event
  twice as deep as the TESS-SPOC one (vetting@ef08fcd, T1 and T5); both
  products are drawn.

The event times, depths and products are read from the campaigns' triage
survivor tables and second-look tables, the light curves from
``campaigns/campaign-<N>/lightcurves/tic<TIC>_points.parquet``.
"""

import ast
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
import pandas as pd

import paperlib

if TYPE_CHECKING:
    from matplotlib.axes import Axes

BIN_DAYS = 1.0 / 24.0
SHORT_BIN_DAYS = 1.0 / 72.0
OFFSET = 0.025
SURVIVORS = "triage/survivors/survivors.csv"
SECOND_LOOK = "second_look/second_look.csv"


class Style(NamedTuple):
    """How one light curve is drawn."""

    colour: str = "blue"
    marker: str = "o"
    label: str | None = None
    shift: float = 0.0
    width: float = BIN_DAYS


def _table(campaign: int, rel: str) -> tuple[pd.DataFrame, paperlib.Source]:
    """Return a campaign report table and its source."""
    source = paperlib.preview_file(campaign, rel)
    if source is None:
        msg = f"campaign {campaign} has no {rel}"
        raise SystemExit(msg)
    return pd.read_csv(source.path), source


def _event(campaign: int, rel: str, tic: int) -> "pd.Series[Any]":
    """Return the table row of a star's event (the strongest when it has several)."""
    table, source = _table(campaign, rel)
    rows = table[table["tic_id"] == tic].sort_values("snr", ascending=False)
    if rows.empty:
        msg = f"TIC {tic} is not in {source}"
        raise SystemExit(msg)
    return rows.iloc[0]


def _products(cell: object) -> list[str]:
    """Return the product names of a table cell such as ``['QLP' 'TESS-SPOC']``."""
    text = str(cell).replace("' '", "', '")
    return [str(p) for p in ast.literal_eval(text)]


def _points(campaign: int, tic: int, product: str, t0: float, half: float) -> pd.DataFrame:
    """Return the unflagged points of one product within ``half`` days of ``t0``."""
    source = paperlib.campaign_file(campaign, f"lightcurves/tic{tic}_points.parquet")
    points = pd.read_parquet(source.path)
    keep = (
        (points["quality"] == 0)
        & np.isfinite(points["flux_norm"])
        & (points["source_product"] == product)
        & (np.abs(points["time_btjd"] - t0) <= half)
    )
    return pd.DataFrame(points[keep].sort_values("time_btjd"))


def _binned(t: np.ndarray, f: np.ndarray, width: float = BIN_DAYS) -> tuple[np.ndarray, np.ndarray]:
    """Return medians of a light curve in bins of ``width`` days."""
    if t.size == 0:
        return t, f
    index = np.floor((t - t.min()) / width).astype(int)
    keys = np.unique(index)
    return (
        np.array([np.median(t[index == i]) for i in keys]),
        np.array([np.median(f[index == i]) for i in keys]),
    )


def _draw(ax: "Axes", points: pd.DataFrame, t0: float, style: Style) -> None:
    """Draw points and their binned medians, in days from ``t0``."""
    t = points["time_btjd"].to_numpy(float) - t0
    f = points["flux_norm"].to_numpy(float) + style.shift
    ax.plot(t, f, ".", color="0.72", ms=1.2, rasterized=True)
    bt, bf = _binned(t, f, style.width)
    ax.plot(
        bt,
        bf,
        style.marker,
        color=paperlib.COLOURS[style.colour],
        ms=2.2,
        mfc="white",
        mew=0.6,
        label=style.label,
    )


def _name(ax: "Axes", title: str, tic: int) -> None:
    """Title a panel and name its star inside it."""
    ax.set_title(title, loc="left")
    ax.text(0.97, 0.95, f"TIC {tic}", transform=ax.transAxes, ha="right", va="top", fontsize=6)


def _star(ax: "Axes", campaign: int, rel: str, tic: int, half: float) -> None:
    """Draw one star's event in the product that carries it."""
    row = _event(campaign, rel, tic)
    t0 = float(str(row["t0_btjd"]))
    _draw(ax, _points(campaign, tic, _products(row["products"])[0], t0, half), t0, Style())


def _background(ax: "Axes", campaign: int, tic: int) -> None:
    """Draw a star's event with its background."""
    row = _event(campaign, SURVIVORS, tic)
    t0 = float(str(row["t0_btjd"]))
    pts = _points(campaign, tic, _products(row["products"])[0], t0, 1.0)
    _draw(ax, pts, t0, Style(label="flux", width=SHORT_BIN_DAYS))
    twin = ax.twinx()
    bg = pts["background"].to_numpy(float)
    twin.plot(
        pts["time_btjd"].to_numpy(float) - t0,
        bg / np.nanmedian(bg),
        ls="--",
        color=paperlib.COLOURS["vermilion"],
        lw=0.8,
        label="background",
    )
    twin.set_ylabel("Background / median", fontsize=7)
    twin.tick_params(labelsize=6)
    lines = ax.get_lines()[1:2] + twin.get_lines()
    ax.legend(lines, [str(ln.get_label()) for ln in lines], loc="lower left", fontsize=6)


def _blend(ax: "Axes", campaign: int, tic: int) -> None:
    """Draw a star's event in its TESS-SPOC and QLP light curves."""
    row = _event(campaign, SURVIVORS, tic)
    t0 = float(str(row["t0_btjd"]))
    for product, colour, marker in (("TESS-SPOC", "blue", "o"), ("QLP", "vermilion", "s")):
        _draw(ax, _points(campaign, tic, product, t0, 1.5), t0, Style(colour, marker, product))
    ax.legend(loc="lower left", fontsize=6)


def _cluster(ax: "Axes", campaign: int, sector: str) -> None:
    """Draw, offset, every second-look event of a campaign in one sector."""
    look, _ = _table(campaign, SECOND_LOOK)
    cluster = look[look["sectors"].astype(str).str.strip("[]").str.strip() == sector]
    cluster = cluster.sort_values("t0_btjd")
    centre = float(np.median(cluster["t0_btjd"]))
    for i, (_, ev) in enumerate(cluster.iterrows()):
        tic = int(str(ev["tic_id"]))
        style = Style(
            paperlib.CYCLE[i % len(paperlib.CYCLE)],
            paperlib.MARKERS[i % len(paperlib.MARKERS)],
            shift=-i * OFFSET,
        )
        _draw(ax, _points(campaign, tic, _products(ev["products"])[0], centre, 2.0), centre, style)
        ax.text(1.95, 1.0 - i * OFFSET + 0.006, f"TIC {tic}", ha="right", fontsize=5.5)
    span = cluster["t0_btjd"].to_numpy(float) - centre
    ax.axvspan(span.min(), span.max(), color="0.85", lw=0, zorder=0)
    ax.set_title(f"(c) Same-time cluster, Sector {sector}", loc="left")
    ax.set_ylabel("Normalised flux, offset")


def main() -> None:
    """Draw the figure."""
    plt = paperlib.setup()
    fig = plt.figure(figsize=(paperlib.PAGE_IN, 4.0), constrained_layout=True)
    grid = fig.add_gridspec(2, 3)
    ax_bg, ax_ramp = fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])
    ax_var, ax_nb = fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1])
    ax_same = fig.add_subplot(grid[:, 2])

    _background(ax_bg, 4, 441573915)
    _name(ax_bg, "(a) Background excursion", 441573915)
    _star(ax_ramp, 14, SECOND_LOOK, 393675255, 3.0)
    _name(ax_ramp, "(b) Orbit-start ramp", 393675255)
    _cluster(ax_same, 7, "76")
    _star(ax_var, 7, SURVIVORS, 198152175, 3.0)
    _name(ax_var, "(d) Stellar variability", 198152175)
    _blend(ax_nb, 19, 176968859)
    _name(ax_nb, "(e) Neighbour blend", 176968859)

    for ax in (ax_bg, ax_ramp, ax_var, ax_nb, ax_same):
        ax.set_xlabel("Days from the event")
    for ax in (ax_bg, ax_var):
        ax.set_ylabel("Normalised flux")
    paperlib.save(fig, "fp_classes")


if __name__ == "__main__":
    main()
