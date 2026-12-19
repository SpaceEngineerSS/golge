"""Where the dip of TIC 28245562 is: the PRF test of the follow-up, ``figures/cand_prf.pdf``.

Top row: the mean out-of-event image of the event's TESScut cube, the model
the PRF fit gives it (every Gaia DR3 star of the fit times its fitted flux,
plus a constant background) and the residual. Bottom row: the same for the
difference, out of event minus in event, whose model is the difference of
the two fits. Model and residual are shown inside the fit region only. The
markers are the stars of the fit at their positions moved to the event plus
the fit's common shift. Right: the target's share of the summed flux drop
in every bootstrap draw, with the share the run reports and its error.

Read: the follow-up run's ``prf_images.fits`` (the images, the fitted models
and residuals, the fit region; the shift in its header), ``prf.csv`` (the
stars), ``prf_bootstrap.parquet`` (the draws) and ``followup.json`` (F4).
"""

import json

import numpy as np
import pandas as pd
from matplotlib import patheffects
from matplotlib.axes import Axes
from matplotlib.patches import Rectangle

import paperlib
from golge.followup import arrays

OUTLINE = [patheffects.withStroke(linewidth=1.6, foreground="white")]
OTHERS = 2  # prf.csv order: 0 target, 1 neighbour, 2 the other stars


def _stars(ax: Axes, stars: pd.DataFrame, shift: tuple[float, float]) -> None:
    """Mark the target, the neighbour and the other stars of the fit."""
    col = stars["col"].to_numpy(dtype=float) + shift[0]
    row = stars["row"].to_numpy(dtype=float) + shift[1]
    order = stars["order"].to_numpy(dtype=int)
    ax.scatter(
        col[order == OTHERS],
        row[order == OTHERS],
        s=14,
        facecolors="none",
        edgecolors="white",
        linewidths=0.7,
    )
    ax.plot(
        col[order == 0], row[order == 0], "x", ms=7, mew=1.6, color="black", path_effects=OUTLINE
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


def main() -> None:
    """Write ``figures/cand_prf.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    images, _ = arrays.read_prf(paperlib.followup_file(arrays.PRF).path.parent)
    stars = pd.read_csv(paperlib.followup_file("prf.csv").path)
    draws = pd.read_parquet(paperlib.followup_file(arrays.BOOTSTRAP).path)
    f4 = summary["F4"]
    shift = (float(f4["shift_px"][0]), float(f4["shift_px"][1]))
    mask = images["mask"].astype(bool)
    rows, cols = np.nonzero(mask)
    box = (cols.min() - 0.5, rows.min() - 0.5, float(np.ptp(cols) + 1), float(np.ptp(rows) + 1))
    inside = np.where(mask, 1.0, np.nan)
    panels = (
        (
            "out of event",
            images["out"],
            images["model_out"] * inside,
            images["residual_out"] * inside,
        ),
        (
            "out minus in",
            images["difference"],
            (images["model_out"] - images["model_in"]) * inside,
            (images["residual_out"] - images["residual_in"]) * inside,
        ),
    )

    fig = plt.figure(figsize=(paperlib.PAGE_IN, 3.55))
    grid = fig.add_gridspec(2, 5, width_ratios=[1.0, 1.0, 1.0, 0.12, 0.95], wspace=0.5, hspace=0.25)
    for r, (label, data, model, residual) in enumerate(panels):
        low, high = float(np.nanmin(data[mask])), float(np.nanmax(data[mask]))
        reach = float(np.nanmax(np.abs(residual)))
        for c, (image, title, cmap, limits) in enumerate(
            (
                (data, label, "cividis", (low, high)),
                (model, "model", "cividis", (low, high)),
                (residual, "residual", "PuOr_r", (-reach, reach)),
            )
        ):
            ax = fig.add_subplot(grid[r, c])
            shown = ax.imshow(
                image,
                origin="lower",
                cmap=cmap,
                vmin=limits[0],
                vmax=limits[1],
                interpolation="nearest",
            )
            shown.set_rasterized(True)
            bar = fig.colorbar(shown, ax=ax, fraction=0.046, pad=0.03)
            bar.set_label(r"e$^-$ s$^{-1}$")
            ax.add_patch(
                Rectangle(
                    box[:2],
                    box[2],
                    box[3],
                    fill=False,
                    edgecolor="white" if c < 2 else "black",  # noqa: PLR2004 - the residual's scale is light
                    linewidth=0.7,
                    linestyle="--",
                )
            )
            if c == 0:
                _stars(ax, stars, shift)
            ax.set_xlim(-0.5, mask.shape[1] - 0.5)
            ax.set_ylim(-0.5, mask.shape[0] - 0.5)
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_title(title)

    ax = fig.add_subplot(grid[:, 4])
    share = float(f4["share_target"])
    sigma = float(f4["sigma"])
    ax.hist(
        draws["share_target"].to_numpy(dtype=float),
        bins=20,
        orientation="horizontal",
        color="0.75",
        edgecolor="0.35",
        linewidth=0.5,
    )
    ax.axhline(share, color="black", lw=1.0)
    ax.axhspan(share - sigma, share + sigma, color=paperlib.COLOURS["sky"], alpha=0.35, lw=0)
    ax.axhline(0.0, color=paperlib.COLOURS["vermilion"], lw=0.9, ls="--")
    ax.set_ylim(-0.1, 1.45)
    ax.set_ylabel("target's share of the flux drop")
    ax.set_xlabel("bootstrap draws")
    ax.yaxis.set_label_position("right")
    ax.yaxis.tick_right()
    print(paperlib.save(fig, "cand_prf"))


if __name__ == "__main__":
    main()
