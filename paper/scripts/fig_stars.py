"""Draw the stars drawn and searched per campaign, and their magnitudes: figures/stars.pdf.

Left: per campaign, the stars drawn (``selection.parquet``, ``selected``) and
the stars searched (``search_status.parquet``, state ``ready``). Right: the
TESS magnitudes of the searched stars, from ``selection.parquet``.
"""

import numpy as np
import pandas as pd

import paperlib

CAMPAIGNS = (*paperlib.LOCAL_CAMPAIGNS, *paperlib.TIKE_CAMPAIGNS)


def counts(n: int) -> tuple[pd.DataFrame, int]:
    """Return campaign ``n``'s drawn stars with a searched column, and the number searched."""
    sel = pd.read_parquet(paperlib.campaign_file(n, "selection.parquet").path)
    drawn = sel[sel["selected"]].copy()
    status = paperlib.campaign_file(n, "search_status.parquet")
    ready: set[int] = set()
    if status.exists():
        st = pd.read_parquet(status.path)
        ready = set(st.loc[st["state"] == "ready", "tic_id"].astype(int))
    drawn["searched"] = drawn["tic_id"].astype(int).isin(ready)
    return drawn, int(drawn["searched"].sum())


def main() -> None:
    """Draw and save the figure."""
    plt = paperlib.setup()
    col = paperlib.COLOURS
    fig, (left, right) = plt.subplots(
        1, 2, figsize=(paperlib.PAGE_IN, 2.3), gridspec_kw={"width_ratios": [1.6, 1]}
    )
    x = np.arange(len(CAMPAIGNS))
    drawn_n, searched_n, mags = [], [], []
    for n in CAMPAIGNS:
        drawn, searched = counts(n)
        drawn_n.append(len(drawn))
        searched_n.append(searched)
        mags.append(drawn.loc[drawn["searched"], "tmag"].to_numpy(dtype=float))
    left.bar(x, drawn_n, width=0.8, facecolor="none", edgecolor=col["black"], label="drawn")
    left.bar(
        x,
        searched_n,
        width=0.55,
        color=col["blue"],
        hatch="////",
        edgecolor="white",
        label="searched",
    )
    left.set_xticks(x, [str(n) for n in CAMPAIGNS])
    left.set_xlabel("campaign")
    left.set_ylabel("stars")
    left.set_ylim(0, max(drawn_n) * 1.18)
    left.legend(loc="upper right", ncol=2)
    allmag = np.concatenate(mags)
    bins = np.arange(np.floor(allmag.min() * 4), np.ceil(allmag.max() * 4) + 1) / 4
    local = np.concatenate(
        [m for n, m in zip(CAMPAIGNS, mags, strict=True) if n in paperlib.LOCAL_CAMPAIGNS]
    )
    right.hist(allmag, bins=bins, histtype="stepfilled", color=col["sky"], label="all searched")
    right.hist(
        local,
        bins=bins,
        histtype="step",
        color=col["vermilion"],
        linestyle="--",
        label="campaigns 1, 2",
    )
    right.set_xlim(bins[0], bins[-1])
    right.set_xlabel("TESS magnitude")
    right.set_ylabel("stars per 0.25 mag")
    right.legend(loc="upper left")
    fig.tight_layout()
    paperlib.save(fig, "stars")


if __name__ == "__main__":
    main()
