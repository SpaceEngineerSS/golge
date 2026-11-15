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

from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.linalg import subspace_angles

from golge.config import load_config
from golge.cotrend.basis import beta, fit, median_cross_correlation, pca, residual_matrix, sysrem
from golge.data.readers import FileProvenance, read_qlp
from golge.data.schema import Segment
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

    def files() -> Iterator[tuple[str, Segment, np.ndarray, np.ndarray]]:
        for path in paths:
            segment = read_qlp(FileProvenance(Path(path), "", "", datetime.now(UTC)))
            with fits.open(path, memmap=False) as hdul:
                raw_time = np.asarray(hdul[1].data["TIME"], dtype=float)
                cadence = np.asarray(hdul[1].data["CADENCENO"], dtype=np.int64)
            yield str(path), segment, raw_time, cadence

    return stack_ccd_sector(files())


def load_compact_ccd_sector(cadences: Path, files: Path) -> tuple[np.ndarray, np.ndarray]:
    """Return what ``load_ccd_sector`` returns, from a compact CCD-sector (ADR 0006)."""
    from golge.data.compact import read_ccd_sector  # noqa: PLC0415

    def items() -> Iterator[tuple[str, Segment, np.ndarray, np.ndarray]]:
        for item in read_ccd_sector(cadences, files):
            raw_time = np.asarray(item.data["TIME"], dtype=float)
            cadence = np.asarray(item.data["CADENCENO"], dtype=np.int64)
            yield item.provenance.path.name, item.segment(), raw_time, cadence

    return stack_ccd_sector(items())


def stack_ccd_sector(
    items: Iterable[tuple[str, Segment, np.ndarray, np.ndarray]],
) -> tuple[np.ndarray, np.ndarray]:
    """Align (name, segment, raw TIME, CADENCENO) items by cadence number (``load_ccd_sector``)."""
    bad = int(load_config("detrend")["masks"]["bad_bits"]["QLP"])
    fluxes, times = [], []
    for path, segment, raw_time, raw_cadence in items:
        cadence = raw_cadence[np.isfinite(raw_time)]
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
    top = float(cfg["max_rung_fraction"]) * build.shape[0]
    for n in cfg["ladder"]:
        if int(n) >= build.shape[0] or int(n) > top:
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


def _split(paths: Sequence[str], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Load a CCD-sector and split it into build and held-out stars (seeded)."""
    time, flux = load_ccd_sector(paths)
    rng = np.random.default_rng(int(cfg["seed"]))
    order = rng.permutation(flux.shape[0])
    n_held = min(int(cfg["held_out"]), flux.shape[0] // 3)
    held_flux, build_flux = flux[order[:n_held]], flux[order[n_held:]]
    return {
        "time": time,
        "held_flux": held_flux,
        "build": residual_matrix(list(build_flux)),
        "held": residual_matrix(list(held_flux)),
        "n_held": n_held,
    }


def _choose_method(curve: pd.DataFrame, chosen: Mapping[str, int], cfg: Mapping[str, Any]) -> str:
    method = str(cfg["ladder_method"])
    if method != "auto":
        return method
    at_k = {
        m: float(curve[(curve["method"] == m) & (curve["k"] == k)]["held_out_correlation"].iloc[0])
        for m, k in chosen.items()
    }
    return min(at_k, key=lambda m: at_k[m])


def study_ccd_sector(
    paths: Sequence[str], cfg: Mapping[str, Any], part: str = "all"
) -> dict[str, Any]:
    """Run the stage 1 study (or one part of it) for one CCD-sector; return its tables.

    ``part``: "all"; "retention" (components, method choice and retention
    test); or "ladder" (the minimum-N subsampling, after "retention" has
    chosen method and k: they are recomputed here identically). Every part
    draws from its own seeded generator, so the results do not depend on the
    order in which the parts run.
    """
    data = _split(paths, cfg)
    time, build, held = data["time"], data["build"], data["held"]
    curve, chosen = components(time, build, held, cfg)
    method = _choose_method(curve, chosen, cfg)
    out: dict[str, Any] = {
        "components": curve,
        "chosen": chosen,
        "method": method,
        "n_build": build.shape[0],
        "n_held": data["n_held"],
    }
    if part in ("all", "ladder"):
        out["ladder"] = ladder(time, build, held, (method, chosen[method]), cfg)
    if part in ("all", "retention"):
        out["retention"] = retention(time, build, data["held_flux"], (method, chosen[method]), cfg)
    return out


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


def _retention_loss(kept: pd.DataFrame) -> float | None:
    if not len(kept):
        return None
    medians = kept.pivot_table(
        index="duration_hours", columns="arm", values="retained", aggfunc="median"
    )
    return float((medians["none"] - medians["unmasked"]).max())


def study_config(stage: str = "1") -> dict[str, Any]:
    """Return ``[study]``, with the ladder of ``[stage1b]`` for the extended study ("b")."""
    cotrend = load_config("cotrend")
    cfg = dict(cotrend["study"])
    if stage == "b":
        cfg["ladder"] = list(cotrend["stage1b"]["ladder"])
    elif stage != "1":
        msg = f"unknown study stage {stage!r}"
        raise ValueError(msg)
    return cfg


def study_job(job: Mapping[str, Any]) -> dict[str, Any]:
    """Run the study (or one part, ``job["part"]``) of one CCD-sector; write its tables.

    The summary ``ccd<id>_summary.json`` is written by the part that
    completes the CCD-sector ("all", or "ladder" after "retention");
    "retention" writes ``ccd<id>_retention_summary.json``.
    """
    import json  # noqa: PLC0415

    cfg = study_config(str(job.get("stage", "1")))
    part = str(job.get("part", "all"))
    result = study_ccd_sector(job["paths"], cfg, part)
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    key = {"sector": job["sector"], "camera": job["camera"], "ccd": job["ccd"]}
    for name in ("components", "ladder", "retention"):
        if name in result:
            result[name].assign(**key).to_parquet(
                out / f"ccd{job['tic_id']}_{name}.parquet", index=False
            )
    summary: dict[str, Any] = {
        **key,
        "tic_id": job["tic_id"],
        "config_hash": job["config_hash"],
        "run_id": job.get("run_id"),
        "part": part,
        "n_build": result["n_build"],
        "n_held": result["n_held"],
        "k_chosen": result["chosen"],
        "method": result["method"],
    }
    if part == "retention":
        summary["max_retention_loss"] = _retention_loss(result["retention"])
        name = f"ccd{job['tic_id']}_retention_summary.json"
    else:
        kept_path = out / f"ccd{job['tic_id']}_retention.parquet"
        kept = result.get("retention")
        if kept is None:
            kept = pd.read_parquet(kept_path) if kept_path.is_file() else pd.DataFrame()
        summary["minimum_stars"] = minimum_stars(result["ladder"], cfg)
        summary["max_retention_loss"] = _retention_loss(kept)
        name = f"ccd{job['tic_id']}_summary.json"
    (out / name).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
