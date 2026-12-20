"""Vetting figures: one page-width figure per vetted star, ``figures/vet_<tic>.pdf``.

One row per event of the star's TCE: the searched product's light curve of
the event's sector, the event with the fit of test T3 and its residuals, the
median cutout image, and the difference image (out of event minus in event)
with its centroid (test T1) and the Gaia DR3 stars of test T2.

Read: the vetting run (``vetting.json``: events, T1 and T3 results, the fit's
posterior medians; ``neighbours.csv``: the Gaia stars and whether each is
ruled out as the source), the campaign's light-curve table of the star, and
the cached TESScut cube of each event's sector. The difference image and its
centroid are computed again with ``golge.vetting.pixels`` and the model light
curve with ``golge.vetting.shape``, as the vetting run computed them.
"""

import json
from typing import Any

import numpy as np
import pandas as pd
from matplotlib import patheffects
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

import cutouts
import paperlib
from golge.config import load_config
from golge.vetting import pixels, shape

OUTLINE = [patheffects.withStroke(linewidth=1.6, foreground="white")]
HOURS = 24.0


def event_points(
    points: pd.DataFrame, sector: int, product: str, t0: float, half_window: float
) -> pd.DataFrame:
    """Return the good points of one product in one sector, within ``half_window`` of ``t0``."""
    p = points[(points["sector"] == sector) & (points["source_product"] == product)]
    p = p[(p["quality"] == 0) & np.isfinite(p["flux_norm"])].sort_values("time_btjd")
    near = (p["time_btjd"] - t0).abs() <= half_window
    out: pd.DataFrame = p[near]
    return out


def transit_model(
    time: np.ndarray, flux: np.ndarray, t3: dict[str, Any], cadence_days: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return the fit's model on a fine grid and at the data, both on the fitted baseline.

    The model is the transit at the posterior medians (as ``shape.fit`` draws
    its curve) times the local quadratic baseline that best fits the data.
    """
    medians = np.array([float(t3["percentiles"][name][1]) for name in shape.NAMES])
    t0 = float(medians[0])
    sigma = float(t3["sigma"])
    at_data = shape._Model(shape.Data(time, flux, sigma, cadence_days), t0).flux(medians)  # noqa: SLF001 - the vetting run's own model
    fine = np.linspace(time.min(), time.max(), 2000)
    curve = shape._Model(shape.Data(fine, np.ones_like(fine), sigma, cadence_days), t0).flux(  # noqa: SLF001
        medians
    )
    if at_data is None or curve is None:
        msg = "the posterior medians give no transit model"
        raise SystemExit(msg)
    dt = time - t0
    design = at_data[:, None] * np.vstack([np.ones_like(dt), dt, dt**2]).T
    coef, *_ = np.linalg.lstsq(design, flux, rcond=None)
    baseline = np.vstack([np.ones_like(dt), dt, dt**2]).T @ coef
    return fine, curve, flux / baseline, at_data


def _binned(time: np.ndarray, flux: np.ndarray, width: float) -> tuple[np.ndarray, np.ndarray]:
    """Return the mean flux in bins of ``width`` days (bins with a point only)."""
    edges = np.arange(time.min(), time.max() + width, width)
    index = np.digitize(time, edges)
    keep = [i for i in np.unique(index) if np.count_nonzero(index == i) > 1]
    t = np.array([time[index == i].mean() for i in keep])
    f = np.array([flux[index == i].mean() for i in keep])
    return t, f


COMPASS_ARCSEC = 60.0  # length of the north and east arrows
SCALE_ARCSEC = 60.0  # length of the scale bar


def _image(  # noqa: PLR0913, PLR0917 - one panel and what it marks
    ax: Axes,
    image: np.ndarray,
    stars: pd.DataFrame,
    target_px: tuple[float, float],
    title: str,
    centroid: tuple[tuple[float, float], tuple[float, float]] | None = None,
) -> None:
    """Draw one cutout image with the target, the Gaia stars and, if given, the centroid."""
    plt_image = ax.imshow(image, origin="lower", cmap="cividis", interpolation="nearest")
    plt_image.set_rasterized(True)
    shape_ = image.shape
    on = stars["col"].between(-0.5, shape_[1] - 0.5) & stars["row"].between(-0.5, shape_[0] - 0.5)
    ruled = stars[on & stars["ruled_out"]]
    able = stars[on & ~stars["ruled_out"]]
    ax.scatter(
        ruled["col"],
        ruled["row"],
        s=6,
        marker="o",
        facecolors="none",
        edgecolors="0.75",
        linewidths=0.5,
    )
    ax.scatter(
        able["col"],
        able["row"],
        s=28,
        marker="s",
        facecolors="none",
        edgecolors="white",
        linewidths=0.9,
    )
    ax.plot(
        *target_px, marker="x", ms=7, mew=1.6, color="black", path_effects=OUTLINE, linestyle="none"
    )
    if centroid is not None:
        (c_col, c_row), (e_col, e_row) = centroid
        ax.errorbar(
            [c_col],
            [c_row],
            xerr=[e_col],
            yerr=[e_row],
            marker="+",
            ms=9,
            mew=1.6,
            color=paperlib.COLOURS["vermilion"],
            elinewidth=1.0,
            path_effects=OUTLINE,
        )
    ax.set_xlim(-0.5, shape_[1] - 0.5)
    ax.set_ylim(-0.5, shape_[0] - 0.5)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title)


def _light_curve(ax: Axes, points: pd.DataFrame, event: dict[str, Any], t14: float) -> None:
    """Draw the searched product's light curve of the event's sector, binned, with the event."""
    sector, product, t0 = int(event["sector"]), str(event["product"]), float(event["t0"])
    whole = event_points(points, sector, product, t0, np.inf)
    time = whole["time_btjd"].to_numpy(dtype=float)
    flux = whole["flux_norm"].to_numpy(dtype=float)
    ax.plot(time, flux, ".", ms=0.8, color="0.65", rasterized=True)
    bt, bf = _binned(time, flux, t14 / 2.0)
    ax.plot(bt, bf, ".", ms=1.6, color="black")
    ax.set_xlabel("BTJD")
    ax.set_ylabel("rel. flux")
    ax.text(0.03, 0.88, f"S{sector}, {product}", transform=ax.transAxes, fontsize=7)
    low, high = np.nanpercentile(flux, [0.2, 99.8])
    pad = 0.15 * (high - low)
    ax.set_ylim(low - pad, high + pad)
    ax.plot(
        [t0], [low - 0.5 * pad], marker="^", ms=5, color=paperlib.COLOURS["vermilion"], ls="none"
    )


def _fit(ax_fit: Axes, ax_res: Axes, near: pd.DataFrame, t3: dict[str, Any]) -> None:
    """Draw the event, detrended by the fitted baseline, with the T3 model and the residuals."""
    nt = near["time_btjd"].to_numpy(dtype=float)
    nf = near["flux_norm"].to_numpy(dtype=float)
    cadence = float(np.median(near["cadence_s"].to_numpy(dtype=float))) / 86400.0
    fine, curve, detrended, at_data = transit_model(nt, nf, t3, cadence)
    centre = float(t3["percentiles"]["t0"][1])
    ax_fit.plot(HOURS * (nt - centre), detrended, ".", ms=1.5, color="0.35", rasterized=True)
    ax_fit.plot(HOURS * (fine - centre), curve, color=paperlib.COLOURS["blue"], lw=1.1)
    ax_fit.set_ylabel("rel. flux")
    ax_fit.yaxis.set_major_locator(MaxNLocator(4))
    ax_fit.tick_params(labelbottom=False)
    ax_res.plot(
        HOURS * (nt - centre), detrended - at_data, ".", ms=1.5, color="0.35", rasterized=True
    )
    ax_res.axhline(0.0, color=paperlib.COLOURS["blue"], lw=0.8)
    ax_res.set_xlabel("hours from fitted mid-time")
    ax_res.set_ylabel("res.")
    ax_res.yaxis.set_major_locator(MaxNLocator(2, symmetric=True))


def _compass(ax: Axes, wcs: Any, ra: float, dec: float, shape_: tuple[int, ...]) -> None:  # noqa: ANN401 - astropy WCS
    """Draw north and east arrows and a scale bar of SCALE_ARCSEC in the panel's corners."""
    step = COMPASS_ARCSEC / 3600.0
    x0, y0 = wcs.world_to_pixel_values(ra, dec)
    xn, yn = wcs.world_to_pixel_values(ra, dec + step)
    xe, ye = wcs.world_to_pixel_values(ra + step / np.cos(np.radians(dec)), dec)
    arrows = [(float(xn - x0), float(yn - y0)), (float(xe - x0), float(ye - y0))]
    # Start the arrows where both stay inside the panel, labels included.
    base = (
        1.0 - 1.9 * min(0.0, *(a[0] for a in arrows)),
        1.0 - 1.9 * min(0.0, *(a[1] for a in arrows)),
    )
    for (x, y), name in (((xn, yn), "N"), ((xe, ye), "E")):
        dx, dy = float(x - x0), float(y - y0)
        ax.annotate(
            "",
            xy=(base[0] + dx, base[1] + dy),
            xytext=base,
            arrowprops={"arrowstyle": "->", "color": "white", "lw": 0.9},
        )
        ax.text(
            base[0] + 1.4 * dx,
            base[1] + 1.4 * dy,
            name,
            color="white",
            fontsize=6,
            ha="center",
            va="center",
        )
    xs, ys = wcs.world_to_pixel_values(ra, dec + SCALE_ARCSEC / 3600.0)
    length = float(np.hypot(xs - x0, ys - y0))
    right = shape_[1] - 1.2
    ax.plot([right - length, right], [0.6, 0.6], color="white", lw=1.2)
    ax.text(
        right - length / 2,
        1.0,
        f"{SCALE_ARCSEC / 60:.0f} arcmin",
        color="white",
        fontsize=6,
        ha="center",
        va="bottom",
    )


def star_figure(tic: int, plt: Any) -> Figure:  # noqa: ANN401 - matplotlib.pyplot
    """Return the figure of one vetted star."""
    summary = json.loads(
        paperlib.vetting_file(tic, "vetting.json").path.read_text(encoding="utf-8")
    )
    neighbours = pd.read_csv(paperlib.vetting_file(tic, "neighbours.csv").path)
    campaign = int(str(summary["campaign"]).split("-")[1])
    points = pd.read_parquet(
        paperlib.campaign_file(campaign, f"lightcurves/tic{tic}_points.parquet").path
    )
    cfg = load_config("exploratory")["vetting"]
    t14 = float(summary["tce"]["duration_days"])
    events = summary["events"]
    fig: Figure = plt.figure(figsize=(paperlib.PAGE_IN, 1.95 * len(events) + 0.15))
    outer = fig.add_gridspec(
        len(events), 4, width_ratios=[2.0, 1.6, 1.1, 1.1], wspace=0.62, hspace=0.6
    )
    for row, (event, t1, t3) in enumerate(zip(events, summary["T1"], summary["T3"], strict=True)):
        sector, t0 = int(event["sector"]), float(event["t0"])
        _light_curve(fig.add_subplot(outer[row, 0]), points, event, t14)
        near = event_points(
            points, sector, str(event["product"]), t0, float(cfg["fit_window_t14"]) * t14
        )
        cell = outer[row, 1].subgridspec(2, 1, height_ratios=[3, 1.2], hspace=0.05)
        ax_fit = fig.add_subplot(cell[0])
        _fit(ax_fit, fig.add_subplot(cell[1], sharex=ax_fit), near, t3)

        cut = cutouts.read(tic, sector)
        inside, outside = pixels.event_masks(cut.time, cut.good, t0, t14, cfg)
        found = pixels.difference(cut.cube, inside, outside, int(cfg["fit_seed"]))
        cols, rows = cut.wcs.world_to_pixel_values(
            neighbours["ra"].to_numpy(dtype=float), neighbours["dec"].to_numpy(dtype=float)
        )
        stars = neighbours.assign(
            col=np.asarray(cols, dtype=float), row=np.asarray(rows, dtype=float)
        )
        stars["ruled_out"] = stars["ruled_out"].astype(str) == "True"
        target_px = (float(t1["target_px"][0]), float(t1["target_px"][1]))
        median_image = np.nanmedian(cut.cube[cut.good], axis=0)
        ax_median = fig.add_subplot(outer[row, 2])
        _image(ax_median, median_image, stars, target_px, "median image")
        _compass(
            ax_median,
            cut.wcs,
            float(summary["tic"]["ra"]),
            float(summary["tic"]["dec"]),
            median_image.shape,
        )
        _image(
            fig.add_subplot(outer[row, 3]),
            found.image,
            stars,
            target_px,
            "out minus in",
            (found.centroid, found.centroid_error),
        )
    return fig


def main() -> None:
    """Write ``figures/vet_<tic>.pdf`` for every vetted star."""
    plt = paperlib.setup()
    for tic in paperlib.VETTED_TICS:
        fig = star_figure(tic, plt)
        print(paperlib.save(fig, f"vet_{tic}"))
        plt.close(fig)


if __name__ == "__main__":
    main()
