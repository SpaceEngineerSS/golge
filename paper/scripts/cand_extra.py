"""Checks of TIC 28245562 added after the follow-up run: ``paper/cand_extra.json``.

Run by hand (it queries the Gaia archive and reads the TESS PRF models); its
output is committed and read by numbers_table.py.

- Gaia DR3: the astrometric and radial-velocity columns of the target and the
  neighbour (gaia_source), and whether either is in a table of non-single-star
  solutions. The radial velocity is variable by the criterion of Katz et al.
  (2023, A&A 674, A5, Sect. 6): rv_chisq_pvalue <= 0.01,
  rv_renormalised_gof > 4 and rv_nb_transits >= 10.
- The companion mass the radial velocities imply: K at least half the robust
  peak-to-peak amplitude, a circular orbit, sin i = 1 (the companion eclipses)
  and the TIC mass of the target; the mass function solved for the companion's
  mass at the edges of the period bands of the follow-up.
- PRF: the chi-square of the out-of-event minus in-event image fitted with the
  target alone and with the neighbour alone (each with a constant background),
  weighted as in the paper (twice the out-of-event variance of the mean), from
  the follow-up run's TESScut cube, the stars of its prf.csv and its fitted
  shift.
"""

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy import constants as const
from astropy.io import fits
from scipy.optimize import brentq

import paperlib
from golge.catalog.gaia import gaia_from_config
from golge.catalog.tap import run_query
from golge.config import load_config
from golge.followup import prf
from golge.vetting import pixels

sys.path.insert(0, str(paperlib.ROOTS["repo"]() / "scripts"))
import p3_followup
import p3_vetting

OUT = paperlib.ROOTS["repo"]() / "paper" / "cand_extra.json"
COLUMNS = (
    "source_id, ruwe, astrometric_excess_noise, astrometric_excess_noise_sig, "
    "ipd_frac_multi_peak, ipd_gof_harmonic_amplitude, non_single_star, parallax, "
    "parallax_error, phot_g_mean_mag, bp_rp, teff_gspphot, logg_gspphot, "
    "distance_gspphot, radial_velocity, radial_velocity_error, rv_nb_transits, "
    "rv_chisq_pvalue, rv_renormalised_gof, rv_amplitude_robust, rv_time_duration, "
    "rv_expected_sig_to_noise, rv_template_teff, grvs_mag"
)
NSS = ("nss_two_body_orbit", "nss_acceleration_astro", "nss_non_linear_spectro", "nss_vim_fl")
BANDS = (30.0, 100.0, 300.0, 1000.0)


def gaia(ids: list[int]) -> dict[str, object]:
    """Return the Gaia DR3 rows of ``ids`` and their non-single-star entries."""
    url = gaia_from_config().tap_url
    where = ", ".join(str(i) for i in ids)
    main = f"SELECT {COLUMNS} FROM gaiadr3.gaia_source WHERE source_id IN ({where})"  # noqa: S608 - numbers only
    rows = run_query(url, main).to_pandas()
    nss = {}
    for table in NSS:
        adql = f"SELECT source_id FROM gaiadr3.{table} WHERE source_id IN ({where})"  # noqa: S608
        nss[table] = [int(x) for x in run_query(url, adql).to_pandas()["source_id"]]
    return {
        "tap_url": url,
        "query": main,
        "sources": {
            str(int(r["source_id"])): {
                k: (None if pd.isna(v) else (v if isinstance(v, str) else float(v)))
                for k, v in r.items()
                if k != "source_id"
            }
            for r in rows.to_dict("records")
        },
        "nss_entries": nss,
    }


def companion_mass(k_kms: float, period_days: float, primary_msun: float) -> float:
    """Return the companion mass (solar) for semi-amplitude K, a circular orbit and sin i = 1."""
    f = (period_days * 86400.0) * (k_kms * 1e3) ** 3 / (2 * math.pi * const.G.value)
    f_sun = f / const.M_sun.value
    return float(brentq(lambda m: m**3 / (primary_msun + m) ** 2 - f_sun, 1e-6, 100.0))


def prf_chi2(f: dict[str, Any]) -> dict[str, float]:
    """Return the chi-square of the difference image fitted by the target or the neighbour alone."""
    run = paperlib.followup_file("prf.csv").path.parent
    stars = pd.read_csv(run / "prf.csv")
    f4 = f["F4"]
    cube_path = paperlib.Source("tike", f"cache/tesscut/{Path(str(f4['cutout'])).name}").path
    with fits.open(cube_path) as hdul:
        table, header = hdul[1].data, hdul[1].header
        flux = np.asarray(table["FLUX"], dtype=float)
        times = np.asarray(table["TIME"], dtype=float)
        quality = np.asarray(table["QUALITY"])
        origin = (int(header.get("1CRV4P", 0)), int(header.get("2CRV4P", 0)))
    good = (quality == 0) & np.isfinite(times) & np.isfinite(flux).any(axis=(1, 2))
    cube = p3_vetting.remove_background(flux)
    cfg_all = load_config("exploratory")
    cfg_v, cfg = cfg_all["vetting"], cfg_all["followup"]
    fit = f["fit"]
    event = f["event"]
    t0 = float(fit["percentiles"]["t0"][1])
    t14 = float(event["t14_window_days"])
    failures: dict[str, str] = {}
    models = p3_followup.prf_models(int(f4["camera"]), int(f4["ccd"]), failures)
    cols, rows = stars["col"].to_numpy(dtype=float), stars["row"].to_numpy(dtype=float)
    model = prf.interpolate(models, origin[1] + rows[0], origin[0] + cols[0])
    inside, outside = pixels.event_masks(times, good, t0, t14, cfg_v)
    out_image = np.nanmean(cube[outside], axis=0)
    in_image = np.nanmean(cube[inside], axis=0)
    weight = 1.0 / (np.nanvar(cube[outside], axis=0, ddof=1) / max(int(outside.sum()), 1))
    shape = out_image.shape
    mask = prf.central_mask(shape, (cols[0], rows[0]), int(cfg["prf_fit_px"]))
    shift = [float(x) for x in f4["shift_px"]]
    rendered = [
        prf.render(model, shape, c + shift[0], r + shift[1])
        for c, r in zip(cols, rows, strict=True)
    ]
    check = prf.fit_fluxes(out_image, weight, rendered, mask).fluxes
    if not np.allclose(check, stars["flux_out"].to_numpy(dtype=float), rtol=1e-6):
        msg = "the PRF fit made again does not give the run's fluxes"
        raise SystemExit(msg)
    diff = out_image - in_image
    half = weight / 2.0
    use = mask & np.isfinite(diff) & np.isfinite(half) & (half > 0)

    def chi2(index: list[int]) -> float:
        design = np.column_stack([*(rendered[i][use] for i in index), np.ones(int(use.sum()))])
        root = np.sqrt(half[use])
        coef, *_ = np.linalg.lstsq(design * root[:, None], diff[use] * root, rcond=None)
        resid = (diff[use] - design @ coef) * root
        return float(resid @ resid)

    target, neighbour = chi2([0]), chi2([1])
    return {
        "pixels": int(use.sum()),
        "chi2_target_only": target,
        "chi2_neighbour_only": neighbour,
        "chi2_background_only": chi2([]),
        "delta_chi2_neighbour_minus_target": neighbour - target,
        "stars_with_negative_flux": int((stars["flux_out"] < 0).sum()),
    }


def main() -> None:
    """Write paper/cand_extra.json."""
    src = paperlib.followup_file("followup.json")
    f = json.loads(src.path.read_text(encoding="utf-8"))
    ids = [int(f["gaia_dr3_target"]), int(f["gaia_dr3_neighbour"])]
    found = gaia(ids)
    target = found["sources"][str(ids[0])]  # type: ignore[index]
    tic = pd.read_parquet(paperlib.campaign_file(18, "tic_params.parquet").path)
    primary = float(tic.loc[tic["ID"].astype("int64") == int(f["tic_id"]), "mass"].iloc[0])
    k_min = 0.5 * float(target["rv_amplitude_robust"])
    masses = {f"{p:g}": companion_mass(k_min, p, primary) for p in BANDS}
    out = {
        "label": "exploratory, validation incomplete",
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "followup": str(src),
        "gaia_dr3": found,
        "rv_variable_katz2023": bool(
            target["rv_chisq_pvalue"] <= 0.01  # noqa: PLR2004 - Katz et al. 2023
            and target["rv_renormalised_gof"] > 4  # noqa: PLR2004
            and target["rv_nb_transits"] >= 10  # noqa: PLR2004
        ),
        "companion": {
            "primary_mass_msun": primary,
            "k_min_kms": k_min,
            "assumptions": "K >= half the robust peak-to-peak RV amplitude; circular; sin i = 1",
            "mass_msun_at_period_days": masses,
        },
        "prf": prf_chi2(f),
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
