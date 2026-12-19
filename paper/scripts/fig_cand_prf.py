"""Where the dip of TIC 28245562 is: the PRF test of the follow-up, ``figures/cand_prf.pdf``.

Left: the mean out-of-event image of the event's TESScut cube, with every
Gaia DR3 star the PRF fit used (at its position moved to the event, plus the
fit's common shift) and the fit region. Middle: out of event minus in event.
Right: the shares of the summed flux drop the fit gives the target and its
neighbour, with the error of the run.

The fitted PRF models are not drawn: the SPOC PRF files the run read from
MAST are not among the saved outputs, and the paper downloads nothing.

Read: the follow-up run's ``followup.json`` (event, F4), ``prf.csv`` (the
stars, their fitted positions and flux drops) and the cached TESScut cube.
"""

import json

import numpy as np
import pandas as pd
from matplotlib import patheffects
from matplotlib.patches import Rectangle

import cutouts
import paperlib
from golge.config import load_config
from golge.followup import prf
from golge.vetting import pixels

OUTLINE = [patheffects.withStroke(linewidth=1.6, foreground="white")]


def main() -> None:
    """Write ``figures/cand_prf.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    stars = pd.read_csv(paperlib.followup_file("prf.csv").path)
    cfg_v = load_config("exploratory")["vetting"]
    cfg = load_config("exploratory")["followup"]
    f4 = summary["F4"]
    t0 = float(summary["fit"]["percentiles"]["t0"][1])
    t14 = float(summary["tce"]["duration_days"])
    cut = cutouts.read(paperlib.CANDIDATE_TIC, int(summary["event"]["sector"]))
    inside, outside = pixels.event_masks(cut.time, cut.good, t0, t14, cfg_v)
    out_image = np.nanmean(cut.cube[outside], axis=0)
    in_image = np.nanmean(cut.cube[inside], axis=0)
    shift = (float(f4["shift_px"][0]), float(f4["shift_px"][1]))
    col = stars["col"].to_numpy(dtype=float) + shift[0]
    row = stars["row"].to_numpy(dtype=float) + shift[1]
    order = stars["order"].to_numpy(dtype=int)
    shape_ = out_image.shape
    mask = prf.central_mask(
        shape_, (col[order == 0][0], row[order == 0][0]), int(cfg["prf_fit_px"])
    )
    rows_cols = np.nonzero(mask)

    fig = plt.figure(figsize=(paperlib.PAGE_IN, 2.35))
    grid = fig.add_gridspec(1, 3, width_ratios=[1.0, 1.0, 0.8], wspace=0.6)
    for i, (image, title) in enumerate(
        ((out_image, "out of event"), (out_image - in_image, "out minus in"))
    ):
        ax = fig.add_subplot(grid[i])
        shown = ax.imshow(image, origin="lower", cmap="cividis", interpolation="nearest")
        shown.set_rasterized(True)
        bar = fig.colorbar(shown, ax=ax, fraction=0.046, pad=0.03)
        bar.set_label(r"e$^-$ s$^{-1}$")
        ax.add_patch(
            Rectangle(
                (rows_cols[1].min() - 0.5, rows_cols[0].min() - 0.5),
                float(np.ptp(rows_cols[1]) + 1),
                float(np.ptp(rows_cols[0]) + 1),
                fill=False,
                edgecolor="white",
                linewidth=0.7,
                linestyle="--",
            )
        )
        others = order == 2  # noqa: PLR2004 - prf.csv order: 0 target, 1 neighbour, 2 the other stars
        ax.scatter(
            col[others], row[others], s=14, facecolors="none", edgecolors="white", linewidths=0.7
        )
        ax.plot(
            col[order == 0],
            row[order == 0],
            "x",
            ms=7,
            mew=1.6,
            color="black",
            path_effects=OUTLINE,
        )
        ax.plot(
            col[order == 1],
            row[order == 1],
            "+",
            ms=8,
            mew=1.6,
            color=paperlib.COLOURS["vermilion"],
            path_effects=OUTLINE,
        )
        ax.set_xlim(-0.5, shape_[1] - 0.5)
        ax.set_ylim(-0.5, shape_[0] - 0.5)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(title)

    ax = fig.add_subplot(grid[2])
    shares = [float(f4["share_target"]), float(f4["share_neighbour"])]
    sigma = float(f4["sigma"])
    ax.bar(
        [0, 1],
        shares,
        yerr=[sigma, sigma],
        color=["0.35", "white"],
        edgecolor="black",
        capsize=3,
        width=0.6,
    )
    ax.set_xticks([0, 1], ["target", "neighbour"])
    ax.axhline(0.0, color="black", lw=0.6)
    ax.set_ylabel("share of the flux drop")
    ax.set_xlim(-0.6, 1.6)
    print(paperlib.save(fig, "cand_prf"))


if __name__ == "__main__":
    main()
