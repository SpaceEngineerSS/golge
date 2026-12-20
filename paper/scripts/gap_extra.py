"""Checks added after the review on TIC 284992028, the second star the rules keep as a candidate.

Writes ``paper/gap_extra.json``; reads local files only (the campaign's light
curves, the vetting run's vetting.json and t6_rerun.json, the triage table,
paper/inconclusive_extra.json). These checks are not pre-registered: the
verdict stays as the rules give it.

- the data gaps near the event in each product, and how far the event lies
  from the end of the gap before it;
- the depth at the event in each product after the search's own detrending
  (``golge.detrend.biweight`` with ``configs/detrend.toml [window]``);
- the cadences T3 fitted (``fit_window_t14`` x T14 around the event) and T1's
  in- and out-of-event cadences;
- the transit duration a central transit would have at the TIC density
  (``golge.vetting.shape.implied_t14_days``) and the impact parameter a
  duration as short as the TCE's needs;
- the star's photometric period in each sector and product (Lomb-Scargle) and
  its peak-to-peak amplitude;
- the smallest companion mass from the Gaia DR3 radial-velocity amplitude at
  that period and at twice it (as cand_extra.py, from inconclusive_extra.json).
"""

import csv
import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from astropy.timeseries import LombScargle

import paperlib
from cand_extra import companion_mass
from golge.config import load_config
from golge.detrend.biweight import detrend
from golge.vetting import shape

TIC = 284992028
CAMPAIGN = 17
OUT = paperlib.ROOTS["repo"]() / "paper" / "gap_extra.json"
LABEL = "exploratory, validation incomplete; checks added after the review, not pre-registered"
HALF_WINDOW_DAYS = 1.5
GAP_DAYS = 0.05  # a step between cadences longer than this is a gap (cadences are 200 s or 600 s)
PERIOD_RANGE_DAYS = (0.1, 12.0)
PERIODS_FOR_T14 = (1.0, 10.0, 100.0, 1000.0, 3000.0)


def gaps_near(time: np.ndarray, t0: float) -> list[dict[str, float]]:
    """Return the gaps within the half window of ``t0``."""
    near = np.sort(time[np.abs(time - t0) < HALF_WINDOW_DAYS])
    steps = np.diff(near)
    return [
        {"start_btjd": float(near[i]), "end_btjd": float(near[i + 1]), "days": float(steps[i])}
        for i in np.flatnonzero(steps > GAP_DAYS)
    ]


def event_depth(
    points: pd.DataFrame, product: str, sector: int, t0: float, t14: float
) -> dict[str, Any]:
    """Return the detrended and raw depth at the event in one product, with its gaps."""
    window = load_config("detrend")["window"]
    g = points[(points["sector"] == sector) & (points["source_product"] == product)]
    g = g.sort_values("time_btjd")
    time = g["time_btjd"].to_numpy(dtype=float)
    flux = g["flux_norm"].to_numpy(dtype=float)
    good = (g["quality"].to_numpy() == 0) & np.isfinite(flux)
    width = float(
        np.clip(float(window["k"][product]) * t14, window["floor_days"], window["cap_days"])
    )
    flat = detrend(time, flux, good, np.full(len(time), sector), width)
    inside = good & (np.abs(time - t0) < t14 / 2)
    outside = good & (np.abs(time - t0) > t14) & (np.abs(time - t0) < 0.5)  # noqa: PLR2004
    gaps = gaps_near(time, t0)
    before = [x for x in gaps if x["end_btjd"] <= t0]
    near = (np.abs(time - t0) < HALF_WINDOW_DAYS) & ~good
    return {
        "product": product,
        "sector": sector,
        "detrend_window_days": width,
        "in_event_cadences": int(inside.sum()),
        "depth_detrended": float(1.0 - np.nanmedian(flat[inside])),
        "depth_detrended_error": float(np.nanstd(flat[outside]) / np.sqrt(max(inside.sum(), 1))),
        "depth_raw": float(np.nanmedian(flux[outside]) - np.nanmedian(flux[inside])),
        "flagged_within_half_window": int(near.sum()),
        "gaps": gaps,
        "hours_after_gap_end": 24.0 * (t0 - before[-1]["end_btjd"]) if before else None,
    }


def photometric_periods(points: pd.DataFrame) -> list[dict[str, Any]]:
    """Return the strongest Lomb-Scargle period and the amplitude of each sector and product."""
    out = []
    for (sector, product), g in points.groupby(["sector", "source_product"]):
        good = g[(g["quality"] == 0) & np.isfinite(g["flux_norm"])]
        if len(good) < 100:  # noqa: PLR2004 - a period needs a sector's worth of cadences
            continue
        time = good["time_btjd"].to_numpy(dtype=float)
        flux = good["flux_norm"].to_numpy(dtype=float)
        freq, power = LombScargle(time, flux).autopower(
            minimum_frequency=1.0 / PERIOD_RANGE_DAYS[1],
            maximum_frequency=1.0 / PERIOD_RANGE_DAYS[0],
            samples_per_peak=20,
        )
        out.append(
            {
                "sector": int(str(sector)),
                "product": str(product),
                "period_days": float(1.0 / freq[np.argmax(power)]),
                "power": float(power.max()),
                "peak_to_peak": float(np.percentile(flux, 99) - np.percentile(flux, 1)),
            }
        )
    return out


def durations(fit_star: dict[str, float], depth: float, t14: float) -> dict[str, Any]:
    """Return the central-transit T14 at the TIC density and the b a T14 this short needs."""
    k = float(np.sqrt(depth))
    rho, err = float(fit_star["rho_solar"]), float(fit_star["rho_error_solar"])
    periods = np.array(PERIODS_FOR_T14)
    central = {
        f"{r:.4f}": [float(x) for x in shape.implied_t14_days(r, periods, k)]
        for r in (rho - 2 * err, rho, rho + 2 * err)
    }
    needed = []
    b = np.linspace(0.0, 1.0 + k, 20001)
    for period in periods:
        a = shape.a_over_rstar(rho, period)
        full, _ = shape.durations(
            np.full_like(b, period), np.full_like(b, a), np.full_like(b, k), b
        )
        needed.append(float(b[np.argmin(np.abs(full - t14))]))
    return {
        "k_from_depth": k,
        "rho_solar": rho,
        "rho_error_solar": err,
        "periods_days": [float(p) for p in periods],
        "central_t14_days_at_rho_minus2sigma_rho_plus2sigma": central,
        "b_for_tce_duration": needed,
        "one_minus_k": 1.0 - k,
    }


def main() -> None:
    """Write paper/gap_extra.json."""
    vetting = paperlib.survey_vetting(CAMPAIGN, TIC)
    tce = vetting["tce"]
    t0, t14 = float(tce["t0_btjd"]), float(tce["duration_days"])
    sector = int(vetting["events"][0]["sector"])
    points = pd.read_parquet(
        paperlib.campaign_file(CAMPAIGN, f"lightcurves/tic{TIC}_points.parquet").path
    )
    cfg = load_config("exploratory")["vetting"]
    fit_half = float(cfg["fit_window_t14"]) * t14
    spoc = points[(points["sector"] == sector) & (points["source_product"] == "TESS-SPOC")]
    fitted = spoc[
        ((spoc["time_btjd"] - t0).abs() <= fit_half)
        & (spoc["quality"] == 0)
        & np.isfinite(spoc["flux_norm"])
    ]["time_btjd"]

    triage_src = paperlib.preview_file(CAMPAIGN, "triage/triage_tces.csv")
    if triage_src is None:
        msg = f"campaign {CAMPAIGN}: no triage_tces.csv"
        raise FileNotFoundError(msg)
    triage = pd.read_csv(triage_src.path, low_memory=False)
    others = triage[(triage["tic_id"] == TIC) & (triage["kind"] == "single")]
    second = others[(others["t0_btjd"] - t0).abs() > 1.0].iloc[0]
    t0_2 = float(second["t0_btjd"])
    sector_2 = int(str(second["sectors"]).strip("[]").split()[0])

    extra = json.loads((paperlib.PAPER / "inconclusive_extra.json").read_text(encoding="utf-8"))
    star = next(s for s in extra["stars"] if s["tic_id"] == TIC)
    k_min = star["rv"]["k_min_kms"]
    periods = photometric_periods(points)
    p_phot = float(np.median([p["period_days"] for p in periods]))
    mass = float(vetting["tic"]["mass"])

    with (paperlib.PAPER / "readings.csv").open(encoding="utf-8", newline="") as fh:
        reading = next(r["reading"] for r in csv.DictReader(fh) if int(r["tic_id"]) == TIC)
    t1 = vetting["T1"][0]
    t3 = vetting["T3"][0]
    out = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "tic_id": TIC,
        "campaign": CAMPAIGN,
        "verdict": vetting["verdict"],
        "results": vetting["results"],
        "t6_old": json.loads(
            paperlib.survey_vetting_file(CAMPAIGN, TIC, "t6_rerun.json").path.read_text(
                encoding="utf-8"
            )
        )["old"],
        "reading_before_vetting": reading,
        "event": {
            "t0_btjd": t0,
            "duration_days": t14,
            "depth": float(tce["depth"]),
            "sector": sector,
        },
        "event_products": [event_depth(points, p, sector, t0, t14) for p in ("TESS-SPOC", "QLP")],
        "second_event": {
            "t0_btjd": t0_2,
            "sector": sector_2,
            "triage_reasons": str(second["triage_reasons"]),
            "orbit_days_to_end": float(second["orbit_days_to_end"]),
            "products": [event_depth(points, p, sector_2, t0_2, t14) for p in ("TESS-SPOC", "QLP")],
        },
        "t3_fit": {
            "window_days": fit_half,
            "first_fitted_cadence_days_from_t0": float(fitted.min() - t0),
            "last_fitted_cadence_days_from_t0": float(fitted.max() - t0),
            "radius_rjup": t3["percentiles"]["radius_rjup"],
            "radius_rjup_p2_5": t3["radius_rjup_p2_5"],
            "t14_days": t3["percentiles"]["t14_days"],
            "k": t3["percentiles"]["k"],
        },
        "t1": {k: t1[k] for k in ("offset_arcsec", "offset_sigma", "n_in", "n_out")},
        "durations": durations(vetting["fit_star"], float(tce["depth"]), t14),
        "photometric_periods": periods,
        "photometric_period_days": p_phot,
        "rv_k_min_kms": k_min,
        "companion_mass_msun": {
            "at_photometric_period": companion_mass(k_min, p_phot, mass),
            "at_twice_photometric_period": companion_mass(k_min, 2.0 * p_phot, mass),
        },
        "rv_assumptions": extra["rv_assumptions"],
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(OUT)


if __name__ == "__main__":
    main()
