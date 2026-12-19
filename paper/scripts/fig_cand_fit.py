"""The event of TIC 28245562 with the follow-up's transit fit, ``figures/cand_fit.pdf``.

The searched product of the event's sector within the fit window, divided by
the local quadratic baseline, with the model at the posterior medians of the
follow-up's fit (``golge.vetting.shape``, as the run fitted it) and the
residuals.

Read: the follow-up run's ``followup.json`` (the TCE, the event's sector and
product, the fit's percentiles) and its light-curve table of the star; the
fit window from ``configs/exploratory.toml [vetting] fit_window_t14``.
"""

import json

import numpy as np
import pandas as pd

import paperlib
from fig_vetting import event_points, transit_model
from golge.config import load_config

HOURS_PER_DAY = 24.0


def main() -> None:
    """Write ``figures/cand_fit.pdf``."""
    plt = paperlib.setup()
    summary = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    points = pd.read_parquet(
        paperlib.followup_file(f"lightcurves/tic{paperlib.CANDIDATE_TIC}_points.parquet").path
    )
    cfg = load_config("exploratory")["vetting"]
    tce, event = summary["tce"], summary["event"]
    t14 = float(tce["duration_days"])
    near = event_points(
        points,
        int(event["sector"]),
        str(event["product"]),
        float(tce["t0_btjd"]),
        float(cfg["fit_window_t14"]) * t14,
    )
    time = near["time_btjd"].to_numpy(dtype=float)
    flux = near["flux_norm"].to_numpy(dtype=float)
    cadence = float(np.median(near["cadence_s"].to_numpy(dtype=float))) / 86400.0
    fit = {**summary["fit"], "sigma": float(np.std(flux))}
    fine, curve, detrended, at_data = transit_model(time, flux, fit, cadence)
    centre = float(fit["percentiles"]["t0"][1])

    fig = plt.figure(figsize=(paperlib.COLUMN_IN, 3.0))
    grid = fig.add_gridspec(2, 1, height_ratios=[3, 1.1], hspace=0.06)
    ax = fig.add_subplot(grid[0])
    res = fig.add_subplot(grid[1], sharex=ax)
    hours = HOURS_PER_DAY * (time - centre)
    ax.plot(hours, detrended, ".", ms=1.6, color="0.6", rasterized=True)
    width = HOURS_PER_DAY * t14 / 4.0
    edges = np.arange(hours.min(), hours.max() + width, width)
    index = np.digitize(hours, edges)
    bins = [i for i in np.unique(index) if np.count_nonzero(index == i) > 1]
    ax.plot(
        [hours[index == i].mean() for i in bins],
        [detrended[index == i].mean() for i in bins],
        "o",
        ms=2.6,
        color="black",
    )
    ax.plot(HOURS_PER_DAY * (fine - centre), curve, color=paperlib.COLOURS["blue"], lw=1.2)
    ax.set_ylabel("relative flux")
    ax.tick_params(labelbottom=False)
    res.plot(hours, detrended - at_data, ".", ms=1.6, color="0.6", rasterized=True)
    res.axhline(0.0, color=paperlib.COLOURS["blue"], lw=0.9)
    res.set_ylabel("residual")
    res.set_xlabel("hours from fitted mid-time")
    ax.text(
        0.03,
        0.06,
        f"S{int(event['sector'])}, {event['product']}",
        transform=ax.transAxes,
        fontsize=7,
    )
    print(paperlib.save(fig, "cand_fit"))


if __name__ == "__main__":
    main()
