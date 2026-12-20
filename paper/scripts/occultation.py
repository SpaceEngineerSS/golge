"""Test whether TIC 28245562's TESS event is an occultation of the DR4 companion.

Writes ``paper/occultation.json``. Added after the fourth review, not
pre-registered, and decides no verdict. It reads only committed files: the DR4
SB1 orbit and masses in ``paper/dr4_extra.json``, the 35 DR4 epoch radial
velocities in ``paper/dr4_epoch_rv_299142174359616256.csv``, the event and the
TIC star of the follow-up, and the TESS response function
(``paper/tess-response-function-v2.0.csv``, Vanderspek, TESS Science
Processing Operations Center, version 2.0 of 2020-07-30, from HEASARC).

With the primary's argument of periastron omega, the companion passes in front
of the primary at true anomaly 90 deg - omega (the primary eclipse) and behind
it at 270 deg - omega (the occultation, or secondary eclipse). It computes:

- the epoch-velocity fit with the secondary conjunction held at the event,
  against the free fit, as dr4_extra.py does for the primary conjunction;
- the time from each conjunction to the next and the event minus the nearest
  secondary conjunction, drawing the SB1 elements from their errors;
- a central eclipse's duration at each conjunction (Winn 2010 with the factor
  sqrt(1 - e^2) / (1 +- e sin omega), Kipping 2010) at the TIC density, for
  the binary's total mass and the companion's assumed radius, and the impact
  parameter the fitted duration then needs;
- the occultation depth, (R2 / R1)^2 times the ratio of the surface
  brightnesses in the TESS band (black bodies weighted by the response,
  photon counting), for an assumed companion;
- the geometric probability of each eclipse, (R1 + R2) / r at that
  conjunction, r = a (1 - e^2) / (1 +- e sin omega).
"""

import json
import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from astropy import constants as const
from scipy.optimize import brentq, minimize

import dr4_extra as dr4
import paperlib

OUT = paperlib.PAPER / "occultation.json"
RESPONSE = paperlib.PAPER / "tess-response-function-v2.0.csv"
LABEL = (
    "exploratory, validation incomplete; checks added after the fourth review, not pre-registered"
)
# The assumed companion: an M dwarf of the minimum mass (an eclipsing orbit
# has sin i close to 1, so the mass is close to the minimum), with the radius
# and effective temperature typical of that mass on the main sequence, and the
# ranges tried around them.
COMPANION_TEFF_K = 3300.0
COMPANION_TEFF_RANGE_K = (3100.0, 3500.0)
COMPANION_RADIUS_RSUN = 0.30
COMPANION_RADIUS_RANGE_RSUN = (0.27, 0.33)
H_C_OVER_K_NM_K = (const.h * const.c / const.k_B).value * 1e9
# The fine fit of the epoch velocities: periods around the DR4 period (95.0 +- 0.6 d),
# eccentricities and periastron phases on a fine grid, the best seeds then refined.
FINE_PERIODS = np.arange(90.0, 100.0 + 1e-9, 0.02)
FINE_ECCS = np.arange(0.30, 0.95 + 1e-9, 0.025)
FINE_PHASES = 256
FINE_SEEDS = 8
E_MAX = 0.97


class Epochs:
    """The epoch velocities, with the chi-square of an orbit through them."""

    def __init__(self, time: np.ndarray, rv: np.ndarray, err: np.ndarray, event: float) -> None:
        """Keep the epochs (BTJD, km/s) and the event time (BTJD)."""
        self.time, self.rv, self.weight, self.event = time, rv, 1.0 / err**2, event

    def design(self, period: float, e: float, tp: np.ndarray, conj: float | None) -> np.ndarray:
        """Return the linear designs for periastron times ``tp`` (free, or a conjunction fixed).

        Free: systemic velocity, K cos(omega), K sin(omega). Fixed: omega set so that
        true anomaly ``conj`` - omega falls at the event; systemic velocity and K.
        """
        nu = dr4.true_anomaly(2 * np.pi * (self.time[None, :] - tp[:, None]) / period, e)
        if conj is None:
            return np.stack([np.ones_like(nu), np.cos(nu) + e, np.sin(nu)], axis=-1)
        w = np.radians(conj) - dr4.true_anomaly(2 * np.pi * (self.event - tp) / period, e)
        shape = np.cos(w[:, None] + nu) + e * np.cos(w)[:, None]
        return np.stack([np.ones_like(nu), shape], axis=-1)

    def chi2(self, period: float, e: float, tp: np.ndarray, conj: float | None) -> np.ndarray:
        """Return the chi-square for each periastron time (inf where K would be negative)."""
        coef, chi = dr4._solve(self.design(period, e, tp, conj), self.rv, self.weight)  # noqa: SLF001
        if conj is not None:
            chi[coef[:, 1] < 0] = np.inf
        return chi

    def one(self, params: np.ndarray, conj: float | None) -> float:
        """Return the chi-square at (period, e, periastron time); a large value off the bounds."""
        period, e, tp = (float(x) for x in params)
        if not (0.0 <= e <= E_MAX and FINE_PERIODS[0] - 5 < period < FINE_PERIODS[-1] + 5):
            return 1e12
        chi = float(self.chi2(period, e, np.array([tp]), conj)[0])
        return chi if np.isfinite(chi) else 1e12

    def fit(self, conj: float | None) -> dict[str, Any]:
        """Return the best orbit: the fine grid's best seeds refined by Nelder-Mead."""
        seeds: list[tuple[float, float, float, float]] = []
        for period in FINE_PERIODS:
            tp = self.time.min() + np.linspace(0, 1, FINE_PHASES, endpoint=False) * period
            for e in FINE_ECCS:
                chi = self.chi2(float(period), float(e), tp, conj)
                i = int(np.argmin(chi))
                seeds.append((float(chi[i]), float(period), float(e), float(tp[i])))
        seeds.sort()
        best = min(
            (
                minimize(
                    self.one,
                    x0=np.array(seed[1:]),
                    args=(conj,),
                    method="Nelder-Mead",
                    options={"xatol": 1e-7, "fatol": 1e-7, "maxiter": 6000},
                )
                for seed in seeds[:FINE_SEEDS]
            ),
            key=lambda r: float(r.fun),
        )
        period, e, tp = (float(x) for x in best.x)
        coef, _ = dr4._solve(self.design(period, e, np.array([tp]), conj), self.rv, self.weight)  # noqa: SLF001
        if conj is None:
            k = float(np.hypot(coef[0, 1], coef[0, 2]))
            omega = float(np.degrees(np.arctan2(-coef[0, 2], coef[0, 1])) % 360)
        else:
            k = float(coef[0, 1])
            omega = float(
                np.degrees(
                    np.radians(conj)
                    - dr4.true_anomaly(np.array([2 * np.pi * (self.event - tp) / period]), e)[0]
                )
                % 360
            )
        return {
            "chi2": float(best.fun),
            "period_days": period,
            "eccentricity": e,
            "t_periastron_btjd": tp,
            "semi_amplitude_kms": k,
            "arg_periastron_deg": omega,
            "grid_best_chi2": seeds[0][0],
        }


def response() -> tuple[np.ndarray, np.ndarray]:
    """Return the TESS response function: wavelength (nm) and transmission."""
    table = pd.read_csv(RESPONSE, comment="#", header=None, names=["nm", "t"])
    return table["nm"].to_numpy(dtype=float), table["t"].to_numpy(dtype=float)


def band_photons(teff: float, nm: np.ndarray, trans: np.ndarray) -> float:
    """Return a black body's photon rate through the TESS band, per unit area (arbitrary units)."""
    planck = 1.0 / nm**5 / np.expm1(H_C_OVER_K_NM_K / (nm * teff))
    return float(np.trapezoid(planck * nm * trans, nm))


def depth_ppt(r2: float, teff2: float, r1: float, teff1: float) -> float:
    """Return a full occultation's depth (ppt): the companion's share of the TESS-band light."""
    nm, trans = response()
    ratio = (r2 / r1) ** 2 * band_photons(teff2, nm, trans) / band_photons(teff1, nm, trans)
    return 1e3 * ratio / (1 + ratio)


def teff_for_depth(target_ppt: float, r2: float, r1: float, teff1: float) -> float:
    """Return the companion temperature whose full occultation has the given depth."""
    return float(brentq(lambda t: depth_ppt(r2, t, r1, teff1) - target_ppt, 2000.0, 6000.0))


def primary_in_data(delay: np.ndarray, event: float, time: np.ndarray) -> dict[str, Any]:
    """Return where the primary conjunction falls if the event is the occultation.

    It precedes the event by the time from a primary to the next secondary
    conjunction; it counts as covered when a TESS point lies within 0.25 d.
    """
    before = event - delay
    covered = np.min(np.abs(before[:, None] - time[None, ::10]), axis=1) < 0.25  # noqa: PLR2004
    return {
        "primary_before_event_btjd": np.percentile(before, [16, 50, 84]).tolist(),
        "share_covered": float(np.mean(covered)),
    }


def lowest_bin_ppt(time: np.ndarray, flux: np.ndarray, start: float, stop: float) -> float:
    """Return the lowest 6-h binned flux (ppt below the median) between two times.

    Points within half a day after the start of a stretch of data (after a gap
    longer than half a day) are left out: the flux ramps there.
    """
    gap = np.concatenate([[np.inf], np.diff(time)]) > 0.5  # noqa: PLR2004 - half a day
    start_of_stretch = np.maximum.accumulate(np.where(gap, time, -np.inf))
    keep = (time - start_of_stretch > 0.5) & (time >= start) & (time <= stop)  # noqa: PLR2004
    time, flux = time[keep], flux[keep] / np.median(flux)
    edges = np.arange(start, stop + 0.25, 0.25)
    which = np.digitize(time, edges)
    means = [np.mean(flux[which == i]) for i in np.unique(which) if np.sum(which == i) > 10]  # noqa: PLR2004
    return float(1e3 * (1 - min(means)))


def conjunction_times(draws: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Return one primary and one secondary conjunction time per draw."""
    primary = dr4.time_at_true_anomaly(
        np.pi / 2 - draws["omega"], draws["e"], draws["period"], draws["tp"]
    )
    secondary = dr4.time_at_true_anomaly(
        3 * np.pi / 2 - draws["omega"], draws["e"], draws["period"], draws["tp"]
    )
    return primary, secondary


def nearest(times: np.ndarray, period: np.ndarray, event: float) -> np.ndarray:
    """Return the event minus the nearest of the conjunctions ``times + n period``."""
    offset: np.ndarray = event - (times + np.round((event - times) / period) * period)
    return offset


def geometry(  # noqa: PLR0913, PLR0917 - the orbit, the two stars and the event
    draws: dict[str, np.ndarray],
    rho: float,
    rho_err: float,
    q: float,
    k: float,
    t14_hours: float,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Return the duration, impact parameter and probability of each eclipse (percentiles)."""
    rho_draw = np.clip(rng.normal(rho, rho_err, dr4.DRAWS), 0.05, None)
    period_s = draws["period"] * 86400.0
    a_over_r = (dr4.G_CGS * rho_draw * dr4.RHO_SUN_CGS * (1 + q) * period_s**2 / (3 * np.pi)) ** (
        1 / 3
    )
    e, esinw = draws["e"], draws["e"] * np.sin(draws["omega"])
    out: dict[str, Any] = {}
    for name, sign in (("primary_eclipse", 1.0), ("occultation", -1.0)):
        factor = np.sqrt(1 - e**2) / (1 + sign * esinw)
        central = draws["period"] / np.pi * np.arcsin(np.clip((1 + k) / a_over_r, 0, 1))
        central = central * factor * 24
        chord = np.sin(np.pi * t14_hours / 24 / draws["period"] / factor) * a_over_r
        b_needed = np.sqrt(np.clip((1 + k) ** 2 - chord**2, 0, None))
        distance = a_over_r * (1 - e**2) / (1 + sign * esinw)
        out[name] = {
            "duration_factor": np.percentile(factor, [16, 50, 84]).tolist(),
            "central_t14_hours": np.percentile(central, [16, 50, 84]).tolist(),
            "b_for_fitted_t14": np.percentile(b_needed, [16, 50, 84]).tolist(),
            "share_fitted_t14_possible": float(np.mean(central >= t14_hours)),
            "probability": np.percentile((1 + k) / distance, [16, 50, 84]).tolist(),
        }
    # The impact parameter scales with the separation at conjunction.
    ratio = (1 - esinw) / (1 + esinw)
    out["b_primary_over_b_occultation"] = np.percentile(ratio, [16, 50, 84]).tolist()
    return out


def point_values(sb1: dict[str, Any], q: float, k: float, rho: float) -> dict[str, Any]:
    """Return the same quantities at the published elements and the TIC density."""
    period, e = float(sb1["period"]), float(sb1["eccentricity"])
    esinw = e * math.sin(math.radians(float(sb1["arg_periastron"])))
    a_over_r = (
        dr4.G_CGS * rho * dr4.RHO_SUN_CGS * (1 + q) * (period * 86400.0) ** 2 / (3 * math.pi)
    ) ** (1 / 3)
    circular = period / math.pi * math.asin((1 + k) / a_over_r) * 24
    out: dict[str, Any] = {"a_over_r1": a_over_r, "central_t14_hours_circular": circular}
    for name, sign in (("primary_eclipse", 1.0), ("occultation", -1.0)):
        factor = math.sqrt(1 - e**2) / (1 + sign * esinw)
        out[name] = {
            "duration_factor": factor,
            "central_t14_hours": circular * factor,
            "probability": (1 + k) / (a_over_r * (1 - e**2) / (1 + sign * esinw)),
        }
    omega = math.radians(float(sb1["arg_periastron"]))
    tp = float(sb1["t_periastron"]) + dr4.REF_BTJD
    one = {
        "period": np.array([period]),
        "tp": np.array([tp]),
        "e": np.array([e]),
        "omega": np.array([omega]),
    }
    primary, secondary = conjunction_times(one)
    out["primary_to_secondary_days"] = float((secondary[0] - primary[0]) % period)
    return out


def main() -> None:
    """Write paper/occultation.json."""
    d = json.loads((paperlib.PAPER / "dr4_extra.json").read_text(encoding="utf-8"))
    c = d["candidate"]
    sb1 = c["sb1"]
    masses = c["masses"]
    follow = json.loads(paperlib.followup_file("followup.json").path.read_text(encoding="utf-8"))
    event, star = follow["event"], follow["fit"]["star"]
    tic = next(
        s["tic"]
        for s in json.loads(
            (paperlib.PAPER / "inconclusive_extra.json").read_text(encoding="utf-8")
        )["stars"]
        if int(s["tic_id"]) == paperlib.CANDIDATE_TIC
    )
    event_btjd = float(event["t0_btjd"][1])
    t14_hours = 24 * float(event["t14_days"][1])
    m1 = float(masses["m1"])
    f_m = dr4.mass_function(
        float(sb1["period"]), float(sb1["semi_amplitude_primary"]), float(sb1["eccentricity"])
    )
    m2 = dr4.minimum_mass(f_m, m1)
    r1, teff1 = float(tic["radius_rsun"]), float(tic["teff_k"])
    k = COMPANION_RADIUS_RSUN / r1

    epochs = pd.read_csv(paperlib.PAPER / c["epoch_rv"]["file"].removeprefix("paper/"))
    btjd = epochs["obs_time_rv"].to_numpy(dtype=float) + dr4.GAIA_TIME_ZERO - dr4.BTJD_ZERO
    rv = epochs["radial_velocity"].to_numpy(dtype=float)
    err = epochs["radial_velocity_error"].to_numpy(dtype=float)
    coarse = {
        name: dr4.rv_fit(btjd, rv, err, event_btjd, m1, conjunction_deg=deg)
        for name, deg in (("primary", 90.0), ("secondary", 270.0))
    }
    epochs_ = Epochs(btjd, rv, err, event_btjd)
    fine = {
        name: epochs_.fit(conj)
        for name, conj in (("free", None), ("primary", 90.0), ("secondary", 270.0))
    }
    con = fine["primary"]
    con_fm = dr4.mass_function(con["period_days"], con["semi_amplitude_kms"], con["eccentricity"])
    con["companion_min_mass_msun"] = dr4.minimum_mass(con_fm, m1)
    rv_out = {
        "fine": {
            **fine,
            "delta_chi2_primary": fine["primary"]["chi2"] - fine["free"]["chi2"],
            "delta_chi2_secondary": fine["secondary"]["chi2"] - fine["free"]["chi2"],
            "dof_free": len(btjd) - 6,
            "grid": {
                "periods": [FINE_PERIODS[0], FINE_PERIODS[-1], 0.02],
                "eccentricities": [FINE_ECCS[0], FINE_ECCS[-1], 0.025],
                "phases": FINE_PHASES,
                "seeds_refined": FINE_SEEDS,
                "e_max": E_MAX,
            },
        },
        "coarse_grid_of_dr4_extra": {
            "chi2_free": coarse["secondary"]["chi2"],
            "primary_at_event": coarse["primary"]["constrained"],
            "secondary_at_event": coarse["secondary"]["constrained"],
        },
    }

    rng = np.random.default_rng(dr4.SEED)
    draws = dr4.orbit_draws(sb1, rng)
    primary, secondary = conjunction_times(draws)
    delay = np.mod(secondary - primary, draws["period"])
    depths = {
        f"teff_{teff:.0f}_r_{r2:.2f}": depth_ppt(r2, teff, r1, teff1)
        for teff in (COMPANION_TEFF_RANGE_K[0], COMPANION_TEFF_K, COMPANION_TEFF_RANGE_K[1])
        for r2 in (
            COMPANION_RADIUS_RANGE_RSUN[0],
            COMPANION_RADIUS_RSUN,
            COMPANION_RADIUS_RANGE_RSUN[1],
        )
    }
    nm, trans = response()
    points = pd.read_parquet(
        paperlib.followup_file(f"lightcurves/tic{paperlib.CANDIDATE_TIC}_points.parquet").path
    )
    points = points[points["sector"] == int(event["sector"])]
    if "TESS-SPOC" in set(points["source_product"]):
        points = points[points["source_product"] == "TESS-SPOC"]
    good = np.isfinite(points["flux_norm"].to_numpy(dtype=float)) & (points["quality"] == 0)
    points = points[good].sort_values("time_btjd")
    time = points["time_btjd"].to_numpy(dtype=float)
    flux = points["flux_norm"].to_numpy(dtype=float)
    away = np.abs(time - event_btjd) > 0.5  # noqa: PLR2004 - half a day from the event
    out = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "event": {
            "t0_btjd": event_btjd,
            "t14_hours": t14_hours,
            "depth_ppt": 1e3 * event["depth"][0],
            "depth_error_ppt": 1e3 * event["depth"][1],
        },
        "primary": {
            "teff_k": teff1,
            "radius_rsun": r1,
            "mass_msun_dr4": m1,
            "rho_solar": star["rho_solar"],
            "rho_error_solar": star["rho_error_solar"],
        },
        "companion": {
            "mass_msun": m2,
            "mass_rule": "minimum mass at the published orbit and DR4 m1 (sin i = 1)",
            "radius_rsun": COMPANION_RADIUS_RSUN,
            "radius_range_rsun": list(COMPANION_RADIUS_RANGE_RSUN),
            "teff_k": COMPANION_TEFF_K,
            "teff_range_k": list(COMPANION_TEFF_RANGE_K),
            "radius_ratio": k,
        },
        "tess_band_surface_brightness_ratio": band_photons(COMPANION_TEFF_K, nm, trans)
        / band_photons(teff1, nm, trans),
        "occultation_depth_ppt": depth_ppt(COMPANION_RADIUS_RSUN, COMPANION_TEFF_K, r1, teff1),
        "occultation_depth_grid_ppt": depths,
        "teff_for_event_depth_k": teff_for_depth(
            1e3 * float(event["depth"][0]), COMPANION_RADIUS_RSUN, r1, teff1
        ),
        "tess_primary_conjunction": {
            **primary_in_data(delay, event_btjd, time),
            "sector": int(event["sector"]),
            "data_btjd": [float(time.min()), float(time.max())],
            "lowest_6h_bin_away_from_event_ppt": lowest_bin_ppt(
                time[away], flux[away], float(time.min()), event_btjd
            ),
        },
        "rv": rv_out,
        "conjunctions": {
            "primary_to_secondary_days": np.percentile(delay, [16, 50, 84]).tolist(),
            "event_minus_primary_days": np.percentile(
                nearest(primary, draws["period"], event_btjd), [16, 50, 84]
            ).tolist(),
            "event_minus_secondary_days": np.percentile(
                nearest(secondary, draws["period"], event_btjd), [16, 50, 84]
            ).tolist(),
        },
        "geometry": geometry(
            draws,
            float(star["rho_solar"]),
            float(star["rho_error_solar"]),
            m2 / m1,
            k,
            t14_hours,
            rng,
        ),
        "point": point_values(sb1, m2 / m1, k, float(star["rho_solar"])),
        "assumptions": "companion of the minimum mass, radius and Teff above (main-sequence M "
        "dwarf); black bodies through the TESS response, photon counting; TIC radius, Teff and "
        "density of the primary; SB1 elements drawn from their errors (Gaussian, independent); "
        "omega of the primary",
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
