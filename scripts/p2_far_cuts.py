"""False-alarm rates per product with and without stars above candidate variability cuts.

Usage: python scripts/p2_far_cuts.py

Reads the null realizations written by ``golge far`` and the beta metric
written by ``scripts/p2_variability.py beta``. A cut removes a star from a
product when its beta for that product is above the cut. For each product
and cut it prints the stars kept, star-equivalents, the adopted rate (larger
of the families) at fixed SNR values, and the lowest SNR whose adopted rate
meets the per-product target, with Poisson and star-bootstrap 95% intervals
there. No cut is applied to the pipeline.
"""

import json

import numpy as np
import pandas as pd

from golge.campaign.consistency import check_outputs, summary_records
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.far import product_targets, rate_curve

ROOT = campaign_dir(load_config("selection")["sample"]["name"])
FAR = load_config("search")["far"]
# None: all stars; a number: drop stars with beta above it; "flag": drop stars
# with the cross-star flag (golge star-flags).
CUTS: tuple[float | str | None, ...] = (None, "flag", 5.0, 3.0, 2.0, 1.5)
SHOW = (7.0, 9.0, 12.0, 15.0, 20.0)
GRID = np.round(np.arange(5.0, 40.01, 0.1), 2)


def _frames(family: str, suffix: str) -> pd.DataFrame:
    frames = []
    for path in sorted((ROOT / "far" / family).glob(f"tic*_{suffix}.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def _keep(
    tic: int, product: str, cut: float | str | None, beta: pd.DataFrame, flagged: set[int]
) -> bool:
    if cut is None:
        return True
    if cut == "flag":
        return tic not in flagged
    value = float(beta["beta_6_12h"].get((tic, product), np.nan))
    return not value > float(cut)


def main() -> None:
    """Print the per-product false-alarm table for each candidate cut."""
    families = list(FAR["families"])
    check_outputs(summary_records(ROOT / "far" / f for f in families), (ROOT.name, "far"))
    summaries = {
        int(json.loads(p.read_text())["tic_id"]): json.loads(p.read_text())
        for p in (ROOT / "far" / families[0]).glob("tic*_summary.json")
    }
    star_products = {t: s["products_searched"] for t, s in summaries.items()}
    target = product_targets(star_products, float(FAR["target_per_star"]))
    beta = pd.read_parquet(ROOT / "star_variability.parquet").set_index(["tic_id", "product"])
    flags_path = ROOT / "star_flags.parquet"
    flagged = (
        set(pd.read_parquet(flags_path).query("cross_star_flag")["tic_id"].astype(int))
        if flags_path.is_file()
        else set()
    )
    events = {f: _frames(f, "events") for f in families}
    rows = []
    for product in ("TESS-SPOC", "QLP", "TGLC"):
        stars = [t for t, p in star_products.items() if product in p]
        for cut in CUTS:
            kept = [t for t in stars if _keep(t, product, cut, beta, flagged)]
            curves = []
            for family in families:
                exposure = pd.Series({t: summaries[t]["realizations"] for t in kept}, dtype=float)
                values = events[family]
                values = values[
                    (values["product"] == product) & values["tic_id"].isin(kept)
                ].rename(columns={"snr": "value"})
                curves.append(
                    rate_curve(values, exposure, GRID, int(FAR["bootstrap"]), int(FAR["seed"]))
                )
            adopted = np.maximum(curves[0]["rate"].to_numpy(), curves[1]["rate"].to_numpy())
            worse = np.where(curves[0]["rate"].to_numpy() >= curves[1]["rate"].to_numpy(), 0, 1)
            ok = np.flatnonzero(adopted <= target)
            row = {
                "product": product,
                "cut": "none" if cut is None else str(cut),
                "stars": len(kept),
                "removed": len(stars) - len(kept),
                "star_equivalents": float(curves[0]["star_equivalents"].iloc[0]),
            }
            for s in SHOW:
                row[f"rate@{s:g}"] = float(adopted[np.argmin(np.abs(GRID - s))])
            if ok.size:
                i = int(ok[0])
                c = curves[int(worse[i])].iloc[i]
                row.update(
                    {
                        "threshold": float(GRID[i]),
                        "rate": float(adopted[i]),
                        "poisson_95": f"{c['poisson_lo']:.4f}-{c['poisson_hi']:.4f}",
                        "boot_95": f"{c['boot_lo']:.4f}-{c['boot_hi']:.4f}",
                    }
                )
            rows.append(row)
    table = pd.DataFrame(rows)
    table.to_parquet(ROOT / "far_variability_cuts.parquet", index=False)
    pd.set_option("display.width", 250)
    print(f"per-product target {target:.5f} false events per star-equivalent")
    print(table.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
