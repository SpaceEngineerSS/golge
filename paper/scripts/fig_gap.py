"""TIC 284992028's event at a data gap and its variability, ``figures/gap_event.pdf``.

Top: TESS-SPOC and QLP within 1.5 d of the event in Sector 72, normalised flux
as the products give it, the gap shaded and the TCE's duration marked.
Middle: the same after the search's own detrending (gap_extra.py). Bottom:
the whole of Sector 72 (TESS-SPOC) folded at the photometric period, the
event at phase 0. Checks added after the review, not pre-registered.

Read: ``paper/gap_extra.json`` and the campaign's light-curve table.
"""

import json

import numpy as np
import pandas as pd

import paperlib
from gap_extra import CAMPAIGN, TIC
from golge.detrend.biweight import detrend

HALF = 1.5
PRODUCTS = (("TESS-SPOC", "blue", "."), ("QLP", "orange", "+"))


def main() -> None:
    """Write ``figures/gap_event.pdf``."""
    plt = paperlib.setup()
    extra = json.loads((paperlib.PAPER / "gap_extra.json").read_text(encoding="utf-8"))
    t0 = float(extra["event"]["t0_btjd"])
    t14 = float(extra["event"]["duration_days"])
    sector = int(extra["event"]["sector"])
    period = float(extra["photometric_period_days"])
    points = pd.read_parquet(
        paperlib.campaign_file(CAMPAIGN, f"lightcurves/tic{TIC}_points.parquet").path
    )
    fig, (raw, flat, fold) = plt.subplots(3, 1, figsize=(paperlib.COLUMN_IN, 5.0))
    for (product, colour, marker), info in zip(PRODUCTS, extra["event_products"], strict=True):
        g = points[(points["sector"] == sector) & (points["source_product"] == product)]
        g = g.sort_values("time_btjd")
        time = g["time_btjd"].to_numpy(dtype=float)
        flux = g["flux_norm"].to_numpy(dtype=float)
        good = (g["quality"].to_numpy() == 0) & np.isfinite(flux)
        detrended = detrend(
            time, flux, good, np.full(len(time), sector), float(info["detrend_window_days"])
        )
        near = np.abs(time - t0) < HALF
        days = time[near] - t0
        kw = {"ms": 1.2, "color": paperlib.COLOURS[colour], "rasterized": True}
        raw.plot(days, flux[near], marker, label=product, **kw)
        flat.plot(days, detrended[near], marker, label=product, **kw)
        if product == "TESS-SPOC":
            keep = good
            phase = ((time[keep] - t0) / period + 0.25) % 1.0 - 0.25
            fold.plot(phase, flux[keep], ".", ms=0.8, color="0.4", rasterized=True)
    for ax in (raw, flat):
        for gap in extra["event_products"][0]["gaps"]:
            ax.axvspan(gap["start_btjd"] - t0, gap["end_btjd"] - t0, color="0.85", lw=0)
        ax.axvspan(-t14 / 2, t14 / 2, color=paperlib.COLOURS["yellow"], alpha=0.5, lw=0)
        ax.set_xlim(-HALF, HALF)
    raw.set_ylabel("flux")
    flat.set_ylabel("detrended flux")
    flat.set_xlabel(f"days from BTJD {t0:.3f} (Sector {sector})")
    raw.legend(loc="lower right", markerscale=4)
    fold.axvline(0.0, color=paperlib.COLOURS["yellow"], lw=1.5)
    fold.set_xlabel(f"phase at P = {period:.2f} d (Sector {sector}, TESS-SPOC; event at 0)")
    fold.set_ylabel("flux")
    fig.tight_layout()
    paperlib.save(fig, "gap_event")


if __name__ == "__main__":
    main()
