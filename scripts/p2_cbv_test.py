"""Test cotrending QLP SAP flux with SPOC cotrending basis vectors (CBVs).

Usage:
    python scripts/p2_cbv_test.py diagnostics TIC [TIC ...]
    python scripts/p2_cbv_test.py retention TIC [TIC ...]

CBV sources, per sector, camera and CCD:
- Sectors with TESS-SPOC FFI products (to Sector 85 at the time of writing):
  the official FFI CBVs at the FFI cadence,
  https://archive.stsci.edu/hlsps/tess-spoc/sNNNN/cbv/
  hlsp_tess-spoc_tess_phot_<cam>-<ccd>-sNNNN_tess_v1_cbv.fits.
- Later sectors: the SPOC 2-min target CBVs, URL taken verbatim from the
  official script https://archive.stsci.edu/missions/tess/download_scripts/
  sector/tesscurl_sector_<s>_cbv.sh, linearly interpolated to the QLP times.

Fit: the first ``N_VECTORS`` single-scale vectors and a constant, ordinary
least squares on the cleaned cadences of one sector, iterated three times with
4-sigma clipping; the fitted model is divided out. This is a plain fit, not
the Bayesian (MAP) fit of SPOC PDC, and it is a test, not pipeline code.

``diagnostics`` reports per star robust scatter and the beta metric of
scripts/p2_variability.py before and after, and the cross-star correlation of
6 h binned residuals. ``retention`` injects labelled-synthetic box transits
into the SAP flux before the CBV fit and reports the retained depth after the
fit and the search-pass detrend, with the transit included in the CBV fit
(search pass) and excluded from it (masked pass, width_factor * duration).
"""

import sys
from typing import Any

import numpy as np
import pandas as pd
from astropy.io import fits

from golge.config import load_config
from golge.data.cache import fetch_url
from golge.detrend.benchmark import transit_model
from golge.detrend.biweight import detrend
from golge.detrend.window import k_for, window_days
from golge.net import RetryPolicy, get
from golge.search.stitch import StarLightCurve, load_star

sys.path.insert(0, "scripts")
import p2_variability as var

N_VECTORS = 8
CLIP_SIGMA = 4.0
FFI_CBV = (
    "https://archive.stsci.edu/hlsps/tess-spoc/s{s:04d}/cbv/"
    "hlsp_tess-spoc_tess_phot_{cam}-{ccd}-s{s:04d}_tess_v1_cbv.fits"
)
TWO_MIN_SCRIPT = (
    "https://archive.stsci.edu/missions/tess/download_scripts/sector/tesscurl_sector_{s}_cbv.sh"
)
LAST_FFI_CBV_SECTOR = 85
HTTP = load_config("runtime")["http"]
RETRY = RetryPolicy.from_config(HTTP)


def _placement(sel: pd.DataFrame, tic: int) -> dict[int, tuple[int, int]]:
    ccds: Any = sel.loc[tic, "observed_ccds"]
    return {int(c[0]): (int(c[1]), int(c[2])) for c in ccds}


def cbv_vectors(sector: int, camera: int, ccd: int) -> tuple[np.ndarray, np.ndarray, str]:
    """Return CBV times, vectors (n_times, N_VECTORS) and the source label."""
    if sector <= LAST_FFI_CBV_SECTOR:
        url = FFI_CBV.format(s=sector, cam=camera, ccd=ccd)
        label = "ffi"
    else:
        script = get(
            TWO_MIN_SCRIPT.format(s=sector), timeout_s=float(HTTP["timeout_s"]), retry=RETRY
        ).decode()
        key = f"-{camera}-{ccd}-"
        line = next(x for x in script.splitlines() if key in x and "cbv.fits" in x)
        url = next(w for w in line.split() if w.startswith("https://"))
        label = "2min"
    path = fetch_url("tess-spoc-cbv" if label == "ffi" else "spoc-cbv-2min", url).path
    with fits.open(path) as hdul:
        hdu = next(h for h in hdul if "single" in h.name.lower() or h.name == "CBV.SINGLE")
        data = hdu.data
        time = np.asarray(data["TIME"], dtype=float)
        gap = np.asarray(data["GAP"], dtype=bool) if "GAP" in data.columns.names else None
        vectors = np.column_stack(
            [np.asarray(data[f"VECTOR_{i}"], dtype=float) for i in range(1, N_VECTORS + 1)]
        )
    keep = np.isfinite(time) & np.all(np.isfinite(vectors), axis=1)
    if gap is not None:
        keep &= ~gap
    return time[keep], vectors[keep], label


def fit_cbvs(
    time: np.ndarray,
    flux: np.ndarray,
    use: np.ndarray,
    cbv: tuple[np.ndarray, np.ndarray],
) -> np.ndarray:
    """Return the fitted multiplicative model at every cadence (NaN outside CBV times)."""
    cbv_time, vectors = cbv
    inside = (time >= cbv_time.min()) & (time <= cbv_time.max())
    design = np.column_stack(
        [np.ones(time.size)] + [np.interp(time, cbv_time, v) for v in vectors.T]
    )
    fit = use & inside & np.isfinite(flux)
    coef = np.zeros(design.shape[1])
    for _ in range(3):
        coef, *_ = np.linalg.lstsq(design[fit], flux[fit], rcond=None)
        resid = flux - design @ coef
        sigma = 1.4826 * np.median(np.abs(resid[fit] - np.median(resid[fit])))
        fit &= np.abs(resid) < CLIP_SIGMA * sigma
    model = design @ coef
    model[~inside] = np.nan
    return np.asarray(model / np.nanmedian(model[fit]), dtype=float)


def corrected(tic: int, lc: StarLightCurve, good: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Return CBV-corrected flux for the star's QLP sectors and the CBV source per sector."""
    sel = var._selected()  # noqa: SLF001
    placement = _placement(sel, tic)
    out = lc.flux.copy()
    labels = []
    for sector in np.unique(lc.sector[lc.product == "QLP"]):
        m = lc.sector == sector
        camera, ccd = placement[int(sector)]
        cbv_time, vectors, label = cbv_vectors(int(sector), camera, ccd)
        model = fit_cbvs(lc.time[m], lc.flux[m], good[m], (cbv_time, vectors))
        out[m] = lc.flux[m] / model
        labels.append(f"{sector}:{label}")
    return out, labels


def _with_flux(lc: StarLightCurve, flux: np.ndarray) -> StarLightCurve:
    return lc.with_flux(flux, synthetic=lc.synthetic)


def _stats(tic: int, lc: StarLightCurve, good: np.ndarray) -> dict[str, float]:
    resid = var._residuals(tic, lc, good)  # noqa: SLF001
    ok = good & np.isfinite(resid) & (lc.product == "QLP")
    sigma = 1.4826 * np.median(np.abs(resid[ok] - np.median(resid[ok])))
    betas: list[float] = []
    for sector in np.unique(lc.sector[ok]):
        m = ok & (lc.sector == sector)
        betas.extend(var._beta(lc.time[m], resid[m], h) for h in var.HOURS)  # noqa: SLF001
    return {"robust_sigma_ppm": 1e6 * float(sigma), "beta_6_12h": float(np.nanmedian(betas))}


def diagnostics(tics: list[int]) -> None:
    """Print scatter and beta before and after, and the 6 h cross-star correlation."""
    sel = var._selected()  # noqa: SLF001
    priority = load_config("search")["stitch"]["priority"]
    rows: list[dict[str, Any]] = []
    series: dict[str, dict[int, pd.Series]] = {"before": {}, "after": {}}
    for tic in tics:
        lc = load_star(var.ROOT / "lightcurves", tic, priority)
        good = var._cleaned(lc, sel.loc[tic, "observed_ccds"])  # noqa: SLF001
        flux, labels = corrected(tic, lc, good)
        after = _with_flux(lc, flux)
        ok_after = good & np.isfinite(flux)
        for label, curve, mask in (("before", lc, good), ("after", after, ok_after)):
            rows.append({"tic_id": tic, "state": label, **_stats(tic, curve, mask)})
            resid = var._residuals(tic, curve, mask)  # noqa: SLF001
            keep = mask & np.isfinite(resid) & (curve.product == "QLP")
            series[label][tic] = pd.Series(resid[keep], index=np.round(curve.time[keep], 4))
        rows[-1]["cbv_sources"] = ",".join(labels)
    pd.set_option("display.width", 220)
    table = pd.DataFrame(rows)
    table.to_parquet(var.ROOT / "cbv_test_diagnostics.parquet", index=False)
    print(table.round(3).to_string(index=False))
    for label, data in series.items():
        frame = pd.DataFrame(data).dropna()
        binned = frame.groupby(frame.index // 0.25).mean()
        corr = binned.corr().to_numpy()
        off = corr[~np.eye(corr.shape[0], dtype=bool)]
        print(
            f"\n6 h-binned cross-star correlation, {label}: median |r| {np.median(np.abs(off)):.2f}"
        )
        print(binned.corr().round(2).to_string())


def retention(tics: list[int]) -> None:
    """Print retained depth after the CBV fit and search-pass detrend, per duration."""
    sel = var._selected()  # noqa: SLF001
    cfg = load_config("detrend")
    priority = load_config("search")["stitch"]["priority"]
    rng = np.random.default_rng(20261103)
    depth = float(cfg["benchmark"]["injected_depth"])
    width = float(cfg["masked"]["width_factor"])
    k = k_for("QLP", cfg["window"]["k"])
    rows = []
    for tic in tics:
        lc = load_star(var.ROOT / "lightcurves", tic, priority)
        good = var._cleaned(lc, sel.loc[tic, "observed_ccds"])  # noqa: SLF001
        placement = _placement(sel, tic)
        qlp = np.unique(lc.sector[lc.product == "QLP"])
        for sector in (int(qlp[0]), int(qlp[-1])):
            m = (lc.sector == sector) & good
            t, f = lc.time[m], lc.flux[m]
            sec = lc.sector[m]
            ones = np.ones(t.size, dtype=bool)
            cbv = cbv_vectors(sector, *placement[sector])[:2]
            base_model = fit_cbvs(t, f, ones, cbv)
            for hours in (2.0, 6.0, 12.0, 20.0, 30.0, 40.0):
                d = hours / 24.0
                window = window_days(
                    d, k, float(cfg["window"]["floor_days"]), float(cfg["window"]["cap_days"])
                )
                for _ in range(3):
                    t0 = float(rng.uniform(t.min() + width * d, t.max() - width * d))
                    model = transit_model(t, t0, d, depth)
                    inside = np.abs(t - t0) < d / 2
                    if inside.sum() < 3:  # noqa: PLR2004
                        continue
                    deficit = float(np.mean(1 - model[inside]))
                    injected = f * model
                    exclude = np.abs(t - t0) < 0.5 * width * d
                    for label, use in (("search", ones), ("masked", ~exclude)):
                        cbv_model = fit_cbvs(t, injected, use, cbv)
                        base = detrend(t, f / base_model, ones, sec, window)
                        with_signal = detrend(
                            t,
                            injected / cbv_model,
                            ones,
                            sec,
                            window,
                            exclude=exclude if label == "masked" else None,
                        )
                        if label == "masked":
                            base = detrend(t, f / base_model, ones, sec, window, exclude=exclude)
                        kept = float(np.nanmean(base[inside] - with_signal[inside])) / deficit
                        rows.append(
                            {
                                "tic_id": tic,
                                "sector": sector,
                                "cbv": "ffi" if sector <= LAST_FFI_CBV_SECTOR else "2min",
                                "pass": label,
                                "duration_hours": hours,
                                "retained": kept,
                                "synthetic": True,
                            }
                        )
    frame = pd.DataFrame(rows)
    frame.to_parquet(var.ROOT / "cbv_test_retention.parquet", index=False)
    table = frame.pivot_table(
        index=["cbv", "pass"], columns="duration_hours", values="retained", aggfunc="median"
    )
    print(table.round(3).to_string())


def main() -> None:
    """Dispatch the requested test."""
    command, tics = sys.argv[1], [int(a) for a in sys.argv[2:]]
    {"diagnostics": diagnostics, "retention": retention}[command](tics)


if __name__ == "__main__":
    main()
