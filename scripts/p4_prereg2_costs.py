"""What the rules of pre-registration 2 cost, measured on development data (its A8).

Usage: python scripts/p4_prereg2_costs.py a1|a2-plan|a2-run|a2-measure|a4|a5|a7

The rules: docs/preregistration-2.md, Part A; their values:
configs/exploratory.toml [prereg2.*]; the rule code:
``golge.campaign.prereg2``. Everything here reads development data only
(campaigns 1 and 2, the injection campaign, the triage recovery's events,
gate fold 1, and TIC 284992028 of campaign 17 for A1's development check);
nothing reads campaign 21 on or gate fold 2. Outputs go to
``<data>/prereg2_costs/``. Everything is exploratory, validation
incomplete, and synthetic where it says so; nothing is a detection.

- ``a1``: the edge rule v2 and its fallback on the triage recovery's
  measured events (``triage_recovery/events.parquet``), with the stars'
  fetched points; the share newly set by short gaps alone among the
  planet-sized events, and TIC 284992028's event.
- ``a2-plan``, ``a2-run``, ``a2-measure``: a new injection, one planet with
  exactly three covered transits per star (:func:`draw_three`) into
  ``three_transit_stars_per_campaign`` stars of each of campaigns 1 and 2,
  drawn as the triage recovery draws them; searched with the campaign
  search, unchanged, into ``prereg2_costs/a2/<campaign>/``; then, for every
  planet whose three transits promoted TCEs recover, the A2 classification
  of the star's table (the injected planet's TCEs plus the star's observed
  promoted TCEs, as the triage recovery builds it). TIC 207363637 is
  classed as the development check (campaign 7's triage table).
- ``a4``: T3 (the vetting's own fit and settings, ``scripts/p3_vetting.py``)
  on ``cost_sample`` recovered, planet-sized injected single events drawn
  with ``cost_seed`` from the triage recovery's events, each fitted on the
  star's points with its injected transit; the share that T3 v2's width
  condition alone makes INCONCLUSIVE (factor 3 and its fallback 4), and the
  coverage condition. Resumable (``a4_fits.jsonl``); ``--limit N`` fits at
  most N new events. Not to be run during a search (memory).
- ``a5``: T7 on the host stars of gate fold 1's confirmed planets (archive
  confirmed planets and TOIs dispositioned CP or KP; ``fold1.parquet``
  only, fold 2 is not read). Gaia DR3 and DR4 are queried once into
  ``a5_gaia.json`` (a snapshot, reused when present); each planet's event is
  its transit nearest the middle of the host's observed TESS sectors.
- ``a7``: the rate limit (``paper/scripts/rate_limit.py``) for radius ratios
  in (0.05, 0.1], with that bin's own injected efficiency and its keep rate
  measured on its own recovered planet-sized events, beside the main limit
  recomputed unchanged. Reported, never instead of the main limit.
"""

import importlib
import importlib.util
import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign import prereg2
from golge.campaign.explore import active_reasons, campaign_config
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.data.atomic import write_text
from golge.paths import data_dir
from golge.validation.injection import Injection, Star, clopper_pearson, duration_days

SCRIPTS = Path(__file__).resolve().parent
LABEL = "exploratory, validation incomplete; development data only"
# TIC 284992028 (campaign 17, read from the local copy of the TIKE data).
DEV_CHECK_A1: dict[str, Any] = {
    "root": Path.home() / "Desktop" / "10-Golge" / "golge-paper-data" / "campaigns" / "campaign-17",
    "tic_id": 284992028,
    "t0_btjd": 3266.5937638888186,
    "duration_days": 0.0520833333333333,
}


# TIC 207363637 (campaign 7): its promoted TCEs in the campaign's triage table.
DEV_CHECK_A2: dict[str, Any] = {
    "table": Path.home()
    / "Desktop"
    / "10-Golge"
    / "golge-paper-data"
    / "previews"
    / "campaign-7"
    / "triage"
    / "triage_tces.csv",
    "tic_id": 207363637,
}


def script(name: str) -> ModuleType:
    """Return a script of this directory as a module."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    if spec is None or spec.loader is None:
        msg = f"cannot load scripts/{name}.py"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def out_root() -> Path:
    """Return ``<data>/prereg2_costs`` (created)."""
    root = data_dir() / "prereg2_costs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def share(k: int, n: int) -> dict[str, Any]:
    """Return a count, its total, the share and its 95 % interval (Clopper-Pearson)."""
    low, high = clopper_pearson(k, n) if n else (float("nan"), float("nan"))
    return {
        "k": int(k),
        "n": int(n),
        "share": k / n if n else float("nan"),
        "low": float(low),
        "high": float(high),
    }


def epochs_of(row: Mapping[str, Any]) -> list[float]:
    """Return a recovered single's or duo's event times."""
    second = pd.to_numeric(pd.Series([row.get("t0_2_btjd")]), errors="coerce").iloc[0]
    out = [float(row["t0_btjd"])]
    if str(row["kind"]) == "duo" and np.isfinite(second):
        out.append(float(second))
    return out


def a1() -> None:
    """Measure A1 on the triage recovery's events; write a1_events.parquet and a1.json."""
    cfg = campaign_config()
    stage1, rule = cfg["triage"]["edge"], load_config("exploratory")["prereg2"]["edge"]
    triage = script("p3_campaign_triage")
    events = pd.read_parquet(data_dir() / "triage_recovery" / "events.parquet")
    base = events[events["passes_novelty"].astype(bool)].reset_index(drop=True)
    rows = []
    for key, group in base.groupby(["source", "tic_id"], sort=True):
        source, tic = str(key[0]), int(str(key[1]))
        points, chosen = triage.load_star(campaign_dir(source), tic)
        for index, event in group.iterrows():
            cols = prereg2.event_edge_v2(
                points,
                chosen,
                epochs_of({str(k): v for k, v in event.items()}),
                float(event["duration_days"]),
                stage1,
                rule,
            )
            rows.append({"index": index, **cols})
    edges = pd.DataFrame(rows).set_index("index").sort_index()
    table = base.join(edges)
    table.to_parquet(out_root() / "a1_events.parquet", index=False)

    in_force = [c for c, _ in active_reasons(cfg["triage"])]
    others = table[[c for c in in_force if c != "triage_edge"]].astype(bool).any(axis=1)
    planet = ~(table["companion_radius_rjup"] > float(cfg["triage"]["depth"]["max_radius_rjup"]))
    agree = int((table["edge_stage1"] == table["triage_edge"].astype(bool)).sum())
    level = rule

    def measured(column: str) -> dict[str, Any]:
        new = table[column] & ~table["edge_stage1"]
        alone = new & ~others
        return {
            "set": share(int(table[column].sum()), len(table)),
            "newly_set": share(int(new.sum()), len(table)),
            "newly_set_alone_among_planet_sized": share(
                int((alone & planet).sum()), int(planet.sum())
            ),
            "newly_set_alone_all": share(int(alone.sum()), len(table)),
        }

    result: dict[str, Any] = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "events": len(table),
        "planet_sized": int(planet.sum()),
        "stage1_edge_recomputed_agrees_with_stored": f"{agree} of {len(table)}",
        "stage1": share(int(table["edge_stage1"].sum()), len(table)),
        "rule": measured("edge_v2"),
        "fallback": measured("edge_v2_fallback"),
    }
    main = result["rule"]["newly_set_alone_among_planet_sized"]
    result["rule_within_the_level"] = bool(
        main["share"] <= float(level["accept_max_share"])
        and main["high"] <= float(level["accept_max_upper"])
    )
    result["adopted"] = "rule" if result["rule_within_the_level"] else "fallback"
    check = DEV_CHECK_A1
    points, chosen = triage.load_star(Path(str(check["root"])), int(check["tic_id"]))
    result["development_check_tic284992028"] = prereg2.event_edge_v2(
        points,
        chosen,
        [float(check["t0_btjd"])],
        float(check["duration_days"]),
        stage1,
        rule,
    )
    write_text(out_root() / "a1.json", json.dumps(result, indent=2, default=float))
    print(json.dumps(result, indent=2, default=float))


THREE_VARIANT = "inj-three-00"
THREE_STREAM = 3


def draw_three(star: Star, cfg: Mapping[str, Any], rng: np.random.Generator) -> Injection | None:
    """Return one planet with exactly three covered transits on the star's data, or None.

    As ``golge.validation.injection.draw_duos``: two good cadences drawn
    uniformly (any seasons) and a period that divides their separation,
    nearest a log-uniform draw over the injection range. A draw is kept when
    exactly three epochs are covered (``duo_epoch_coverage``) and no other
    epoch touches a good cadence. Radius ratio and impact as the grid.
    """
    coverage = star.coverage
    if coverage is None or coverage.time.size < 2:  # noqa: PLR2004 - two cadences
        return None
    p_min, p_max = float(cfg["period_min_days"]), float(cfg["period_max_days"])
    need = float(cfg["duo_epoch_coverage"])
    span = (float(np.min(star.time)), float(np.max(star.time)))
    for _ in range(5000):
        i, j = (int(x) for x in rng.integers(coverage.time.size, size=2))
        first, second = sorted((float(coverage.time[i]), float(coverage.time[j])))
        gap = second - first
        n_lo, n_hi = max(int(np.ceil(gap / p_max)), 1), int(np.floor(gap / p_min))
        if n_hi < n_lo:
            continue
        target = float(np.exp(rng.uniform(np.log(p_min), np.log(p_max))))
        period = gap / int(np.clip(round(gap / target), n_lo, n_hi))
        k = float(rng.uniform(float(cfg["radius_ratio_min"]), float(cfg["radius_ratio_max"])))
        b = float(rng.uniform(0.0, 1.0))
        d = duration_days(period, k, b, star.density_g_cm3)
        if not np.isfinite(d):
            continue
        m = np.arange(np.ceil((span[0] - first) / period), np.floor((span[1] - first) / period) + 1)
        epochs = tuple(float(first + n * period) for n in m)
        shares = [coverage.fraction(e, d) for e in epochs]
        covered = [e for e, f in zip(epochs, shares, strict=True) if f >= need]
        touched = [e for e, f in zip(epochs, shares, strict=True) if f > 0]
        if len(covered) != 3 or len(touched) != 3:  # noqa: PLR2004 - three transits
            continue
        return Injection(
            star.tic_id,
            "three",
            period,
            epochs[0],
            k,
            b,
            d,
            epochs,
            star.limb_darkening[0],
            star.limb_darkening[1],
            data_epochs=tuple(covered),
        )
    return None


def a2_root() -> Path:
    """Return ``<data>/prereg2_costs/a2``."""
    return out_root() / "a2"


def a2_jobs(root: Path, tics: list[int], target: Path) -> list[dict[str, Any]]:
    """Return the three-transit jobs of the drawn stars of one campaign.

    The star preparation of ``p3_triage_recovery.campaign_jobs`` (the
    campaign's observed jobs, density, limb darkening, coverage); one
    injection per star from its own stream ``[seed, tic, 3]``.
    """
    from golge import cli  # noqa: PLC0415
    from golge.catalog import claret  # noqa: PLC0415
    from golge.search.pipeline import stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import to_payload  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        star_parameters,
    )

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    cfg, ld_cfg = validation["injection"], validation["limb_darkening"]
    seed = int(load_config("exploratory")["prereg2"]["repeating"]["three_transit_seed"])
    wanted = {int(t) for t in tics}
    base_jobs = [j for j in cli._validation_jobs(root)[0] if int(j["tic_id"]) in wanted]  # noqa: SLF001
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    cfgs = (load_config("search"), detrend_cfg)
    digest = cli._validation_digest(root, THREE_VARIANT)  # noqa: SLF001
    out = []
    for job in base_jobs:
        tic = int(job["tic_id"])
        try:
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
        except LimbDarkeningError:
            continue
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        radius_cm = float(stellar["radius_rsun"]) * 6.957e10
        density = float(stellar["mass_msun"]) * 1.98847e33 / (4.0 / 3.0 * np.pi * radius_cm**3)
        time_btjd = pd.read_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
        )["time_btjd"].to_numpy(dtype=float)
        coverage = cli._star_coverage(job, cfgs).coverage  # noqa: SLF001
        star = Star(tic, time_btjd, density, (coefficients.u1, coefficients.u2), coverage)
        injection = draw_three(star, cfg, np.random.default_rng([seed, tic, THREE_STREAM]))
        if injection is None:
            continue
        out.append(
            {
                **job,
                "variant": THREE_VARIANT,
                "search_variant": "observed",
                "step": "injection",
                "injections": [to_payload(injection)],
                "synthetic": True,
                "config_hash": digest,
                "out_dir": str(target / "search" / THREE_VARIANT),
                "log_dir": str(target / "logs"),
            }
        )
    return out


def a2_plan() -> None:
    """Draw the stars of campaigns 1 and 2 and write their three-transit jobs."""
    recovery = script("p3_triage_recovery")
    rec_cfg = campaign_config()["triage"]["recovery"]
    rule = load_config("exploratory")["prereg2"]["repeating"]
    for index, name in enumerate(rec_cfg["campaigns"]):
        root = campaign_dir(str(name))
        target = a2_root() / str(name)
        target.mkdir(parents=True, exist_ok=True)
        eligible = recovery.searched_stars(root, float(rec_cfg["max_search_seconds"]))
        tics = recovery.draw_stars(
            eligible,
            int(rule["three_transit_stars_per_campaign"]),
            int(rule["three_transit_seed"]),
            index,
        )
        jobs = a2_jobs(root, tics, target)
        write_text(target / "jobs.json", json.dumps(jobs, default=str))
        print(
            f"{name}: {len(eligible)} eligible, {len(tics)} drawn, {len(jobs)} with a "
            f"three-transit planet -> {target / 'jobs.json'}",
            flush=True,
        )


def a2_run() -> None:
    """Search the three-transit jobs (resumable); the campaign search, unchanged."""
    from golge.campaign.runner import run_jobs, worker_plan  # noqa: PLC0415
    from golge.campaign.store import record_run  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    workers = worker_plan(load_config("runtime")["campaign"])
    failed = 0
    for name in campaign_config()["triage"]["recovery"]["campaigns"]:
        target = a2_root() / str(name)
        jobs = json.loads((target / "jobs.json").read_text(encoding="utf-8"))
        record_run(target, "prereg2 A2 three-transit run")
        outcomes = run_jobs(search_star, jobs, target / "manifest.duckdb", workers)
        failed += sum(o["status"] != "done" for o in outcomes)
        print(
            f"{name}: {len(jobs)} jobs, {len(outcomes)} run now, {failed} failed so far", flush=True
        )
    if failed:
        raise SystemExit(1)


def matched_rows(
    injection: Injection, promoted: pd.DataFrame, fraction: float
) -> tuple[pd.DataFrame, int]:
    """Return the promoted TCEs at the planet's covered transits, and how many transits they reach.

    A TCE reaches a transit when one of its event times (a single's, a duo's
    two, a periodic TCE's epochs over the data) is within ``fraction`` of the
    injected duration.
    """
    tol = fraction * float(injection.duration_days)
    if promoted.empty:
        return promoted, 0
    hit = np.zeros(len(promoted), dtype=bool)
    reached = set()
    for row, (_, tce) in enumerate(promoted.iterrows()):
        times = [float(tce["t0_btjd"])]
        second = pd.to_numeric(pd.Series([tce.get("t0_2_btjd")]), errors="coerce").iloc[0]
        if np.isfinite(second):
            times.append(float(second))
        period = pd.to_numeric(pd.Series([tce.get("period_days")]), errors="coerce").iloc[0]
        for i, epoch in enumerate(injection.data_epochs):
            near = [abs(t - epoch) for t in times]
            if str(tce["kind"]) == "periodic" and np.isfinite(period) and period > 0:
                cycles = np.round((epoch - times[0]) / period)
                near.append(abs(times[0] + cycles * period - epoch))
            if min(near) < tol:
                hit[row] = True
                reached.add(i)
    return promoted[hit], len(reached)


def classify(
    table: pd.DataFrame, points: pd.DataFrame, chosen: Mapping[int, str], rule: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the A2 classification of a star's promoted table."""
    if (table["kind"].astype(str) == "periodic").any():
        return {"applies": True, "consistent": False, "reason": "periodic TCE", "period": np.nan}
    events = prereg2.star_events(table)
    clean = points[points["quality"] == 0]["time_btjd"]
    span = (float(clean.min()), float(clean.max()))
    out = prereg2.repeating_consistency(events, prereg2.star_coverage(points, chosen), span, rule)
    return {**out, "events": len(events)}


def a2_measure() -> None:
    """Classify every recovered three-transit planet; write a2_events.parquet and a2.json."""
    from golge.validation.injection import from_payload  # noqa: PLC0415

    recovery = script("p3_triage_recovery")
    triage = script("p3_campaign_triage")
    exploratory = load_config("exploratory")
    rule = exploratory["prereg2"]["repeating"]
    radius_max = float(campaign_config()["triage"]["depth"]["max_radius_rjup"])
    fraction = float(load_config("validation")["injection"]["match_duration_fraction"])
    rows = []
    counts: dict[str, dict[str, int]] = {}
    for name in campaign_config()["triage"]["recovery"]["campaigns"]:
        root = campaign_dir(str(name))
        stellar = pd.read_parquet(root / "tic_params.parquet").set_index("ID")
        stellar.index = stellar.index.astype(int)
        jobs = json.loads((a2_root() / str(name) / "jobs.json").read_text(encoding="utf-8"))
        tally = {"planets": len(jobs), "searched": 0, "three reached": 0}
        for job in jobs:
            tic = int(job["tic_id"])
            path = Path(str(job["out_dir"])) / f"tic{tic}_tces.parquet"
            if not path.is_file():
                continue
            tally["searched"] += 1
            injection = from_payload(job["injections"][0])
            found, reached = matched_rows(injection, recovery.promoted_of(path), fraction)
            row: dict[str, Any] = {
                "source": str(name),
                "tic_id": tic,
                "period_days": float(injection.period_days),
                "radius_ratio": float(injection.radius_ratio),
                "duration_days": float(injection.duration_days),
                "transits_reached": reached,
                "kinds": ",".join(sorted(found["kind"].astype(str))) if len(found) else "",
                "synthetic": True,
            }
            radius = float(stellar["rad"].get(tic, np.nan))
            row["companion_radius_rjup"] = (
                float(injection.radius_ratio) * radius * 9.731 if np.isfinite(radius) else np.nan
            )
            if reached == 3:  # noqa: PLR2004 - three transits
                tally["three reached"] += 1
                observed = recovery.promoted_of(
                    root / "search" / "observed" / f"tic{tic}_tces.parquet"
                )
                table = pd.concat([found, observed], ignore_index=True)
                points, chosen = triage.load_star(root, tic)
                row.update(classify(table, points, chosen, rule))
                row["observed_promoted"] = len(observed)
            rows.append(row)
        counts[str(name)] = tally
    table = pd.DataFrame(rows)
    table.to_parquet(out_root() / "a2_events.parquet", index=False)
    done = table[table["transits_reached"] == 3]  # noqa: PLR2004 - three transits
    planet = done[~(done["companion_radius_rjup"] > radius_max)]
    consistent = planet["consistent"].astype(bool)
    result: dict[str, Any] = {
        "label": LABEL + "; synthetic (injected transits)",
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "counts": counts,
        "reached_by_number_of_transits": {
            str(k): int(v) for k, v in table["transits_reached"].value_counts().sort_index().items()
        },
        "consistent_among_planet_sized": share(int(consistent.sum()), len(planet)),
        "reasons_among_planet_sized": {
            str(k): int(v) for k, v in planet.loc[~consistent, "reason"].value_counts().items()
        },
        "kinds_among_planet_sized": {
            str(k): int(v) for k, v in planet["kinds"].value_counts().items()
        },
    }
    without = planet[planet["observed_promoted"] == 0]
    result["consistent_among_planet_sized_without_observed_tces"] = share(
        int(without["consistent"].astype(bool).sum()), len(without)
    )
    level = float(rule["accept_min_consistent"])
    result["within_the_level"] = bool(result["consistent_among_planet_sized"]["share"] >= level)
    result["adopted"] = "rule" if result["within_the_level"] else "fallback"
    result["development_check_tic207363637"] = dev_check_a2(rule)
    write_text(out_root() / "a2.json", json.dumps(result, indent=2, default=float))
    print(json.dumps(result, indent=2, default=float))


def dev_check_a2(rule: Mapping[str, Any]) -> dict[str, Any]:
    """Return the A2 conditions 1 to 3 for TIC 207363637 (campaign 7's triage table).

    Its light curve is not on this machine (the local TIKE copy keeps the
    previews, not campaign 7's points), so the missed-epoch condition (4) is
    not tested here; the rule is run with no coverage and says so.
    """
    tic = int(DEV_CHECK_A2["tic_id"])
    tces = pd.read_csv(Path(str(DEV_CHECK_A2["table"])), low_memory=False)
    star = tces[tces["tic_id"] == tic]
    events = prereg2.star_events(star)
    times = [e.t0 for e in events]
    out = prereg2.repeating_consistency(events, lambda _t, _d: 0.0, (min(times), max(times)), rule)
    return {
        **out,
        "promoted_tces": len(star),
        "kinds": ",".join(sorted(star["kind"].astype(str))),
        "events": [{"t0": e.t0, "depth": e.depth, "duration": e.duration} for e in events],
        "missed_epoch_condition": "not tested: the light curve is not on this machine",
    }


def recovery_injections() -> dict[tuple[str, int, str], list[Injection]]:
    """Return the triage recovery's injections by (source, TIC, variant)."""
    from golge.validation.injection import from_payload  # noqa: PLC0415

    recovery = script("p3_triage_recovery")
    sources = [
        (
            str(name),
            json.loads(
                (data_dir() / "triage_recovery" / str(name) / "jobs.json").read_text(
                    encoding="utf-8"
                )
            ),
        )
        for name in campaign_config()["triage"]["recovery"]["campaigns"]
    ]
    sources.append((recovery.INJECTION_CAMPAIGN, recovery.injection_campaign_jobs()))
    return {
        (name, int(job["tic_id"]), str(job["variant"])): [
            from_payload(p) for p in job.get("injections") or []
        ]
        for name, jobs in sources
        for job in jobs
    }


def a4_sample() -> pd.DataFrame:
    """Return A4's events: recovered, planet-sized injected singles, drawn with ``cost_seed``."""
    cfg = load_config("exploratory")["prereg2"]["t3"]
    radius_max = float(campaign_config()["triage"]["depth"]["max_radius_rjup"])
    events = pd.read_parquet(data_dir() / "triage_recovery" / "events.parquet")
    base = events[events["passes_novelty"].astype(bool)]
    singles = base[(base["mode"] == "single") & ~(base["companion_radius_rjup"] > radius_max)]
    ordered = singles.sort_values(["source", "tic_id", "variant", "injected_epoch"])
    return ordered.sample(
        n=int(cfg["cost_sample"]), random_state=int(cfg["cost_seed"])
    ).reset_index(drop=True)


def a4_fit(
    event: Mapping[str, Any],
    injections: Mapping[tuple[str, int, str], list[Injection]],
    vetting: ModuleType,
) -> dict[str, Any]:
    """Return T3 and T3 v2 for one injected single event."""
    from golge.vetting import shape  # noqa: PLC0415

    recovery = script("p3_triage_recovery")
    triage = script("p3_campaign_triage")
    vcfg = vetting.cfg_vetting()
    rule = load_config("exploratory")["prereg2"]["t3"]
    source, tic = str(event["source"]), int(event["tic_id"])
    epoch = float(event["injected_epoch"])
    injection = next(
        i
        for i in injections[source, tic, str(event["variant"])]
        if abs(float(i.t0_btjd) - epoch) < 1e-6  # noqa: PLR2004 - the same float
    )
    root = campaign_dir(source)
    points, chosen = triage.load_star(root, tic)
    with_signal = recovery.injected_points(points, injection)
    stellar = pd.read_parquet(root / "tic_params.parquet").set_index("ID")
    stellar.index = stellar.index.astype(int)
    row = {str(k): v for k, v in stellar.loc[tic].to_dict().items()}
    t0, t14 = float(event["t0_btjd"]), float(event["duration_days"])
    star = vetting.Star(tic, row, {}, "", source, with_signal, chosen, "injected (synthetic)")
    nearest = int(np.argmin(np.abs(with_signal["time_btjd"].to_numpy(dtype=float) - t0)))
    sector = int(with_signal["sector"].to_numpy()[nearest])
    one = vetting.Event(1, t0, sector, chosen.get(sector, ""))
    data = vetting.fit_data(star, one, t14, vcfg)
    started = datetime.now(UTC)
    fitted = shape.fit(data, vetting.fit_star(star), {"t0_btjd": t0, "duration_days": t14}, vcfg)
    seconds = (datetime.now(UTC) - started).total_seconds()
    stage1, reason = shape.verdict(fitted, vcfg)
    radius = [fitted.radius_rjup_p2_5, fitted.radius_rjup_p97_5]
    cover = prereg2.t3_side_coverage(
        data.time, t0, t14, data.cadence_days, rule, float(vcfg["fit_window_t14"])
    )
    factor, fallback = (
        float(rule["max_radius_width_factor"]),
        float(rule["fallback_radius_width_factor"]),
    )
    return {
        "source": source,
        "tic_id": tic,
        "variant": str(event["variant"]),
        "injected_epoch": epoch,
        "injected_radius_ratio": float(injection.radius_ratio),
        "injected_duration_days": float(injection.duration_days),
        "t0_btjd": t0,
        "duration_days": t14,
        "points": len(data.time),
        "seconds": seconds,
        "t3_stage1": stage1,
        "t3_stage1_reason": reason,
        "radius_rjup_p2_5": radius[0],
        "radius_rjup_p50": fitted.percentiles["radius_rjup"][1],
        "radius_rjup_p97_5": radius[1],
        "width_ratio": radius[1] / radius[0] if radius[0] > 0 else float("inf"),
        "t3_width_only_factor3": prereg2.t3_v2(stage1, radius, coverage_ok=True, factor=factor)[0],
        "t3_width_only_factor4": prereg2.t3_v2(stage1, radius, coverage_ok=True, factor=fallback)[
            0
        ],
        "t3_v2_factor3": prereg2.t3_v2(
            stage1, radius, coverage_ok=cover["coverage_ok"], factor=factor
        )[0],
        **{f"cover_{k}": v for k, v in cover.items()},
        "synthetic": True,
    }


def a4() -> None:
    """Fit A4's events (resumable) and write a4.json."""
    limit = int(sys.argv[3]) if len(sys.argv) == 4 and sys.argv[2] == "--limit" else None  # noqa: PLR2004
    vetting = script("p3_vetting")
    sample = a4_sample()
    path = out_root() / "a4_fits.jsonl"
    done = (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        if path.is_file()
        else []
    )
    seen = {(d["source"], d["tic_id"], d["variant"], d["injected_epoch"]) for d in done}
    injections = recovery_injections()
    fitted = 0
    for _, event in sample.iterrows():
        key = (
            str(event["source"]),
            int(event["tic_id"]),
            str(event["variant"]),
            float(event["injected_epoch"]),
        )
        if key in seen:
            continue
        if limit is not None and fitted >= limit:
            break
        row = a4_fit({str(k): v for k, v in event.items()}, injections, vetting)
        with path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(json.dumps(row, default=float) + "\n")
        done.append(row)
        fitted += 1
        print(
            f"{len(done)} of {len(sample)}: TIC {key[1]} {row['t3_stage1']} -> "
            f"{row['t3_width_only_factor3']} ({row['seconds']:.0f} s)",
            flush=True,
        )
    if len(done) < len(sample):
        print(f"{len(done)} of {len(sample)} fitted; run again to continue")
        return
    rule = load_config("exploratory")["prereg2"]["t3"]
    table = pd.DataFrame(done)
    passed = table["t3_stage1"] == "PASS"
    width3 = passed & (table["t3_width_only_factor3"] == "INCONCLUSIVE")
    width4 = passed & (table["t3_width_only_factor4"] == "INCONCLUSIVE")
    level = float(rule["accept_max_width_inconclusive"])
    result: dict[str, Any] = {
        "label": LABEL + "; synthetic (injected transits)",
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "events": len(table),
        "t3_stage1": {str(k): int(v) for k, v in table["t3_stage1"].value_counts().items()},
        "inconclusive_by_width_alone_factor3": share(int(width3.sum()), len(table)),
        "inconclusive_by_width_alone_factor4": share(int(width4.sum()), len(table)),
        "coverage_condition_fails": share(
            int((~table["cover_coverage_ok"].astype(bool)).sum()), len(table)
        ),
        "coverage_fails_among_stage1_pass": share(
            int((passed & ~table["cover_coverage_ok"].astype(bool)).sum()), int(passed.sum())
        ),
        "t3_v2_factor3": {str(k): int(v) for k, v in table["t3_v2_factor3"].value_counts().items()},
        "width_ratio_percentiles_5_25_50_75_95": [
            float(v)
            for v in np.nanpercentile(
                table["width_ratio"].replace(np.inf, np.nan), [5, 25, 50, 75, 95]
            )
        ],
        "fit_seconds_median": float(table["seconds"].median()),
    }
    result["factor3_within_the_level"] = bool(
        result["inconclusive_by_width_alone_factor3"]["share"] <= level
    )
    result["adopted_factor"] = (
        float(rule["max_radius_width_factor"])
        if result["factor3_within_the_level"]
        else float(rule["fallback_radius_width_factor"])
    )
    write_text(out_root() / "a4.json", json.dumps(result, indent=2, default=float))
    print(json.dumps(result, indent=2, default=float))


GATE = "gate"
# Gaia two-body orbits give t_periastron in days from their reference epoch:
# J2016.0 (BJD 2457389.0) in DR3, J2017.5 (BJD 2457936.875) in DR4, as
# paper/scripts/dr4_extra.py reads DR4.
DR3_REF_BTJD = 389.0
DR4_REF_BTJD = 936.875
ORBIT_COLUMNS = (
    "source_id, solution_type, period, period_error, t_periastron, t_periastron_error, "
    "eccentricity, eccentricity_error, arg_periastron, arg_periastron_error, "
    "semi_amplitude_primary, semi_amplitude_primary_error"
)
A5_TABLES = {
    "dr3_source": (
        "gaiadr3.gaia_source",
        "source_id, ruwe, rv_nb_transits, rv_chisq_pvalue, rv_renormalised_gof",
    ),
    "dr3_orbit": (
        "gaiadr3.nss_two_body_orbit",
        ORBIT_COLUMNS.replace("solution_type", "nss_solution_type AS solution_type"),
    ),
    "dr3_acceleration": (
        "gaiadr3.nss_acceleration_astro",
        "source_id, nss_solution_type AS solution_type",
    ),
    "dr3_masses": ("gaiadr3.binary_masses", "source_id, m2_lower, m2_upper"),
    "dr4_source": ("gaiadr4.gaia_source", "source_id, ruwe"),
    "dr4_rvs": (
        "gaiadr4.all_source_rvs",
        "source_id, rv_nb_transits, rv_chisq_pvalue, rv_renormalised_gof",
    ),
    "dr4_orbit": ("gaiadr4.nss_two_body_orbit", ORBIT_COLUMNS),
    "dr4_acceleration": ("gaiadr4.nss_acceleration_astro", "source_id, solution_type"),
    "dr4_masses": ("gaiadr4.nss_masses", "source_id, m2_lower, m2_upper"),
    "dr4_eb": ("gaiadr4.vari_eclipsing_binary", "source_id"),
}


def a5_hosts() -> pd.DataFrame:
    """Return gate fold 1's confirmed planets (components a and b), one row per planet."""
    fold = pd.read_parquet(campaign_dir(GATE) / "fold1.parquet")
    return fold[fold["component"].isin(["a", "b"])].reset_index(drop=True)


def gaia_rows(url: str, table: str, columns: str, ids: list[int]) -> list[dict[str, Any]]:
    """Return a Gaia table's rows for the given sources (queried in chunks of 200)."""
    from golge.catalog.tap import run_query  # noqa: PLC0415

    rows: list[dict[str, Any]] = []
    for start in range(0, len(ids), 200):
        chunk = ", ".join(str(i) for i in ids[start : start + 200])
        adql = f"SELECT {columns} FROM {table} WHERE source_id IN ({chunk})"  # noqa: S608 - fixed names, numbers only
        frame = run_query(url, adql).to_pandas()
        rows += [
            {
                str(k): (
                    None
                    if pd.isna(v)
                    else (
                        v.decode()
                        if isinstance(v, bytes)
                        else v.item()
                        if hasattr(v, "item")
                        else v
                    )
                )
                for k, v in r.items()
            }
            for r in frame.to_dict("records")
        ]
    return rows


def a5_snapshot(hosts: pd.DataFrame) -> dict[str, Any]:
    """Return the Gaia snapshot of the hosts: written once to a5_gaia.json, then reused."""
    path = out_root() / "a5_gaia.json"
    if path.is_file():
        return dict(json.loads(path.read_text(encoding="utf-8")))
    from golge.catalog.gaia import gaia_from_config, match_dr2_to_dr3  # noqa: PLC0415
    from golge.catalog.tap import run_query  # noqa: PLC0415
    from golge.catalog.tic import tic_from_config  # noqa: PLC0415

    tics = sorted({int(t) for t in hosts["tic_id"]})
    tic = tic_from_config().fetch_by_ids(tics)
    rows = {int(r["ID"]): r for r in tic.to_pandas().to_dict("records")}
    gaia = gaia_from_config()
    dr2 = {t: int(r["GAIA"]) for t, r in rows.items() if pd.notna(r.get("GAIA"))}
    found = match_dr2_to_dr3(gaia, list(dr2.values())).to_pandas()
    dr3_by_dr2 = dict(
        zip(
            found["dr2_source_id"].astype("int64"),
            found["dr3_source_id"].astype("int64"),
            strict=True,
        )
    )
    dr3 = {t: int(dr3_by_dr2[d]) for t, d in dr2.items() if d in dr3_by_dr2}
    ids3 = sorted(set(dr3.values()))
    match = pd.concat(
        [
            run_query(
                gaia.tap_url,
                "SELECT source_id, dr3_source_id, angular_distance FROM gaiadr4.dr3_neighbourhood "  # noqa: S608 - numbers only
                f"WHERE dr3_source_id IN ({', '.join(str(i) for i in ids3[s : s + 200])})",
            ).to_pandas()
            for s in range(0, len(ids3), 200)
        ]
    )
    match = match.sort_values("angular_distance").drop_duplicates("dr3_source_id")
    dr4_by_dr3 = dict(
        zip(match["dr3_source_id"].astype("int64"), match["source_id"].astype("int64"), strict=True)
    )
    dr4 = {t: int(dr4_by_dr3[d]) for t, d in dr3.items() if d in dr4_by_dr3}
    tables = {
        name: gaia_rows(
            gaia.tap_url,
            table,
            columns,
            ids3 if name.startswith("dr3") else sorted(set(dr4.values())),
        )
        for name, (table, columns) in A5_TABLES.items()
    }
    snapshot = {
        "label": LABEL,
        "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "tap_url": gaia.tap_url,
        "tic_mass": {
            str(t): (None if pd.isna(r.get("mass")) else float(r["mass"])) for t, r in rows.items()
        },
        "dr3": {str(t): s for t, s in dr3.items()},
        "dr4": {str(t): s for t, s in dr4.items()},
        "tables": tables,
    }
    write_text(path, json.dumps(snapshot, indent=1, default=str))
    return snapshot


def event_time(planet: Mapping[str, Any], spans: Mapping[int, tuple[float, float]]) -> float:
    """Return the planet's transit nearest the middle of its host's observed TESS sectors."""
    sectors = [int(s) for s in planet["observed_sectors"] if int(s) in spans]
    middle = float(np.mean([0.5 * sum(spans[s]) for s in sectors])) if sectors else 2000.0
    period, t0 = float(planet["period_days"]), float(planet["t0_btjd"])
    return t0 + float(np.round((middle - t0) / period)) * period


def host_orbits(
    source: int | None, release: str, snap: Mapping[str, Any], m1: float
) -> list[prereg2.Orbit]:
    """Return a source's two-body orbits as T7 reads them, with their minimum companion mass.

    SB1-type orbits: the mass function with the TIC mass. Otherwise the
    release's mass table (m2_lower). NaN when neither gives one.
    """
    if source is None:
        return []
    import math  # noqa: PLC0415

    from scipy.optimize import brentq  # noqa: PLC0415

    tables = snap["tables"]
    masses = [r for r in tables[f"{release}_masses"] if int(r["source_id"]) == source]
    ref = DR3_REF_BTJD if release == "dr3" else DR4_REF_BTJD
    out = []
    for r in (r for r in tables[f"{release}_orbit"] if int(r["source_id"]) == source):

        def num(key: str, r: Mapping[str, Any] = r) -> float:
            value = r.get(key)
            return float(value) if value is not None else float("nan")

        m2 = float("nan")
        k, e, period = num("semi_amplitude_primary"), num("eccentricity"), num("period")
        e0 = 0.0 if not np.isfinite(e) else e
        if np.isfinite(k) and np.isfinite(period) and np.isfinite(m1):
            f = (
                period
                * 86400
                * (abs(k) * 1e3) ** 3
                * (1 - e0**2) ** 1.5
                / (2 * math.pi * 6.674e-11)
                / 1.98847e30
            )
            m2 = float(brentq(lambda m, f=f: m**3 / (m1 + m) ** 2 - f, 1e-6, 100.0))
        elif masses and masses[0].get("m2_lower") is not None:
            m2 = float(masses[0]["m2_lower"])
        omega = num("arg_periastron")
        out.append(
            prereg2.Orbit(
                f"{release.upper()} {r.get('solution_type')}",
                period,
                num("period_error"),
                num("t_periastron") + ref,
                num("t_periastron_error") if np.isfinite(omega) else float("inf"),
                e0,
                num("eccentricity_error"),
                omega if np.isfinite(omega) else 90.0,
                num("arg_periastron_error"),
                m2,
            )
        )
    return out


def a5() -> None:
    """Run T7 on fold 1's confirmed hosts; write a5_planets.parquet and a5.json."""
    from golge.search.pipeline import sector_spans_btjd  # noqa: PLC0415

    rule = load_config("exploratory")["prereg2"]["binarity"]
    hosts = a5_hosts()
    snap = a5_snapshot(hosts)
    spans = sector_spans_btjd(load_config("tess_sectors"))
    tables = snap["tables"]

    def first(name: str, source: int | None) -> dict[str, Any]:
        rows = [r for r in tables[name] if source is not None and int(r["source_id"]) == source]
        return rows[0] if rows else {}

    rows = []
    for _, planet in hosts.iterrows():
        tic = int(planet["tic_id"])
        s3 = snap["dr3"].get(str(tic))
        s4 = snap["dr4"].get(str(tic))
        m1 = snap["tic_mass"].get(str(tic))
        m1 = float(m1) if m1 is not None else float("nan")
        event = event_time({str(k): v for k, v in planet.items()}, spans)
        orbits = host_orbits(s3, "dr3", snap, m1) + host_orbits(s4, "dr4", snap, m1)
        sb2 = any("SB2" in o.solution_type for o in orbits)
        eb = bool(first("dr4_eb", s4))
        acceleration = bool(first("dr3_acceleration", s3) or first("dr4_acceleration", s4))
        rv3, rv4 = first("dr3_source", s3), first("dr4_rvs", s4)
        rv_rows: list[dict[str, Any] | None] = [
            r for r in (rv4, rv3) if r.get("rv_nb_transits") is not None
        ]

        def rv_of(r: Mapping[str, Any]) -> dict[str, float]:
            return {
                "transits": float(r["rv_nb_transits"]),
                "pvalue": float(r["rv_chisq_pvalue"])
                if r.get("rv_chisq_pvalue") is not None
                else 1.0,
                "gof": float(r["rv_renormalised_gof"])
                if r.get("rv_renormalised_gof") is not None
                else 0.0,
            }

        ruwes = [
            float(r["ruwe"])
            for r in (first("dr3_source", s3), first("dr4_source", s4))
            if r.get("ruwe") is not None
        ]
        ruwe = max(ruwes) if ruwes else float("nan")
        verdicts = {}
        for label, use_ruwe in (("rule", True), ("fallback", False)):
            found = [
                prereg2.binarity_verdict(
                    orbits,
                    event,
                    sb2_or_eb=sb2 or eb,
                    acceleration=acceleration,
                    rv=rv_of(r) if r is not None else None,
                    ruwe=ruwe,
                    cfg=rule,
                    use_ruwe=use_ruwe,
                )
                for r in ([*rv_rows] if rv_rows else [None])
            ]
            order = {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}
            verdicts[label] = min(found, key=lambda v: order[v[0]])
        rows.append(
            {
                "tic_id": tic,
                "name": planet["name"] if planet["name"] is not None else f"TOI-{planet['toi']}",
                "component": str(planet["component"]),
                "event_btjd": event,
                "dr3_source_id": s3,
                "dr4_source_id": s4,
                "orbits": len(orbits),
                "orbit_types": "; ".join(o.solution_type for o in orbits),
                "min_companion_msun": "; ".join(f"{o.min_companion_msun:.3f}" for o in orbits),
                "acceleration": acceleration,
                "sb2_or_eb": sb2 or eb,
                "ruwe": ruwe,
                "t7_rule": verdicts["rule"][0],
                "t7_rule_reason": verdicts["rule"][1],
                "t7_fallback": verdicts["fallback"][0],
                "t7_fallback_reason": verdicts["fallback"][1],
            }
        )
    planets = pd.DataFrame(rows)
    planets.to_parquet(out_root() / "a5_planets.parquet", index=False)
    order = {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}
    by_host = planets.groupby("tic_id").agg(
        rule=("t7_rule", lambda v: min(v, key=order.__getitem__)),
        fallback=("t7_fallback", lambda v: min(v, key=order.__getitem__)),
    )
    n = len(by_host)

    def tally(column: str) -> dict[str, Any]:
        return {
            "fail": share(int((by_host[column] == "FAIL").sum()), n),
            "inconclusive": share(int((by_host[column] == "INCONCLUSIVE").sum()), n),
            "pass": share(int((by_host[column] == "PASS").sum()), n),
        }

    reasons: dict[str, int] = {}
    for text in planets.loc[planets["t7_rule"] != "PASS", "t7_rule_reason"]:
        for part in str(text).split("; "):
            key = (
                part.split(" orbit of ")[0] + " orbit"
                if " orbit of " in part
                else part.split(" ")[0]
                if part.startswith("RUWE")
                else part
            )
            reasons[key] = reasons.get(key, 0) + 1
    result: dict[str, Any] = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "gaia_snapshot_retrieved_utc": snap["retrieved_utc"],
        "planets": len(planets),
        "hosts": n,
        "hosts_with_dr3": int(planets.groupby("tic_id")["dr3_source_id"].first().notna().sum()),
        "hosts_with_dr4": int(planets.groupby("tic_id")["dr4_source_id"].first().notna().sum()),
        "rule": tally("rule"),
        "fallback": tally("fallback"),
        "reasons_among_planets_not_passing": reasons,
        "fail_planets": planets.loc[
            planets["t7_rule"] == "FAIL", ["tic_id", "name", "t7_rule_reason"]
        ].to_dict("records"),
    }
    rule_ok = result["rule"]["fail"]["share"] <= float(rule["accept_max_fail"]) and result["rule"][
        "inconclusive"
    ]["share"] <= float(rule["accept_max_inconclusive"])
    result["rule_within_the_level"] = bool(rule_ok)
    result["adopted"] = "rule" if rule_ok else "fallback (RUWE recorded, not judged)"
    write_text(out_root() / "a5.json", json.dumps(result, indent=2, default=float))
    print(json.dumps(result, indent=2, default=float))


SECOND_BIN = (0.05, 0.1)


def a7() -> None:
    """Compute the second limit bin beside the main limit; write a7.json."""
    from dataclasses import asdict  # noqa: PLC0415

    sys.path.insert(0, str(SCRIPTS.parent / "paper" / "scripts"))
    rate_limit = importlib.import_module("rate_limit")
    radius_max = float(campaign_config()["triage"]["depth"]["max_radius_rjup"])
    events = pd.read_parquet(data_dir() / "triage_recovery" / "events.parquet")
    base = events[events["passes_novelty"].astype(bool)]
    k = base["injected_radius_ratio"]
    lo, hi = SECOND_BIN
    own = base[(k > lo) & (k <= hi) & ~(base["companion_radius_rjup"] > radius_max)]
    keep = share(int(own["survives"].astype(bool).sum()), len(own))
    main, _ = rate_limit.compute()
    second, _ = rate_limit.compute(
        radius_ratio_bin=f"({lo}, {hi}]", triage_share=float(keep["share"])
    )
    result = {
        "label": LABEL + "; reported beside the main limit, never instead of it",
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "second_bin": f"({lo}, {hi}]",
        "second_bin_keep_rate": keep,
        "main_limit_recomputed": asdict(main),
        "second_bin_limit": asdict(second),
    }
    write_text(out_root() / "a7.json", json.dumps(result, indent=2, default=float))
    print(json.dumps(result, indent=2, default=float))


COMMANDS = {
    "a7": a7,
    "a5": a5,
    "a1": a1,
    "a2-plan": a2_plan,
    "a2-run": a2_run,
    "a2-measure": a2_measure,
    "a4": a4,
}


def main() -> None:
    """Run one measurement."""
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:  # noqa: PLR2004 - a command
        raise SystemExit(__doc__)
    COMMANDS[sys.argv[1]]()


if __name__ == "__main__":
    main()
