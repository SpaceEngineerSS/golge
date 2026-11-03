"""Plot one star's light curves with its null-realization events and quality flags.

Usage: python scripts/p2_inspect_star.py TIC OUT_PNG

Top panel per sector: normalised flux, with cadences that survive the
pipeline masks in black and masked cadences in grey. Middle: the same good
cadences after the per-star detrend. Bottom: null events at SNR >= 20 from
the first 10 realizations of each family, as their trial windows.
"""

import sys
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, "scripts")
import p2_variability as var
from golge.config import load_config
from golge.search.stitch import load_star

MIN_SNR = 20.0
REALIZATIONS_SHOWN = 10


def main() -> None:
    """Write the figure."""
    tic, out = int(sys.argv[1]), Path(sys.argv[2])
    lc = load_star(var.ROOT / "lightcurves", tic, load_config("search")["stitch"]["priority"])
    sel = var._selected()  # noqa: SLF001
    good = var._cleaned(lc, sel.loc[tic, "observed_ccds"])  # noqa: SLF001
    resid = var._residuals(tic, lc, good)  # noqa: SLF001
    events = []
    for family in ("shuffle", "inverted"):
        e = pd.read_parquet(var.ROOT / "far" / family / f"tic{tic}_events.parquet")
        events.append(
            e[(e["snr"] >= MIN_SNR) & (e["realization"] < REALIZATIONS_SHOWN)].assign(family=family)
        )
    ev = pd.concat(events)
    sectors = list(np.unique(lc.sector))
    fig, axes = plt.subplots(3, len(sectors), figsize=(6 * len(sectors), 8), squeeze=False)
    for j, sector in enumerate(sectors):
        m = lc.sector == sector
        t = lc.time[m]
        ax = axes[0][j]
        ax.plot(t[~good[m]], lc.flux[m][~good[m]], ".", color="0.7", ms=2, label="masked")
        ax.plot(t[good[m]], lc.flux[m][good[m]], ".", color="k", ms=2, label="good")
        ax.axhline(0, color="r", lw=0.8)
        ax.set_title(f"TIC {tic}, Sector {sector}, {lc.product[m][0]}")
        ax.set_ylabel("normalised flux")
        ax.legend(fontsize=7)
        ax = axes[1][j]
        ax.plot(t[good[m]], resid[m][good[m]], ".", color="k", ms=2)
        ax.set_ylabel("detrended residual")
        ax = axes[2][j]
        for family, colour in (("shuffle", "tab:blue"), ("inverted", "tab:orange")):
            x = ev[(ev["sector"] == sector) & (ev["family"] == family)]
            ax.vlines(x["t0_btjd"], 0, x["snr"], color=colour, lw=0.6, label=family)
        ax.set_ylabel("null event SNR (>= 20)")
        ax.set_xlabel("BTJD")
        ax.legend(fontsize=7)
    fig.suptitle("Null-realization events are synthetic by construction", fontsize=9)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=110)
    print(out)


if __name__ == "__main__":
    main()
