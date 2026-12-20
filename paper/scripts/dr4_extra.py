"""Gaia DR4 checks added after the second review, for the open and candidate survivor stars.

Writes ``paper/dr4_extra.json``. Run by hand (it queries the Gaia archive at
ESA, ASAS-SN Sky Patrol V3, HEASARC's sector table and tess-point); its output
is committed and read by numbers_table.py. These checks are not pre-registered
and decide no verdict.

For every star of ``paper/inconclusive_extra.json``, matched from Gaia DR3 to
DR4 through ``gaiadr4.dr3_neighbourhood`` (nearest probable match):

- the epoch-data flags, the astrometric and radial-velocity summary, and every
  DR4 non-single-star solution (two-body orbits with their elements, masses,
  accelerations) and the variability tables of eclipsing binaries and rotation;
- for TIC 28245562 an attempt to download its epoch radial velocities
  (DataLink ``EPOCH_PARAMETERS_RVS_SINGLE``), recorded whether or not it
  succeeds, and from the published SB1 orbit: the primary conjunction nearest
  the TESS event, the duration of an eclipse at the TIC density, and the
  photocentre motion the minimum companion masses would cause;
- for TIC 171516986 the semi-amplitude an M dwarf of the fitted radius would
  cause at each period T4 allows, and the radial-velocity p-value Gaia DR4
  would then expect; and the Gaia DR4 epoch photometry and the TESS sectors
  that cover the predicted epochs of those periods.

Conventions: the DR4 argument of periastron is that of the primary's orbit
(radial velocity positive away from the observer), so the companion passes in
front of the primary at true anomaly 90 deg - omega; ``t_periastron`` is in
days from the reference epoch J2017.5 (JD 2457936.875, TCB; the TCB-TDB
difference of about a minute is ignored).
"""

import json
import math
import sys
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from astropy import constants as const
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.time import Time
from scipy.optimize import brentq
from scipy.stats import chi2

import paperlib
from golge.catalog.gaia import gaia_from_config
from golge.catalog.tap import run_query
from golge.config import load_config

sys.path.insert(0, str(paperlib.ROOTS["repo"]() / "scripts"))
import p3_followup

OUT = paperlib.ROOTS["repo"]() / "paper" / "dr4_extra.json"
LABEL = (
    "exploratory, validation incomplete; checks added after the second review, not pre-registered"
)
CAND_TIC = 28245562
DUO_TIC = 171516986
GAP_TIC = 284992028
REF_BTJD = 2457936.875 - 2457000.0  # J2017.5 in BTJD
PHOTOCENTRE_PERIODS = (30.0, 100.0, 300.0)
DRAWS = 20000
GAIA_TIME_ZERO = 2455197.5  # Gaia time is BJD (TCB) - 2455197.5
BTJD_ZERO = 2457000.0
RV_PMIN, RV_PMAX = 20.0, 1500.0  # the period range of the RV fit (days)
RV_EMAX, RV_ESTEP, RV_PHASES = 0.9, 0.05, 64
SEED = 1
AU_M = const.au.value
RJUP_RSUN = (const.R_jup / const.R_sun).decompose().value
RHO_SUN_CGS = (const.M_sun / (4 / 3 * math.pi * const.R_sun**3)).to(u.g / u.cm**3).value
G_CGS = const.G.cgs.value

TABLES = {
    "all_source_flags": "source_id, has_epoch_rv, has_epoch_astrometry, has_epoch_photometry",
    "gaia_source": (
        "source_id, ruwe, astrometric_excess_noise, "
        "phot_g_mean_mag, radial_velocity, radial_velocity_error, fraction_double_lined"
    ),
    "all_source_rvs": (
        "source_id, rv_nb_transits, rv_chisq_pvalue, rv_renormalised_gof, "
        "rv_amplitude_robust, rv_mean_of_errors"
    ),
    "nss_two_body_orbit": (
        "source_id, solution_type, period, period_error, t_periastron, t_periastron_error, "
        "eccentricity, eccentricity_error, arg_periastron, arg_periastron_error, "
        "semi_amplitude_primary, semi_amplitude_primary_error, center_of_mass_velocity, "
        "significance, gof"
    ),
    "nss_masses": "source_id, m1, m1_lower, m1_upper, m2, m2_lower, m2_upper, combination_method",
    "nss_acceleration_astro": "source_id, solution_type",
    "vari_eclipsing_binary": "source_id, frequency",
    "vari_rotation_modulation": "*",
}


def plain(value: Any) -> Any:  # noqa: ANN401 - a cell of any type
    """Return a JSON value for one cell of a TAP table."""
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, bytes):
        return value.decode()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is np.ma.masked:
        return None
    return value


def query(adql: str) -> pd.DataFrame:
    """Run one ADQL query on the Gaia archive."""
    table: pd.DataFrame = run_query(gaia_from_config().tap_url, adql).to_pandas()
    return table


def dr4_sources(dr3_by_tic: dict[int, int]) -> dict[int, dict[str, Any]]:
    """Return, per TIC, the DR4 source matched to its DR3 source and the match's quality."""
    ids = ", ".join(str(s) for s in dr3_by_tic.values())
    adql = (
        "SELECT source_id, dr3_source_id, angular_distance, probable_match "  # noqa: S608 - numbers only
        f"FROM gaiadr4.dr3_neighbourhood WHERE dr3_source_id IN ({ids})"
    )
    match = query(adql)
    match = match.sort_values("angular_distance").drop_duplicates("dr3_source_id")
    tic_by_dr3 = {v: k for k, v in dr3_by_tic.items()}
    return {
        tic_by_dr3[int(r["dr3_source_id"])]: {
            "dr3_source_id": int(r["dr3_source_id"]),
            "dr4_source_id": int(r["source_id"]),
            "separation_mas": float(r["angular_distance"]),
            "probable_match": bool(r["probable_match"]),
        }
        for r in match.to_dict("records")
    }


def dr4_tables(stars: dict[int, dict[str, Any]]) -> None:
    """Add every table of TABLES to each star (a list of rows; empty when it has none)."""
    tic_by_dr4 = {s["dr4_source_id"]: tic for tic, s in stars.items()}
    ids = ", ".join(str(i) for i in tic_by_dr4)
    for table, columns in TABLES.items():
        rows = query(f"SELECT {columns} FROM gaiadr4.{table} WHERE source_id IN ({ids})")  # noqa: S608
        for star in stars.values():
            star.setdefault(table, [])
        for row in rows.to_dict("records"):
            tic = tic_by_dr4[int(row["source_id"])]
            stars[tic][table].append({k: plain(v) for k, v in row.items() if k != "source_id"})


def epoch_rv(source: int, event_btjd: float, m1: float) -> dict[str, Any]:
    """Download a source's DR4 epoch radial velocities and fit them; record a failure instead.

    The epochs are written to ``paper/dr4_epoch_rv_<source>.csv``. Their times
    are BJD (TCB) - 2455197.5 (the Gaia time); BTJD is that minus 1802.5.
    """
    from astroquery.gaia import Gaia  # noqa: PLC0415 - only this step needs it

    when = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        found = Gaia.load_data(
            ids=[source],
            data_release="Gaia DR4",
            retrieval_type="EPOCH_PARAMETERS_RVS_SINGLE",
            data_structure="DATAMODEL_STANDARD",
            format="votable",
        )
    except Exception as exc:  # noqa: BLE001 - any failure of the service is recorded, not raised
        return {"retrieved": False, "attempted_utc": when, "error": f"{type(exc).__name__}: {exc}"}
    tables = [item.to_table().to_pandas() for items in found.values() for item in items]
    if not tables:
        return {"retrieved": False, "attempted_utc": when, "error": "no epochs served"}
    table = pd.concat(tables, ignore_index=True)
    out = paperlib.ROOTS["repo"]() / "paper" / f"dr4_epoch_rv_{source}.csv"
    columns = ["transit_id", "obs_time_rv", "radial_velocity", "radial_velocity_error"]
    table[columns].to_csv(out, index=False, lineterminator="\n")
    btjd = table["obs_time_rv"].to_numpy(dtype=float) + GAIA_TIME_ZERO - BTJD_ZERO
    return {
        "retrieved": True,
        "retrieved_utc": when,
        "file": f"paper/{out.name}",
        "epochs": len(table),
        "fit": rv_fit(
            btjd,
            table["radial_velocity"].to_numpy(dtype=float),
            table["radial_velocity_error"].to_numpy(dtype=float),
            event_btjd,
            m1,
        ),
    }


def true_anomaly(mean: np.ndarray, e: float) -> np.ndarray:
    """Return the true anomaly at mean anomalies ``mean`` (Newton's method, Kepler's equation)."""
    mean = np.mod(mean, 2 * np.pi)
    ecc = mean.copy()
    for _ in range(40):
        ecc -= (ecc - e * np.sin(ecc) - mean) / (1 - e * np.cos(ecc))
    nu: np.ndarray = 2 * np.arctan2(
        np.sqrt(1 + e) * np.sin(ecc / 2), np.sqrt(1 - e) * np.cos(ecc / 2)
    )
    return nu


def _solve(design: np.ndarray, y: np.ndarray, weight: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the weighted least-squares coefficients and chi-square of a batch of designs."""
    xtw = design * weight[None, :, None]
    coef = np.linalg.solve(
        np.einsum("kij,kil->kjl", xtw, design), np.einsum("kij,i->kj", xtw, y)[..., None]
    )[..., 0]
    resid = y[None, :] - np.einsum("kij,kj->ki", design, coef)
    return coef, (resid**2 * weight).sum(axis=1)


def rv_fit(  # noqa: PLR0913 - the epochs, the event and where the event falls
    time: np.ndarray,
    rv: np.ndarray,
    err: np.ndarray,
    event_btjd: float,
    m1: float,
    *,
    conjunction_deg: float = 90.0,
) -> dict[str, Any]:
    """Fit one Keplerian orbit to the epochs on a grid of period, eccentricity and periastron.

    For fixed P, e and periastron time the velocity is linear in the systemic
    velocity, K cos(omega) and K sin(omega), so each grid point is a linear
    fit. The constrained fit also puts a primary conjunction (true anomaly
    90 deg - omega) at the TESS event, which fixes omega and leaves K and the
    systemic velocity; ``conjunction_deg=270`` puts the secondary conjunction
    (the companion behind the primary, true anomaly 270 deg - omega) there
    instead. Periods from RV_PMIN to RV_PMAX at a frequency step of
    1/(8 x the time span).
    """
    weight = 1.0 / err**2
    span = float(time.max() - time.min())
    freqs = np.arange(1.0 / RV_PMAX, 1.0 / RV_PMIN, 1.0 / (8.0 * span))
    eccs = np.arange(0.0, RV_EMAX + 1e-9, RV_ESTEP)
    phases = np.linspace(0.0, 1.0, RV_PHASES, endpoint=False)
    free: list[tuple[float, tuple[float, ...]]] = []
    fixed: list[tuple[float, tuple[float, ...]]] = []
    for f in freqs:
        period = 1.0 / f
        best: tuple[float, tuple[float, ...]] = (np.inf, ())
        best_fixed: tuple[float, tuple[float, ...]] = (np.inf, ())
        for e in eccs:
            tp = float(time.min()) + phases * period
            nu = true_anomaly(2 * np.pi * (time[None, :] - tp[:, None]) / period, float(e))
            design = np.stack([np.ones_like(nu), np.cos(nu) + e, np.sin(nu)], axis=-1)
            coef, chi = _solve(design, rv, weight)
            i = int(np.argmin(chi))
            if chi[i] < best[0]:
                k = float(np.hypot(coef[i, 1], coef[i, 2]))
                omega = float(np.degrees(np.arctan2(-coef[i, 2], coef[i, 1])) % 360)
                best = (float(chi[i]), (period, float(e), k, omega, float(coef[i, 0])))
            nu_event = true_anomaly(2 * np.pi * (event_btjd - tp) / period, float(e))
            w = np.radians(conjunction_deg) - nu_event
            shape_ = np.cos(w[:, None] + nu) + e * np.cos(w)[:, None]
            coef2, chi2_ = _solve(np.stack([np.ones_like(nu), shape_], axis=-1), rv, weight)
            chi2_[coef2[:, 1] < 0] = np.inf
            j = int(np.argmin(chi2_))
            if chi2_[j] < best_fixed[0]:
                best_fixed = (
                    float(chi2_[j]),
                    (period, float(e), float(coef2[j, 1]), float(np.degrees(w[j]) % 360), 0.0),
                )
        free.append(best)
        fixed.append(best_fixed)
    chi_free = np.array([b[0] for b in free])
    chi_fixed = np.array([b[0] for b in fixed])
    periods = 1.0 / freqs
    i, j = int(np.argmin(chi_free)), int(np.argmin(chi_fixed))
    dof = len(time) - 6
    scale = chi_free[i] / dof
    inside = periods[(chi_free - chi_free[i]) / scale <= 1.0]
    other = np.abs(periods / periods[i] - 1) > 0.05  # noqa: PLR2004 - another peak, not this one
    second = int(np.flatnonzero(other)[np.argmin(chi_free[other])])
    period, e, k = free[i][1][:3]
    mass_function = (
        period * 86400 * (k * 1e3) ** 3 * (1 - e**2) ** 1.5 / (2 * math.pi * const.G.value)
    ) / const.M_sun.value
    return {
        "period_days": period,
        "period_interval_days": [float(inside.min()), float(inside.max())],
        "eccentricity": e,
        "semi_amplitude_kms": k,
        "arg_periastron_deg": free[i][1][3],
        "systemic_kms": free[i][1][4],
        "mass_function_msun": float(mass_function),
        "companion_min_mass_msun": float(
            brentq(lambda m: m**3 / (m1 + m) ** 2 - mass_function, 1e-6, 100.0)
        ),
        "chi2": float(chi_free[i]),
        "dof": dof,
        "chi2_constant": float(((rv - np.average(rv, weights=weight)) ** 2 * weight).sum()),
        "second_period_days": float(periods[second]),
        "second_delta_chi2": float(chi_free[second] - chi_free[i]),
        "constrained": {
            "period_days": fixed[j][1][0],
            "eccentricity": fixed[j][1][1],
            "semi_amplitude_kms": fixed[j][1][2],
            "chi2": float(chi_fixed[j]),
            "delta_chi2": float(chi_fixed[j] - chi_free[i]),
        },
        "interval_rule": "chi2 within 1 of the minimum after scaling the errors to a reduced "
        "chi2 of 1",
        "grid": {"pmin": RV_PMIN, "pmax": RV_PMAX, "e_step": RV_ESTEP, "phases": RV_PHASES},
    }


def time_at_true_anomaly(
    f: np.ndarray, e: np.ndarray, period: np.ndarray, tp: np.ndarray
) -> np.ndarray:
    """Return the time (same scale as ``tp``) at true anomaly ``f`` after periastron ``tp``."""
    ecc_anomaly = 2 * np.arctan(np.sqrt((1 - e) / (1 + e)) * np.tan(f / 2))
    mean_anomaly = ecc_anomaly - e * np.sin(ecc_anomaly)
    when: np.ndarray = tp + mean_anomaly / (2 * np.pi) * period
    return when


def orbit_draws(orbit: dict[str, Any], rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Return DRAWS samples of the SB1 elements from their errors (Gaussian, independent)."""
    return {
        "period": rng.normal(orbit["period"], orbit["period_error"], DRAWS),
        "tp": rng.normal(orbit["t_periastron"], orbit["t_periastron_error"], DRAWS) + REF_BTJD,
        "e": np.clip(
            rng.normal(orbit["eccentricity"], orbit["eccentricity_error"], DRAWS), 0, 0.97
        ),
        "omega": np.radians(
            rng.normal(orbit["arg_periastron"], orbit["arg_periastron_error"], DRAWS)
        ),
    }


def conjunction(draws: dict[str, np.ndarray], event_btjd: float) -> dict[str, Any]:
    """Return the event minus the nearest primary conjunction (16th, 50th, 84th percentile)."""
    f = np.pi / 2 - draws["omega"]
    t1 = time_at_true_anomaly(f, draws["e"], draws["period"], draws["tp"])
    k = np.round((event_btjd - t1) / draws["period"])
    offset = event_btjd - (t1 + k * draws["period"])
    return {
        "event_minus_conjunction_days": np.percentile(offset, [16, 50, 84]).tolist(),
        "cycles_from_reference": float((event_btjd - REF_BTJD) / np.median(draws["period"])),
    }


def eclipse_duration(  # noqa: PLR0913, PLR0917 - the orbit, the star and the event
    draws: dict[str, np.ndarray],
    rho: float,
    rho_err: float,
    k: float,
    q: float,
    t14_hours: float,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Return a central eclipse's duration on the SB1 orbit, and the impact parameter of the fit's.

    Duration as for a transit (Winn 2010) with the factor sqrt(1 - e^2) / (1 + e sin omega)
    (Kipping 2010) at the TIC density; ``q`` adds the companion's mass to the scale of the orbit.
    """
    rho_draw = np.clip(rng.normal(rho, rho_err, DRAWS), 0.05, None)
    period_s = draws["period"] * 86400.0
    a_over_r = (G_CGS * rho_draw * RHO_SUN_CGS * (1 + q) * period_s**2 / (3 * np.pi)) ** (1 / 3)
    factor = np.sqrt(1 - draws["e"] ** 2) / (1 + draws["e"] * np.sin(draws["omega"]))
    central = draws["period"] / np.pi * np.arcsin(np.clip((1 + k) / a_over_r, 0, 1)) * factor * 24
    chord = np.sin(np.pi * t14_hours / 24 / draws["period"] / factor) * a_over_r
    b_needed = np.sqrt(np.clip((1 + k) ** 2 - chord**2, 0, None))
    circular = np.median(draws["period"]) / np.pi * np.arcsin((1 + k) / np.median(a_over_r)) * 24
    return {
        "duration_factor": np.percentile(factor, [16, 50, 84]).tolist(),
        "central_t14_hours": np.percentile(central, [16, 50, 84]).tolist(),
        "central_t14_hours_circular": float(circular),
        "b_for_fitted_t14": np.percentile(b_needed, [16, 50, 84]).tolist(),
        "share_grazing": float(np.mean(b_needed > 1 - k)),
        "assumptions": "TIC density (normal); companion mass ratio q added to the orbit's scale; "
        "fitted radius ratio; omega of the primary",
    }


def mass_function(period_days: float, k_kms: float, e: float) -> float:
    """Return the spectroscopic mass function (solar masses)."""
    f = period_days * 86400 * (k_kms * 1e3) ** 3 * (1 - e**2) ** 1.5 / (2 * math.pi * const.G.value)
    return float(f / const.M_sun.value)


def minimum_mass(f_msun: float, m1: float) -> float:
    """Return the companion mass for sin i = 1 that a mass function and primary mass give."""
    return float(brentq(lambda m: m**3 / (m1 + m) ** 2 - f_msun, 1e-6, 100.0))


def minimum_mass_percentiles(orbit: dict[str, Any], masses: dict[str, Any]) -> list[float]:
    """Return the 16th, 50th and 84th percentiles of the minimum companion mass.

    The SB1 elements are drawn from their published errors (Gaussian,
    independent) and the primary mass uniformly between DR4's m1_lower and
    m1_upper; DRAWS draws with SEED. DR4's own m2_lower is compared with the
    16th percentile in the paper.
    """
    rng = np.random.default_rng(SEED)
    period = rng.normal(orbit["period"], orbit["period_error"], DRAWS)
    k = rng.normal(orbit["semi_amplitude_primary"], orbit["semi_amplitude_primary_error"], DRAWS)
    e = np.clip(rng.normal(orbit["eccentricity"], orbit["eccentricity_error"], DRAWS), 0.0, 0.99)
    m1 = rng.uniform(float(masses["m1_lower"]), float(masses["m1_upper"]), DRAWS)
    m2 = np.array(
        [
            minimum_mass(mass_function(p, kk, ee), mm)
            for p, kk, ee, mm in zip(period, np.abs(k), e, m1, strict=True)
        ]
    )
    return [float(x) for x in np.percentile(m2, [16, 50, 84])]


def duration_factor(e: float, omega_deg: float) -> float:
    """Return sqrt(1 - e^2) / (1 + e sin omega), omega of the primary (Kipping 2010)."""
    return float(math.sqrt(1 - e**2) / (1 + e * math.sin(math.radians(omega_deg))))


def photocentre_mas(period_days: float, m1: float, m2: float, distance_pc: float) -> float:
    """Return the semi-major axis (mas) of the primary's orbit for a dark companion."""
    total = (m1 + m2) * const.M_sun.value
    a_rel = (const.G.value * total * (period_days * 86400.0) ** 2 / (4 * math.pi**2)) ** (1 / 3)
    return float(a_rel * m2 / (m1 + m2) / AU_M / distance_pc * 1000.0)


def semi_amplitude(period_days: float, m1: float, m2: float) -> float:
    """Return the primary's semi-amplitude (km/s) for a circular orbit with sin i = 1."""
    two_pi_g = 2 * math.pi * const.G.value
    k = (two_pi_g / (period_days * 86400.0)) ** (1 / 3) * m2 / (m1 + m2) ** (2 / 3)
    return float(k * const.M_sun.value ** (1 / 3) / 1e3)


def expected_pvalue(k_kms: float, sigma_kms: float, n: int) -> float:
    """Return the p-value of a constant velocity expected for a sinusoid of semi-amplitude K.

    The chi-square of n epochs with error sigma has expectation (n - 1) + n K^2 / (2 sigma^2)
    for epochs at random phases; the p-value is that of its expectation.
    """
    return float(chi2.sf((n - 1) + n * k_kms**2 / (2 * sigma_kms**2), n - 1))


def candidate(star: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Return the checks of TIC 28245562 from its DR4 SB1 orbit."""
    rng = np.random.default_rng(SEED)
    orbit = next(o for o in star["nss_two_body_orbit"] if o["solution_type"] == "SB1")
    masses = star["nss_masses"][0]
    follow = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    fit, event = follow["fit"], follow["event"]
    draws = orbit_draws(orbit, rng)
    q = float(masses["m2_lower"]) / float(masses["m1"])
    d3 = extra["gaia_dr3"]
    distance = float(extra["distance_pc_from_parallax"])
    m1 = float(extra["tic"]["mass_msun"])
    minimum = extra["rv"]["mass_msun_at_period_days"]
    photocentre = {
        str(int(p)): photocentre_mas(p, m1, float(minimum[str(int(p))]), distance)
        for p in PHOTOCENTRE_PERIODS
    }
    photocentre["dr4_sb1"] = photocentre_mas(
        float(orbit["period"]), float(masses["m1"]), float(masses["m2_lower"]), distance
    )
    return {
        "sb1": orbit,
        "masses": masses,
        "conjunction": conjunction(draws, float(event["t0_btjd"][1])),
        "eclipse": eclipse_duration(
            draws,
            float(fit["star"]["rho_solar"]),
            float(fit["star"]["rho_error_solar"]),
            float(fit["percentiles"]["k"][1]),
            q,
            24 * float(event["t14_days"][1]),
            rng,
        ),
        "photocentre": {
            "semi_major_axis_mas": photocentre,
            "along_scan_rms_mas": {k: v / 2 for k, v in photocentre.items()},
            "assumptions": "dark companion (an upper limit); edge-on, so the along-scan rms "
            "is half the semi-major axis; minimum masses of paper/inconclusive_extra.json",
            "distance_pc": distance,
            "dr3_ruwe": d3["ruwe"],
            "dr3_aen_mas": d3["astrometric_excess_noise"],
        },
        "epoch_rv": epoch_rv(
            int(star["dr4_source_id"]), float(event["t0_btjd"][1]), float(masses["m1"])
        ),
    }


def duo_epochs(vetting: dict[str, Any]) -> dict[str, Any]:
    """Return the DR4 photometry and TESS sectors at the predicted epochs of TIC 171516986."""
    t4 = vetting["T4"]
    periods = [float(p) for p in t4["periods_allowed"]]
    t14 = float(np.mean([d[0] for d in t4["t14_days"]]))
    first = float(vetting["events"][0]["t0"])
    params = vetting["tic"]
    where = SkyCoord(float(params["ra"]) * u.deg, float(params["dec"]) * u.deg)
    cfg = load_config("exploratory")["followup"]
    raw = paperlib.ROOTS["repo"]() / "paper" / "build" / "dr4_extra"
    raw.mkdir(parents=True, exist_ok=True)
    _, sky_star = p3_followup.asassn(where, cfg, raw)
    if sky_star is None:
        msg = "Sky Patrol V3 has no star at TIC 171516986"
        raise SystemExit(msg)
    gaia = p3_followup.gaia_dr4_epochs(sky_star, raw)
    good = gaia[gaia["good"]]
    times = good["time_btjd"].to_numpy(dtype=float)
    in_window = {}
    for period in periods:
        phase = ((times - first) / period + 0.5) % 1 - 0.5
        in_window[f"{period:.2f}"] = int(np.sum(np.abs(phase * period) < t14 / 2))
    failures: dict[str, str] = {}
    dates, url = p3_followup.sector_dates(failures)
    silicon = p3_followup.on_silicon(DUO_TIC, float(params["ra"]), float(params["dec"]))
    observed = sorted(int(s) for s in vetting["products_by_sector"])
    regular = sorted(s for s in dates if s < 1000)  # noqa: PLR2004 - non-regular entries are 1751 on
    later = [int(s) for s in silicon["sector"] if max(observed) < s < 1000]  # noqa: PLR2004
    return {
        "periods_days": periods,
        "t14_days": t14,
        "gaia_dr4_photometry": {
            "served_by": "ASAS-SN Sky Patrol V3",
            "sky_patrol_star": sky_star,
            "points_good": len(good),
            "span_btjd": [float(times.min()), float(times.max())],
            "points_within_half_t14_of_a_predicted_epoch": in_window,
        },
        "tess": {
            "observed_sectors": observed,
            "sector_table_url": url,
            "last_regular_sector_listed": max(regular),
            "last_listed_start": dates[max(regular)]["start"],
            "sectors_after_observed_on_silicon": later,
            "failures": failures,
        },
    }


def duo_rv(star: dict[str, Any], vetting: dict[str, Any]) -> dict[str, Any]:
    """Return the K and expected p-value of an M dwarf of T3's radius at each period."""
    rvs = star["all_source_rvs"][0]
    n, sigma = int(rvs["rv_nb_transits"]), float(rvs["rv_mean_of_errors"])
    m1 = float(vetting["tic"]["mass"])
    radii_rj = [float(r["percentiles"]["radius_rjup"][1]) for r in vetting["T3"]]
    masses = [
        r * RJUP_RSUN for r in radii_rj
    ]  # an M dwarf's mass taken equal to its radius (solar)
    periods = [float(p) for p in vetting["T4"]["periods_allowed"]]
    k_range = {
        f"{p:.2f}": [semi_amplitude(p, m1, min(masses)), semi_amplitude(p, m1, max(masses))]
        for p in periods
    }
    p_range = {
        key: [expected_pvalue(k[1], sigma, n), expected_pvalue(k[0], sigma, n)]
        for key, k in k_range.items()
    }
    return {
        "radius_rjup": radii_rj,
        "companion_mass_msun": masses,
        "primary_mass_msun": m1,
        "rv_nb_transits": n,
        "rv_error_kms": sigma,
        "rv_chisq_pvalue_observed": rvs["rv_chisq_pvalue"],
        "semi_amplitude_kms": k_range,
        "expected_pvalue": p_range,
        "assumptions": "mass equal to radius in solar units (an M dwarf); circular; sin i = 1; "
        "TIC mass; epochs at random phases; DR4 mean epoch error",
    }


def main() -> None:
    """Write paper/dr4_extra.json."""
    extra = json.loads(
        (paperlib.ROOTS["repo"]() / "paper" / "inconclusive_extra.json").read_text(encoding="utf-8")
    )
    by_tic = {int(s["tic_id"]): s for s in extra["stars"]}
    stars = dr4_sources({tic: int(s["gaia_dr3_source_id"]) for tic, s in by_tic.items()})
    dr4_tables(stars)
    duo_vetting = json.loads(
        paperlib.vetting_file(DUO_TIC, "vetting.json").path.read_text(encoding="utf-8")
    )
    out = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "tap_url": gaia_from_config().tap_url,
        "reference_epoch_btjd": REF_BTJD,
        "stars": {str(tic): stars[tic] for tic in by_tic if tic in stars},
        "candidate": candidate(stars[CAND_TIC], by_tic[CAND_TIC]),
        "duo": {
            "rv": duo_rv(stars[DUO_TIC], duo_vetting),
            "epochs": duo_epochs(duo_vetting),
            "observed_at": Time.now().isot,
        },
    }
    OUT.write_text(json.dumps(out, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
