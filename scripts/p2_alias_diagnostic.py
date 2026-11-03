"""Why the published Hawthorn alias is pruned: measured depths at its predicted epochs.

Usage: python scripts/p2_alias_diagnostic.py

For every recovered Hawthorn duo whose published alias (n nearest
(Tc2 - Tc1) / P_marg) is pruned, the predicted epochs of that alias inside
light-curve coverage are measured on the search-pass flux at the duo's
duration, as golge.search.aliases does. Each epoch's measured depth is
compared with the event depth - 3 sigma, once with sigma = sigma_w / sqrt(n)
(the current pruning rule) and once adding the red-noise term sigma_r(d) of
the detection statistic (Pont et al. 2006). Nothing in the pipeline changes.
"""

from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.consistency import check_outputs, summary_records
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.detrend.masks import build_masks
from golge.detrend.window import windows_by_duration
from golge.search.aliases import predicted_epochs
from golge.search.noise import red_noise, robust_sigma
from golge.search.pipeline import search_pass
from golge.search.single import box_statistics
from golge.search.stitch import load_star
from golge.search.veto import intervals_for

ROOT = campaign_dir("benchmark")
SEARCH_PASS = "search"  # noqa: S105 - a pass label, not a secret


def main() -> None:
    """Print, per missed case, the epochs that prune the published alias."""
    check_outputs(summary_records([ROOT / "search" / "observed"]), (ROOT.name, "search"))
    detrend_cfg, search_cfg = load_config("detrend"), load_config("search")
    alias_cfg = search_cfg["aliases"]
    results = pd.read_parquet(ROOT / "benchmark_results.parquet")
    missed = results[
        (results["source"] == "hawthorn2024")
        & (results["level"] == "configured")
        & (results["duo_recovered"] == True)  # noqa: E712
        & (results["published_alias_in_set"] != True)  # noqa: E712
    ]
    veto = pd.read_parquet(ROOT / "veto_intervals.parquet")
    selection = pd.read_parquet(ROOT / "selection.parquet").set_index("tic_id")
    rows = []
    for target in missed.to_dict("records"):
        tic = int(target["tic_id"])
        duos = pd.read_parquet(ROOT / "search" / "observed" / f"tic{tic}_duo_candidates.parquet")
        tol = float(search_cfg["benchmark"]["tc_tolerance_days"])
        duo = duos[
            (abs(duos["t0_btjd"] - target["tc1_btjd"]) <= tol)
            & (abs(duos["t0_2_btjd"] - target["tc2_btjd"]) <= tol)
        ].iloc[0]
        search = [m for m in duo["event_measurements"] if m["pass"] == SEARCH_PASS]
        duration = float(np.mean([m["duration_days"] for m in search]))
        depth = float(np.mean([m["depth"] for m in search]))
        lc = load_star(ROOT / "lightcurves", tic, search_cfg["stitch"]["priority"])
        ccds: Any = selection.loc[tic, "observed_ccds"]
        placements = [tuple(int(v) for v in c) for c in ccds]
        good = build_masks(
            lc, detrend_cfg["masks"], detrend_cfg["outliers"], intervals_for(veto, placements)
        ).good
        windows = windows_by_duration([duration], lc.product_by_sector(), detrend_cfg["window"])
        flux = search_pass(lc, good, windows)[0]
        finite = np.isfinite(flux)
        t, resid = lc.time[finite], flux[finite] - 1.0
        cadence = lc.cadence_s[finite] / 86400.0
        t1, t2 = float(duo["t0_btjd"]), float(duo["t0_2_btjd"])
        period = (t2 - t1) / int(target["published_alias_n"])
        epochs = predicted_epochs(t1, period, t.min() - period, t.max() + period)
        epochs = epochs[(abs(epochs - t1) > duration) & (abs(epochs - t2) > duration)]
        mean, count = box_statistics(t, resid, epochs, duration)
        index = np.clip(np.searchsorted(t, epochs), 0, t.size - 1)
        covered = count * cadence[index] / duration >= float(alias_cfg["prune_min_coverage"])
        sigma_w = robust_sigma(resid)
        sigma_r = red_noise(t, resid, duration, sigma_w)
        white = sigma_w / np.sqrt(np.maximum(count, 1))
        full = np.sqrt(white**2 + sigma_r**2)
        n_sigma = float(alias_cfg["prune_n_sigma"])
        measured = -mean
        prune_white = covered & (measured < depth - n_sigma * white)
        prune_full = covered & (measured < depth - n_sigma * full)
        rows.append(
            {
                "label": target["label"],
                "tic_id": tic,
                "alias_n": int(target["published_alias_n"]),
                "epochs_covered": int(covered.sum()),
                "pruning_epochs_white": int(prune_white.sum()),
                "pruning_epochs_with_red": int(prune_full.sum()),
                "survives_with_red": not bool(prune_full.any()),
                "event_depth_ppm": 1e6 * depth,
                "sigma_w_over_sqrt_n_ppm": 1e6 * float(np.median(white[covered]))
                if covered.any()
                else np.nan,
                "sigma_r_ppm": 1e6 * sigma_r,
                "min_measured_ppm": 1e6 * float(np.min(measured[covered]))
                if covered.any()
                else np.nan,
            }
        )
    frame = pd.DataFrame(rows)
    frame.to_parquet(ROOT / "alias_diagnostic.parquet", index=False)
    pd.set_option("display.width", 220)
    print(frame.round(1).to_string(index=False))
    print(
        f"\npublished alias would survive with red noise in the pruning sigma: "
        f"{int(frame['survives_with_red'].sum())} of {len(frame)}"
    )


if __name__ == "__main__":
    main()
