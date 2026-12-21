"""Gate evaluation of one frozen fold (Phase 3 plan P3.3): objects, fits, statistics.

Run only once every star of the fold is searched (``golge gate-evaluate``);
no statistic is computed from part of a fold. Per object, from the
published ephemeris and our light curve and TCEs (``golge.validation.evaluate``):
the covered transits, the expected single-transit SNR against the promotion
threshold of its product (uncotrended QLP sectors take the uncotrended
threshold), the matching promoted TCE, and for duo test cases whether the
literature period survives in the TCE's aliases. Archive-confirmed objects
that are recovered are fitted (``fit_job``), giving the coverage z-scores.
Each object also gets its QLP cotrending category, for the split the
operator asked for (information only).
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.validation import evaluate, gate, gate_v2

HOURS_PER_DAY = 24.0


def epoch_sectors(lc: StarLightCurve, epochs: Sequence[float]) -> list[int]:
    """Return the sector of the cadence nearest each epoch."""
    return [int(lc.sector[int(np.argmin(np.abs(lc.time - e)))]) for e in epochs]


def qlp_category(
    lc: StarLightCurve, sectors: Sequence[int], uncotrended: Sequence[int], products: Sequence[str]
) -> str:
    """Return "no QLP", "QLP cotrended", "QLP uncotrended" or "QLP mixed" for covered sectors."""
    by_sector = lc.product_by_sector()
    qlp = [s for s in sectors if by_sector.get(int(s)) in products]
    if not qlp:
        return "no QLP"
    left = [s for s in qlp if int(s) in {int(u) for u in uncotrended}]
    if not left:
        return "QLP cotrended"
    return "QLP uncotrended" if len(left) == len(qlp) else "QLP mixed"


def epoch_detectable(
    obj: Mapping[str, Any],
    lc: StarLightCurve,
    covered: tuple[Sequence[float], Sequence[tuple[float, float]]],
    uncotrended: set[int],
    cfgs: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> list[bool]:
    """Return, per covered epoch, whether its own expected SNR clears its own threshold.

    ``covered``: the epochs and their (noise, cadence) from ``point_sigma``.
    Each epoch takes the threshold of its sector's product, with the number
    of covered epochs, uncotrended when its sector was left uncotrended
    (``promotion_threshold``); ``cfgs`` is (search, [expected_snr]).
    """
    search_cfg, expected_cfg = cfgs
    epochs, sigmas = covered
    by_sector = lc.product_by_sector()
    depth = float(obj["depth"])
    duration = float(obj["duration_hours"]) / HOURS_PER_DAY
    out = []
    for sector, (sigma, cadence) in zip(epoch_sectors(lc, epochs), sigmas, strict=True):
        if not (np.isfinite(sigma) and sigma > 0 and np.isfinite(depth) and np.isfinite(duration)):
            out.append(False)
            continue
        snr = evaluate.expected_snr(
            depth, duration, sigma, cadence, float(expected_cfg["snr_calibration"])
        )
        threshold = evaluate.promotion_threshold(
            by_sector[sector],
            len(epochs),
            search_cfg,
            expected_cfg,
            uncotrended=sector in uncotrended,
        )
        out.append(threshold is not None and snr >= threshold)
    return out


def duo_rows(group: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return the objects that count in the duo containment test (``[gate] duo_denominator``).

    "flagged": every duo test case of the frozen fold; "recoverable": those
    with ``duo_recoverable`` (``object_row``).

    Raises
    ------
    ValueError
        An unknown denominator, or "recoverable" on a table without the column.
    """
    duo = group[group["duo_case"].astype(bool)]
    rule = str(cfg["duo_denominator"])
    if rule == "flagged":
        return duo
    if rule != "recoverable":
        msg = f"unknown [gate] duo_denominator {rule!r}"
        raise ValueError(msg)
    if "duo_recoverable" not in group.columns:
        msg = "the object table has no duo_recoverable column (written before 2026-12-02)"
        raise ValueError(msg)
    return duo[duo["duo_recoverable"].astype(bool)]


def match_object(
    obj: Mapping[str, Any], epochs: Sequence[float], tces: pd.DataFrame, cfg: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return the promoted TCE that recovers an object, if any (``cfg``: ``[gate]``).

    With ``duo_match_prefers_pair``, a duo test case takes a promoted duo TCE
    whose two events fall on its two covered epochs (``match_duo``) before
    the nearest event of any kind (``match``).
    """
    duration = float(obj["duration_hours"]) / HOURS_PER_DAY
    fraction = float(cfg["match_duration_fraction"])
    if obj.get("duo_case") and bool(cfg["duo_match_prefers_pair"]):
        pair = evaluate.match_duo(epochs, tces, duration, fraction)
        if pair is not None:
            return pair
    return evaluate.match(epochs, tces, duration, fraction, periodic_rule(obj, cfg))


def matched_ratio(
    obj: Mapping[str, Any], matched: Mapping[str, Any] | None, cfg: Mapping[str, Any]
) -> str | None:
    """Return a matched periodic TCE's period over the archive period as "n/d", else None.

    Any ratio other than "1/1" records the match as a period alias.
    """
    rule = periodic_rule(obj, cfg)
    if matched is None or rule is None or str(matched["kind"]) != "periodic":
        return None
    ratio = evaluate.period_ratio(float(matched["period_days"]), rule)
    return None if ratio is None else f"{ratio[0]}/{ratio[1]}"


def periodic_rule(obj: Mapping[str, Any], cfg: Mapping[str, Any]) -> evaluate.PeriodRule | None:
    """Return the period rule for matching periodic TCEs, or None when it is switched off."""
    if not bool(cfg["periodic_match_by_period"]):
        return None
    return evaluate.PeriodRule(
        archive_period_days=float(obj["period_days"]),
        ratios=tuple((int(n), int(d)) for n, d in cfg["periodic_period_ratios"]),
        rel_tolerance=float(cfg["periodic_period_rel_tolerance"]),
    )


def object_label(obj: Mapping[str, Any]) -> str:
    """Return an object's name for reports: its archive name, else ``TOI-<n>``, else its TIC.

    The TOI components (b and c) carry no archive name, only a TOI number.
    """
    name = obj.get("name")
    if name is not None and str(name) not in {"", "None", "nan"}:
        return str(name)
    toi = obj.get("toi")
    if toi is not None and np.isfinite(float(toi)):
        return f"TOI-{float(toi):.2f}"
    return f"TIC {int(obj['tic_id'])}"


def v2_columns(  # noqa: PLR0913, PLR0917 - one object and what its routes read
    obj: Mapping[str, Any],
    lc: StarLightCurve,
    tces: pd.DataFrame,
    covered: tuple[Sequence[float], Sequence[tuple[float, float]], Sequence[int]],
    uncotrended: set[int],
    cfgs: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return an object's gate v2 columns and the TCE matched at its detectable epochs.

    ``covered``: the covered epochs, their (noise, cadence) and seasons.
    The route at the calibrated factor decides the denominator; the routes
    at ``information_factors`` are reported only. A duo case counts in the
    duo test only through the duo route (proposal section 4).
    """
    search_cfg, cfg = cfgs
    expected_cfg, gate_cfg = cfg["expected_snr"], cfg["gate"]
    epochs, sigmas, seasons = covered
    by_sector = lc.product_by_sector()
    cotrend_products = {str(p) for p in load_config("cotrend")["apply"]["products"]}
    depth = float(obj["depth"])
    duration = float(obj["duration_hours"]) / HOURS_PER_DAY
    rows = []
    for t, sector, (sigma, cadence), season in zip(
        epochs, epoch_sectors(lc, epochs), sigmas, seasons, strict=True
    ):
        ok = np.isfinite(sigma) and sigma > 0 and np.isfinite(depth) and np.isfinite(duration)
        snr = evaluate.expected_snr(depth, duration, sigma, cadence, 1.0) if ok else float("nan")
        product = by_sector[sector]
        rows.append(
            gate_v2.EpochSNR(
                float(t),
                int(sector),
                product,
                int(season),
                snr,
                int(sector) in uncotrended and product in cotrend_products,
            )
        )
    factor = gate_v2.calibration(expected_cfg)
    found = gate_v2.routes(rows, factor, search_cfg, expected_cfg)
    matched = (
        match_object(obj, found["detectable_epochs"], tces, gate_cfg)
        if found["detectable"]
        else None
    )
    counted = bool(obj.get("duo_case")) and bool(found["duo_route"])
    pair = match_object(obj, epochs, tces, gate_cfg) if counted else None
    out = {
        "v2_calibration": factor,
        "v2_route": found["route"],
        "v2_expected_detectable": found["detectable"],
        "v2_detectable_epochs": found["detectable_epochs"],
        "v2_epoch_snr": [factor * e.snr for e in rows],
        "v2_duo_snr": found["duo_snr"],
        "v2_duo_threshold": found["duo_threshold"],
        "v2_covered_bin": gate_v2.covered_bin(len(epochs)),
        "v2_recovered": matched is not None,
        "v2_matched_tce": None if matched is None else str(matched.get("tce_id")),
        "v2_matched_kind": None if matched is None else str(matched["kind"]),
        "v2_matched_period_ratio": matched_ratio(obj, matched, gate_cfg),
        "v2_duo_counted": counted,
        "v2_duo_contained": bool(
            counted
            and pair is not None
            and str(pair["kind"]) == "duo"
            and evaluate.alias_contains(
                pair, float(obj["period_days"]), float(gate_cfg["alias_period_rel_tolerance"])
            )
        ),
    }
    for info in expected_cfg.get("calibration", {}).get("information_factors", []):
        other = gate_v2.routes(rows, float(info), search_cfg, expected_cfg)
        out[f"v2_expected_detectable_at_{float(info):g}"] = other["detectable"]
    return out, matched


def object_row(
    obj: Mapping[str, Any],
    lc: StarLightCurve,
    tces: pd.DataFrame,
    summary: Mapping[str, Any],
    cfgs: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return one object's gate row (no fit) and its matched TCE row, if any.

    The row holds the stage-1 columns and the version 2 columns
    (:func:`v2_columns`); the matched TCE returned, which the fits use, is
    the version's of ``[gate] version``.
    """
    search_cfg, cfg = cfgs
    expected_cfg, gate_cfg = cfg["expected_snr"], cfg["gate"]
    duration = float(obj["duration_hours"]) / HOURS_PER_DAY
    epochs = evaluate.covered_epochs(
        lc,
        float(obj["t0_btjd"]),
        float(obj["period_days"]),
        duration,
        float(expected_cfg["epoch_min_coverage"]),
    )
    sectors = epoch_sectors(lc, epochs)
    by_sector = lc.product_by_sector()
    products = [by_sector[s] for s in sectors]
    product = max(set(products), key=products.count) if products else None
    uncotrended = [int(s) for s in summary.get("uncotrended_sectors", [])]
    cotrend_products = [str(p) for p in load_config("cotrend")["apply"]["products"]]
    category = qlp_category(lc, sectors, uncotrended, cotrend_products)
    sigmas = [evaluate.point_sigma(lc, e, float(expected_cfg["noise_window_days"])) for e in epochs]
    finite = [(s, c) for s, c in sigmas if np.isfinite(s) and s > 0]
    snr = float("nan")
    if finite and np.isfinite(float(obj["depth"])) and np.isfinite(duration):
        sigma = float(np.median([s for s, _ in finite]))
        cadence = float(np.median([c for _, c in finite]))
        snr = evaluate.expected_snr(
            float(obj["depth"]),
            duration,
            sigma,
            cadence,
            float(expected_cfg["snr_calibration"]),
        )
    threshold = (
        evaluate.promotion_threshold(
            product,
            len(epochs),
            search_cfg,
            expected_cfg,
            uncotrended=category == "QLP uncotrended",
        )
        if product is not None
        else None
    )
    detectable = bool(epochs) and threshold is not None and np.isfinite(snr) and snr >= threshold
    each = epoch_detectable(
        obj, lc, (epochs, sigmas), {int(s) for s in uncotrended}, (search_cfg, expected_cfg)
    )
    seasons = evaluate.epoch_seasons(lc, epochs, float(cfg["duo_cases"]["season_gap_days"]))
    recoverable = bool(
        obj.get("duo_case") and len(epochs) == 2 and len(set(seasons)) == 2 and all(each)  # noqa: PLR2004 - a duo has two epochs
    )
    matched = match_object(obj, epochs, tces, gate_cfg)
    contained = bool(
        obj.get("duo_case")
        and matched is not None
        and str(matched["kind"]) == "duo"
        and evaluate.alias_contains(
            matched, float(obj["period_days"]), float(gate_cfg["alias_period_rel_tolerance"])
        )
    )
    row = {
        "tic_id": int(obj["tic_id"]),
        "name": object_label(obj),
        "component": str(obj["component"]),
        "duo_case": bool(obj.get("duo_case")),
        "n_covered": len(epochs),
        "covered_sectors": sectors,
        "product": product,
        "qlp_category": category,
        "expected_snr": snr,
        "snr_calibration": float(expected_cfg["snr_calibration"]),
        "threshold": threshold,
        "expected_detectable": detectable,
        "epoch_seasons": seasons,
        "epoch_detectable": each,
        "duo_recoverable": recoverable,
        "recovered": matched is not None,
        "matched_tce": None if matched is None else str(matched.get("tce_id")),
        "matched_kind": None if matched is None else str(matched["kind"]),
        "matched_period_ratio": matched_ratio(obj, matched, gate_cfg),
        "duo_contained": contained,
    }
    extra, matched_v2 = v2_columns(
        obj,
        lc,
        tces,
        (epochs, sigmas, seasons),
        {int(s) for s in uncotrended},
        (search_cfg, cfg),
    )
    row.update(extra)
    if int(gate_cfg.get("version", 1)) >= 2:  # noqa: PLR2004 - gate version 2
        return row, matched_v2
    return row, matched


def fit_events(tce: Mapping[str, Any], time: np.ndarray) -> list[float]:
    """Return the event mid-times of a TCE within the data (periodic: every epoch)."""
    if str(tce["kind"]) == "periodic":
        period, t0 = float(tce["period_days"]), float(tce["t0_btjd"])
        first = int(np.ceil((time.min() - t0) / period))
        last = int(np.floor((time.max() - t0) / period))
        return [t0 + n * period for n in range(first, last + 1)]
    events = [float(tce["t0_btjd"])]
    second = tce.get("t0_2_btjd")
    if second is not None and np.isfinite(float(second)):
        events.append(float(second))
    return events


def fit_job(job: Mapping[str, Any]) -> dict[str, Any]:
    """Fit one recovered archive-confirmed object's TCE and write its fit (P3.3, decision Q2).

    The data are the search's masked-pass flux around each event (the event
    excluded from the detrending and cotrending fits), within two durations
    of it, with the light curve's per-point errors or, with ``[fit] noise =
    "measured"``, each sector's measured scatter inflated for red noise
    (``golge.validation.fits.measured_error``). ``job`` is the star's
    search job plus ``tce`` (the matched row), ``ld_prior``, ``fit_cfg`` and
    ``fit_path``.
    """
    import json  # noqa: PLC0415

    from golge.config import load_config  # noqa: PLC0415
    from golge.detrend.window import windows_by_duration  # noqa: PLC0415
    from golge.search import single  # noqa: PLC0415
    from golge.search.pipeline import (  # noqa: PLC0415
        _t14_max,
        masked_sector,
        prepare_light_curve,
        search_pass,
        stellar_parameters,
    )
    from golge.search.stitch import load_star  # noqa: PLC0415
    from golge.validation.fits import (  # noqa: PLC0415
        Start,
        fit_transit,
        measured_error,
        window_durations,
    )
    from golge.validation.injection import apply_job_injections  # noqa: PLC0415

    detrend_cfg, search_cfg = load_config("detrend"), load_config("search")
    tce = job["tce"]
    lc = load_star(
        Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
    )
    lc = apply_job_injections(lc, job)  # labelled synthetic; none for a gate object
    stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
    lc, masks, extra = prepare_light_curve(lc, job, detrend_cfg)
    durations = single.duration_grid(search_cfg["single"], _t14_max(stellar, detrend_cfg["window"]))
    duration = float(tce["duration_days"])
    index = int(np.argmin(np.abs(np.asarray(durations) - duration)))
    windows = windows_by_duration(durations, lc.product_by_sector(), detrend_cfg["window"])
    flat = search_pass(lc, masks.good, windows)[index]
    context = {"masked_cfg": detrend_cfg["masked"], **extra}
    pieces = []
    measured = str(job["fit_cfg"].get("noise", "reported")) == "measured"
    noise_rows = []
    events = fit_events(tce, lc.time)
    half = window_durations(job["fit_cfg"]) * duration
    for t0 in events:
        sector = int(lc.sector[int(np.argmin(np.abs(lc.time - t0)))])
        if sector not in windows:
            continue
        event = single.SingleEvent(
            t0_btjd=t0,
            duration_days=duration,
            depth=float(tce.get("depth", np.nan)),
            depth_err=float("nan"),
            snr=float("nan"),
            coverage=float("nan"),
            n_points=0,
            sector=sector,
            product=lc.product_by_sector()[sector],
            sigma_w=float("nan"),
            sigma_r=float("nan"),
            window_days=float(windows[sector][index]),
        )
        time, flux, cadence_days = masked_sector(lc, masks.good, (flat, flat), event, context)
        err = lc.flux_err[lc.sector == sector]
        if measured:
            # The sector's own scatter with the red-noise factor, in place of
            # the reported errors ([fit] noise).
            noise = measured_error(
                time,
                flux,
                events,
                duration_days=duration,
                half_width_days=half,
                cadence_days=cadence_days,
            )
            if noise is not None:
                err = np.full(time.shape, noise["error"])
            noise_rows.append({"sector": sector, "t0_btjd": float(t0), **(noise or {})})
        keep = (np.abs(time - t0) < half) & np.isfinite(flux) & np.isfinite(err)
        pieces.append((time[keep], flux[keep], err[keep]))
    out: dict[str, Any] = {"tic_id": int(job["tic_id"]), "tce_id": str(tce.get("tce_id"))}
    if not pieces or sum(p[0].size for p in pieces) < 10:  # noqa: PLR2004 - too few points to fit
        out["status"] = "no data around the events"
    else:
        data = tuple(np.concatenate([p[i] for p in pieces]) for i in range(3))
        start = Start(
            kind=str(tce["kind"]),
            t0=float(tce["t0_btjd"]),
            t14=duration,
            depth=float(tce.get("depth", np.nan)),
            period=float(tce["period_days"]) if str(tce["kind"]) == "periodic" else None,
            period_err=float(tce.get("period_err_days", np.nan))
            if str(tce["kind"]) == "periodic"
            else None,
            t0_2=float(tce["t0_2_btjd"]) if str(tce["kind"]) == "duo" else None,
        )
        result = fit_transit(data, start, job["ld_prior"], job["fit_cfg"])  # type: ignore[arg-type]
        out.update(
            {
                "status": "fitted" if result.converged else "not converged",
                "ncall": result.ncall,
                "kind": result.kind,
                "values": dict(result.values),
                "errors": result.errors,
                "log_evidence": result.log_evidence,
                "n_samples": result.n_samples,
                "n_points": int(data[0].size),
                "noise": noise_rows,
                **(
                    {"period_status": gate_v2.PERIOD_NOT_VALIDATED}
                    if result.kind == "periodic"
                    else {}
                ),
            }
        )
    Path(job["fit_path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(job["fit_path"]).write_text(json.dumps(out, indent=2, default=float), encoding="utf-8")
    return {"tic_id": int(job["tic_id"]), "status": out["status"]}


def split_statistics(
    rows: pd.DataFrame,
    statistic: Callable[[list[bool], Mapping[str, Any]], dict[str, Any]],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the detection statistic per QLP cotrending category (information only)."""
    out = {}
    for category, group in rows.groupby("qlp_category", sort=True):
        detectable = group[group["expected_detectable"].astype(bool)]
        out[str(category)] = {
            "n_objects": len(group),
            "detection": statistic(list(detectable["recovered"].astype(bool)), cfg),
        }
    return out


def split_gate(
    rows: pd.DataFrame, z_by_object: Mapping[int, Mapping[str, float]], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return every gate statistic per QLP cotrending category (information only).

    ``rows``: the object table; ``z_by_object``: the z-scores of each fitted
    object by its row position. Per category: the detection statistic, the
    coverage and bias of each ``cfg`` parameter, and the duo containment, as
    ``golge.validation.gate.evaluate`` computes them for the whole fold. The
    verdict comes from the whole fold only.
    """
    rows = rows.reset_index(drop=True)
    return {
        str(category): _statistics(group, z_by_object, cfg)
        for category, group in rows.groupby("qlp_category", sort=True)
    }


def _statistics(
    group: pd.DataFrame, z_by_object: Mapping[int, Mapping[str, float]], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return every gate statistic of some objects; the index is the row position."""
    detectable = group[group["expected_detectable"].astype(bool)]
    fitted = [z_by_object[int(i)] for i in group.index if int(i) in z_by_object]
    z = {p: pd.Series([f[p] for f in fitted if p in f], dtype=float) for p in cfg["parameters"]}
    duo = duo_rows(group, cfg)
    return {
        "n_objects": len(group),
        "n_fitted": len(fitted),
        **gate.evaluate(
            list(detectable["recovered"].astype(bool)),
            z,
            list(duo["duo_contained"].astype(bool)),
            cfg,
        ),
    }


def subset_gate(
    rows: pd.DataFrame,
    z_by_object: Mapping[int, Mapping[str, float]],
    fit_status: Sequence[tuple[int, str]],
    keep: Sequence[bool],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the whole gate evaluated on the objects with ``keep`` true.

    ``rows``: the object table; ``z_by_object``: the z-scores of each fitted
    object by its row position; ``fit_status``: (row position, status) per fit
    job. The statistics, their split by QLP category, the convergence count
    and the verdict are those of ``gate-report`` for the whole fold, computed
    with the same functions on the kept objects only.
    """
    rows = rows.reset_index(drop=True)
    kept = rows[np.asarray(keep, dtype=bool)]
    result = _statistics(kept, z_by_object, cfg)
    result["split_by_qlp_cotrending_information_only"] = {
        str(category): _statistics(group, z_by_object, cfg)
        for category, group in kept.groupby("qlp_category", sort=True)
    }
    positions = {int(i) for i in kept.index}
    result["convergence"] = gate.convergence(
        [(str(rows.loc[i, "qlp_category"]), s) for i, s in fit_status if int(i) in positions], cfg
    )
    result["verdict"] = gate.verdict(result)
    if result["verdict"] == "inconclusive":
        result["passed"] = False
    return result


def joint_verdict(primary: str, clean: str) -> str:
    """Return the verdict of the gate from its two computations.

    ``primary``: all the fold's objects; ``clean``: without the objects whose
    host star was also in an earlier fold. The gate passes only if both pass;
    it fails if both fail; when the two differ, or either is inconclusive,
    the verdict is "inconclusive" (operator rule of 2026-12-02, ADR 0001).
    """
    return primary if primary == clean else "inconclusive"


def v2_result(  # noqa: PLR0913, PLR0917 - the sealed outputs and the rules that score them
    table: pd.DataFrame,
    z_by_object: Mapping[int, Mapping[str, float]],
    fit_status: Sequence[tuple[int, str]],
    shared: Sequence[bool],
    injected: Mapping[str, Any] | None,
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the gate version 2 statistics and verdict of one fold (proposal sections 2 to 7).

    ``table``: the sealed object table (v2 columns); ``z_by_object`` and
    ``fit_status``: the fits by row position; ``shared``: per object, whether
    its host star also hosts an object of an earlier fold; ``injected``: the
    injected-duo result of section 4 (``{"contained": [...]}``), needed only
    when fewer than ``duo_min_cases`` real duo cases count. With
    ``host_overlap = "exclude"`` the shared-host objects leave the scoring
    and are reported. Coverage and bias score single and duo fits only; the
    convergence count is over those fits. Everything else is reported, not
    scored.

    Raises
    ------
    ValueError
        Too few real duo cases and no injected-duo result.
    """
    table = table.reset_index(drop=True)
    exclude = str(cfg.get("host_overlap", "joint")) == "exclude"
    keep = np.array([not s for s in shared], dtype=bool) if exclude else np.ones(len(table), bool)
    kept = table[keep]
    positions = {int(i) for i in kept.index}
    kinds = {int(str(i)): str(k) for i, k in table["v2_matched_kind"].items()}
    scored = {i for i, _ in fit_status if i in positions and gate_v2.scored_fit(kinds.get(i, ""))}
    not_applicable = [str(p) for p in cfg.get("not_applicable", [])]
    z = {
        p: pd.Series(
            [z_by_object[i][p] for i in sorted(scored) if i in z_by_object and p in z_by_object[i]],
            dtype=float,
        )
        for p in cfg["parameters"]
        if p not in not_applicable
    }
    detectable = kept[kept["v2_expected_detectable"].astype(bool)]
    real = list(kept.loc[kept["v2_duo_counted"].astype(bool), "v2_duo_contained"].astype(bool))
    source = "real duo cases"
    contained = real
    if len(real) < int(cfg["duo_min_cases"]):
        if injected is None:
            msg = (
                f"{len(real)} real duo cases count, fewer than duo_min_cases "
                f"{int(cfg['duo_min_cases'])}: run gate-duo-injection for this fold first"
            )
            raise ValueError(msg)
        contained = [bool(c) for c in injected["contained"]]
        source = "injected duos into the fold's own stars (section 4 fallback)"
    result = gate.evaluate(list(detectable["v2_recovered"].astype(bool)), z, contained, cfg)
    for p in not_applicable:
        result["coverage"][p] = {
            "status": "not applicable",
            "reason": "no scored fit kind (single, duo) has this parameter",
            "tested_by": "duo_containment (section 4)" if p == "period_days" else None,
        }
    result["gate_version"] = 2
    result["duo_test_source"] = source
    result["real_duo_cases_reported"] = gate.duo_containment(real, cfg)
    result["convergence"] = gate.convergence(
        [(kinds.get(i, ""), s) for i, s in fit_status if i in scored], cfg
    )
    result["verdict"] = gate.verdict(result)
    result["passed"] = result["verdict"] == "passed"
    unscored = sorted(i for i, _ in fit_status if i in positions and i not in scored)
    result["reported_not_scored"] = {
        "periodic_fits": [
            {
                "object": str(table.loc[i, "name"]),
                **dict(z_by_object.get(i, {})),
                "period_status": gate_v2.PERIOD_NOT_VALIDATED,
            }
            for i in unscored
        ],
        "routes": {str(k): int(v) for k, v in kept["v2_route"].value_counts().items()},
        "detection_by_covered_epochs": {
            str(b): gate.detection(list(g["v2_recovered"].astype(bool)), cfg)
            for b, g in detectable.groupby("v2_covered_bin", sort=True)
        },
        "detection_at_information_factors": {
            column.removeprefix("v2_expected_detectable_at_"): gate.detection(
                list(kept.loc[kept[column].astype(bool), "v2_recovered"].astype(bool)), cfg
            )
            for column in kept.columns
            if column.startswith("v2_expected_detectable_at_")
        },
        "host_overlap": {
            "rule": "exclude" if exclude else "joint",
            "objects_on_shared_hosts": int(sum(bool(x) for x in shared)),
            "excluded_objects": [str(n) for n in table.loc[~keep, "name"]],
        },
    }
    return result
