"""Stage 1 cotrending study per CCD-sector: components, minimum stars, depth retention.

For one sector, camera and CCD of the cotrending sample:

- the stars are split at random into a build set and a held-out set;
- ``components``: for each method (SysRem, PCA) and k = 0..k_max, the median
  held-out rank cross-correlation after correction; k is the smallest value
  after which one more component lowers it by less than ``stop_fraction``;
- ``ladder``: bases from N random build stars (``draws`` per N) against the
  full build basis: the largest principal angle, and the held-out median
  cross-correlation and beta;
- ``retention``: labelled-synthetic transits injected into held-out stars,
  then (none) search-pass detrend only, (unmasked) cotrend and detrend, or
  (masked) cotrend with the transit excluded from the fit and detrend; the
  retained depth against the injected mean deficit.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.linalg import subspace_angles

from golge.config import load_config
from golge.cotrend.basis import beta, fit, median_cross_correlation, pca, residual_matrix, sysrem
from golge.data.readers import FileProvenance, read_qlp
from golge.detrend.benchmark import transit_model
from golge.detrend.biweight import detrend
from golge.detrend.window import k_for, window_days

BUILDERS = {"sysrem": sysrem, "pca": pca}
HOURS = (6.0, 9.0, 12.0)


def load_ccd_sector(paths: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    """Return the common time grid and the flux matrix (NaN where masked) of the stars.

    Stars are aligned by QLP cadence number (``CADENCENO``), not by time:
    barycentric times of one cadence differ between stars of a CCD by seconds
    (2-12 s measured on Sectors 9 and 61, 2026-11-04). The grid time of a
    cadence is the median of the stars' times.
    """
    from datetime import UTC, datetime  # noqa: PLC0415

    from astropy.io import fits  # noqa: PLC0415

    bad = int(load_config("detrend")["masks"]["bad_bits"]["QLP"])
    fluxes, times = [], []
    for path in paths:
        segment = read_qlp(FileProvenance(Path(path), "", "", datetime.now(UTC)))
        with fits.open(path, memmap=False) as hdul:
            raw_time = np.asarray(hdul[1].data["TIME"], dtype=float)
            cadence = np.asarray(hdul[1].data["CADENCENO"], dtype=np.int64)
        cadence = cadence[np.isfinite(raw_time)]
        if cadence.size != segment.time_btjd.size:
            msg = f"{path}: {cadence.size} cadence numbers for {segment.time_btjd.size} times"
            raise ValueError(msg)
        good = ((segment.quality & bad) == 0) & np.isfinite(segment.flux_norm)
        fluxes.append(pd.Series(np.where(good, segment.flux_norm, np.nan), index=cadence))
        times.append(pd.Series(segment.time_btjd, index=cadence))
    flux = pd.concat(fluxes, axis=1).sort_index()
    flux = flux[~flux.index.duplicated()]
    stacked = pd.concat(times, axis=1).sort_index()
    grid = stacked[~stacked.index.duplicated()].median(axis=1)
    return grid.to_numpy(dtype=float), flux.to_numpy(dtype=float).T


def _corrected(
    basis: np.ndarray, rows: np.ndarray, exclude: np.ndarray | None = None
) -> np.ndarray:
    return np.vstack([row - fit(basis, row, exclude) for row in rows])


def components(
    time: np.ndarray, build: np.ndarray, held: np.ndarray, cfg: Mapping[str, Any]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Return held-out cross-correlation against k per method, and the k chosen."""
    rows, chosen = [], {}
    for method, builder in BUILDERS.items():
        curve = []
        for k in range(int(cfg["k_max"]) + 1):
            basis = builder(build, k) if k else np.zeros((0, build.shape[1]))
            value = median_cross_correlation(
                time, _corrected(basis, held), float(cfg["bin_hours"]), int(cfg["pairs"]), 1
            )
            curve.append(value)
            rows.append({"method": method, "k": k, "held_out_correlation": value})
        # The curve need not fall monotonically (removing one of two shared
        # trends can raise the correlation), so k is the smallest value within
        # stop_fraction of the best over 0..k_max, not the first small gain.
        values = np.asarray(curve, dtype=float)
        best = float(np.nanmin(values))
        within = np.flatnonzero(values <= best * (1 + float(cfg["stop_fraction"])))
        chosen[method] = max(int(within[0]) if within.size else int(cfg["k_max"]), 1)
    return pd.DataFrame(rows), chosen


def ladder(
    time: np.ndarray,
    build: np.ndarray,
    held: np.ndarray,
    method_k: tuple[str, int],
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return basis stability and held-out quality against the number of build stars."""
    method, k = method_k
    builder = BUILDERS[method]
    full = builder(build, k)
    defined = np.all(np.isfinite(full), axis=0)
    rng = np.random.default_rng(int(cfg["seed"]))
    rows = []
    reference = _corrected(full, held)
    rows.append(
        {
            "n_stars": build.shape[0],
            "draw": -1,
            "max_angle_deg": 0.0,
            "held_out_correlation": median_cross_correlation(
                time, reference, float(cfg["bin_hours"]), int(cfg["pairs"]), 0
            ),
            "held_out_beta": float(np.nanmedian([beta(time, r, HOURS) for r in reference])),
        }
    )
    for n in cfg["ladder"]:
        if int(n) >= build.shape[0]:
            continue
        for draw in range(int(cfg["draws"])):
            pick = rng.choice(build.shape[0], int(n), replace=False)
            basis = builder(build[pick], k)
            both = defined & np.all(np.isfinite(basis), axis=0)
            angle = (
                float(np.degrees(np.max(subspace_angles(full[:, both].T, basis[:, both].T))))
                if both.sum() > k
                else float("nan")
            )
            corrected = _corrected(basis, held)
            rows.append(
                {
                    "n_stars": int(n),
                    "draw": draw,
                    "max_angle_deg": angle,
                    "held_out_correlation": median_cross_correlation(
                        time, corrected, float(cfg["bin_hours"]), int(cfg["pairs"]), draw
                    ),
                    "held_out_beta": float(np.nanmedian([beta(time, r, HOURS) for r in corrected])),
                }
            )
    return pd.DataFrame(rows)


def retention(
    time: np.ndarray,
    build: np.ndarray,
    held_flux: np.ndarray,
    method_k: tuple[str, int],
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return retained depth per duration for the three arms (labelled synthetic)."""
    method, k = method_k
    basis = BUILDERS[method](build, k)
    window_cfg = load_config("detrend")["window"]
    width = float(load_config("detrend")["masked"]["width_factor"])
    depth = float(cfg["injected_depth"])
    rng = np.random.default_rng(int(cfg["seed"]) + 1)
    sector = np.zeros(time.size, dtype=int)
    rows = []
    for flux in held_flux[: int(cfg["retention_stars"])]:
        usable = np.isfinite(flux)
        if usable.sum() < 1000:  # noqa: PLR2004
            continue
        for hours in cfg["retention_hours"]:
            d = float(hours) / 24.0
            win = window_days(
                d,
                k_for("QLP", window_cfg["k"]),
                float(window_cfg["floor_days"]),
                float(window_cfg["cap_days"]),
            )
            t_use = time[usable]
            t0 = float(rng.uniform(t_use.min() + width * d, t_use.max() - width * d))
            model = transit_model(time, t0, d, depth)
            inside = usable & (np.abs(time - t0) < d / 2)
            if inside.sum() < 3:  # noqa: PLR2004
                continue
            deficit = float(np.mean(1 - model[inside]))
            exclude = np.abs(time - t0) < 0.5 * width * d
            results = {}
            for label, injected in (("base", flux), ("signal", flux * model)):
                r = residual_matrix([injected])[0]
                for arm, mask in (("none", None), ("unmasked", None), ("masked", exclude)):
                    corrected = r if arm == "none" else r - fit(basis, r, mask)
                    good = np.isfinite(corrected)
                    flat = detrend(
                        time,
                        1 + np.where(good, corrected, 0.0),
                        good,
                        sector,
                        win,
                        exclude=exclude if arm == "masked" else None,
                    )
                    results[(label, arm)] = flat
            for arm in ("none", "unmasked", "masked"):
                kept = (
                    float(
                        np.nanmean(
                            results[("base", arm)][inside] - results[("signal", arm)][inside]
                        )
                    )
                    / deficit
                )
                rows.append(
                    {
                        "arm": arm,
                        "duration_hours": float(hours),
                        "retained": kept,
                        "synthetic": True,
                    }
                )
    return pd.DataFrame(rows)


def study_ccd_sector(paths: Sequence[str], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Run the whole stage 1 study for one CCD-sector and return its tables."""
    time, flux = load_ccd_sector(paths)
    rng = np.random.default_rng(int(cfg["seed"]))
    order = rng.permutation(flux.shape[0])
    n_held = min(int(cfg["held_out"]), flux.shape[0] // 3)
    held_flux, build_flux = flux[order[:n_held]], flux[order[n_held:]]
    build, held = residual_matrix(list(build_flux)), residual_matrix(list(held_flux))
    curve, chosen = components(time, build, held, cfg)
    method = str(cfg["ladder_method"])
    if method == "auto":
        at_k = {
            m: float(
                curve[(curve["method"] == m) & (curve["k"] == k)]["held_out_correlation"].iloc[0]
            )
            for m, k in chosen.items()
        }
        method = min(at_k, key=lambda m: at_k[m])
    steps = ladder(time, build, held, (method, chosen[method]), cfg)
    kept = retention(time, build, held_flux, (method, chosen[method]), cfg)
    return {
        "components": curve,
        "chosen": chosen,
        "ladder": steps,
        "method": method,
        "retention": kept,
        "n_build": build.shape[0],
        "n_held": n_held,
    }


def sample_paths(sample: pd.DataFrame) -> dict[tuple[int, int, int], list[str]]:
    """Return the cached file paths of the sample per (sector, camera, ccd)."""
    out: dict[tuple[int, int, int], list[str]] = {}
    for key, group in sample.dropna(subset=["path"]).groupby(["sector", "camera", "ccd"]):
        sector, camera, ccd = (int(v) for v in np.atleast_1d(np.asarray(key)))
        out[(sector, camera, ccd)] = [str(p) for p in group["path"]]
    return out


def minimum_stars(steps: pd.DataFrame, cfg: Mapping[str, Any]) -> int | None:
    """Return the smallest N within tolerance of the full build basis, or None."""
    reference = steps[steps["draw"] == -1].iloc[0]
    medians = (
        steps[steps["draw"] >= 0]
        .groupby("n_stars")[["held_out_correlation", "held_out_beta"]]
        .median()
    )
    for n, row in medians.sort_index().iterrows():
        corr_ok = row["held_out_correlation"] <= reference["held_out_correlation"] + float(
            cfg["correlation_tolerance"]
        )
        beta_ok = row["held_out_beta"] <= reference["held_out_beta"] * (
            1 + float(cfg["beta_tolerance"])
        )
        if corr_ok and beta_ok:
            return int(str(n))
    return None


def study_job(job: Mapping[str, Any]) -> dict[str, Any]:
    """Run the study of one CCD-sector and write its tables (a run_jobs worker)."""
    cfg = load_config("cotrend")["study"]
    result = study_ccd_sector(job["paths"], cfg)
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    key = {"sector": job["sector"], "camera": job["camera"], "ccd": job["ccd"]}
    for name in ("components", "ladder", "retention"):
        result[name].assign(**key).to_parquet(
            out / f"ccd{job['tic_id']}_{name}.parquet", index=False
        )
    loss = None
    kept = result["retention"]
    if len(kept):
        medians = kept.pivot_table(
            index="duration_hours", columns="arm", values="retained", aggfunc="median"
        )
        loss = float((medians["none"] - medians["unmasked"]).max())
    summary = {
        **key,
        "tic_id": job["tic_id"],
        "config_hash": job["config_hash"],
        "run_id": job.get("run_id"),
        "n_build": result["n_build"],
        "n_held": result["n_held"],
        "k_chosen": result["chosen"],
        "method": result["method"],
        "minimum_stars": minimum_stars(result["ladder"], cfg),
        "max_retention_loss": loss,
    }
    import json  # noqa: PLC0415

    (out / f"ccd{job['tic_id']}_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary
