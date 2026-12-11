# ruff: noqa: E501 - table rows are kept on one line each
"""What the triage costs: the triage rules run on injected transits the search recovered.

Usage: python scripts/p3_triage_recovery.py plan|run|measure|report

Pre-registration and results: docs/reports/p3-triage-recovery.md; settings:
configs/exploratory.toml [triage.recovery]. Everything here is synthetic
(injected signals) and exploratory; nothing is a detection.

- ``plan``: for each campaign of ``[triage.recovery] campaigns``, a seeded
  draw of its searched stars and, per star, one run of single events and a
  few duos drawn on the data (``golge.validation.injection``, the sizes of
  configs/validation.toml [injection]). Writes
  ``<data>/triage_recovery/<campaign>/jobs.json``.
- ``run``: searches those jobs with the campaign search, unchanged, into
  ``<data>/triage_recovery/<campaign>/search/<variant>/``, with a manifest
  of its own; resumable. The campaigns' own directories are only read.
- ``measure``: for every injected single event and duo that a promoted TCE
  recovers (in the new searches and in the injection campaign already on
  disk), builds the star's promoted table as the first look does (the
  star's observed promoted TCEs and the injected event's), with the injected
  transit put into every product of the star's fetched points, and runs the
  triage of scripts/p3_campaign_triage.py on it, unchanged. Writes
  ``<data>/triage_recovery/events.parquet``.
- ``report``: the surviving share overall, per rule and against the
  distance to the edge, the duration, the depth and the cotrending state,
  and the verdict of each proposed rule; ``recovery.json`` and
  ``recovery.md`` beside the events.
"""

import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.explore import (
    PROPOSED_REASONS,
    TRIAGE_REASONS,
    active_reasons,
    campaign_config,
    event_flags,
    set_aside,
)
from golge.campaign.store import campaign_dir, record_run
from golge.config import load_config
from golge.data.atomic import write_text
from golge.paths import data_dir
from golge.validation.injection import (
    DUO_ON_DATA,
    Injection,
    clopper_pearson,
    from_payload,
    signal_model,
)

SCRIPTS = Path(__file__).resolve().parent
INJECTION_CAMPAIGN = "injection"
LABEL = "exploratory, validation incomplete; synthetic (injected transits)"


def script(name: str) -> ModuleType:
    """Return a script of this directory as a module (the triage and the first look)."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    if spec is None or spec.loader is None:
        msg = f"cannot load scripts/{name}.py"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def out_root() -> Path:
    """Return ``<data>/triage_recovery``."""
    return data_dir() / "triage_recovery"


def searched_stars(root: Path, max_seconds: float) -> list[int]:
    """Return the campaign's searched stars whose observed search took at most ``max_seconds``."""
    stars = []
    for path in sorted((root / "search" / "observed").glob("tic*_summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        if float(summary.get("seconds", {}).get("total", np.inf)) <= max_seconds:
            stars.append(int(summary["tic_id"]))
    return stars


def draw_stars(stars: Sequence[int], n: int, seed: int, index: int) -> list[int]:
    """Return a seeded draw of ``n`` of the stars (all of them when fewer), sorted."""
    ordered = sorted(int(s) for s in stars)
    if len(ordered) <= n:
        return ordered
    rng = np.random.default_rng([int(seed), int(index)])
    return sorted(int(s) for s in rng.choice(ordered, size=n, replace=False))


def kept_variants(duos: int) -> set[str]:
    """Return the job variants of the measurement: the first single run and the first duos."""
    return {"inj-single-00", *(f"{DUO_ON_DATA}-{i:02d}" for i in range(duos))}


def campaign_jobs(root: Path, tics: Sequence[int], duos: int, target: Path) -> list[dict[str, Any]]:
    """Return the injection jobs of the drawn stars of one campaign, written under ``target``.

    The body of ``golge.cli._injection_jobs`` for a subset of the stars:
    the campaign's own observed search jobs (its bases, veto and stellar
    parameters), the star's density and Claret coefficients, its good
    cadences, and ``golge.validation.injection.build_jobs``. Only the first
    single run and the first ``duos`` duos of each star are kept.
    """
    from golge import cli  # noqa: PLC0415
    from golge.catalog import claret  # noqa: PLC0415
    from golge.search.pipeline import _t14_max, stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import Star, build_jobs, min_gap_days  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        star_parameters,
    )

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    cfg, ld_cfg = validation["injection"], validation["limb_darkening"]
    wanted = {int(t) for t in tics}
    base_jobs = [j for j in cli._validation_jobs(root)[0] if int(j["tic_id"]) in wanted]  # noqa: SLF001
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    cfgs = (load_config("search"), detrend_cfg)
    stars, kept, t14_max = {}, [], 0.0
    for job in base_jobs:
        tic = int(job["tic_id"])
        try:
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
        except LimbDarkeningError:
            continue
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        t14_max = max(t14_max, _t14_max(stellar, detrend_cfg["window"]))
        radius_cm = float(stellar["radius_rsun"]) * 6.957e10
        density = float(stellar["mass_msun"]) * 1.98847e33 / (4.0 / 3.0 * np.pi * radius_cm**3)
        time_btjd = pd.read_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
        )["time_btjd"].to_numpy(dtype=float)
        coverage = cli._star_coverage(job, cfgs).coverage  # noqa: SLF001
        stars[tic] = Star(tic, time_btjd, density, (coefficients.u1, coefficients.u2), coverage)
        kept.append(job)
    jobs = build_jobs(kept, stars, cfg, min_gap_days(cfg, detrend_cfg, t14_max))
    keep = kept_variants(duos)
    digests: dict[str, str] = {}
    out = []
    for job in jobs:
        variant = str(job["variant"])
        if variant not in keep:
            continue
        kind = variant.rsplit("-", 1)[0]
        if kind not in digests:
            digests[kind] = cli._validation_digest(root, variant)  # noqa: SLF001
        out.append(
            {
                **job,
                "config_hash": digests[kind],
                "out_dir": str(target / "search" / variant),
                "log_dir": str(target / "logs"),
            }
        )
    return out


def plan() -> None:
    """Draw the stars and write each campaign's jobs."""
    cfg = campaign_config()["triage"]["recovery"]
    for index, name in enumerate(cfg["campaigns"]):
        root = campaign_dir(str(name))
        target = out_root() / str(name)
        target.mkdir(parents=True, exist_ok=True)
        eligible = searched_stars(root, float(cfg["max_search_seconds"]))
        tics = draw_stars(eligible, int(cfg["stars_per_campaign"]), int(cfg["seed"]), index)
        jobs = campaign_jobs(root, tics, int(cfg["duos_per_star"]), target)
        write_text(target / "jobs.json", json.dumps(jobs, default=str))
        stars = len({int(j["tic_id"]) for j in jobs})
        print(
            f"{name}: {len(eligible)} searched stars within the time limit, {len(tics)} drawn, "
            f"{stars} with limb darkening, {len(jobs)} jobs -> {target / 'jobs.json'}"
        )


def run() -> None:
    """Search the planned jobs (resumable); the campaign search, unchanged."""
    from golge.campaign.runner import run_jobs, worker_plan  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    cfg = campaign_config()["triage"]["recovery"]
    workers = worker_plan(load_config("runtime")["campaign"])
    failed = 0
    for name in cfg["campaigns"]:
        target = out_root() / str(name)
        jobs = json.loads((target / "jobs.json").read_text(encoding="utf-8"))
        record_run(target, "triage-recovery run")
        done = 0
        for digest in dict.fromkeys(str(j["config_hash"]) for j in jobs):
            group = [j for j in jobs if str(j["config_hash"]) == digest]
            outcomes = run_jobs(search_star, group, target / "manifest.duckdb", workers)
            done += len(outcomes)
            failed += sum(o["status"] != "done" for o in outcomes)
        print(f"{name}: {len(jobs)} jobs, {done} run now, {failed} failed so far", flush=True)
    if failed:
        raise SystemExit(1)


def matching(injection: Injection, promoted: pd.DataFrame, fraction: float) -> pd.DataFrame:
    """Return the promoted TCEs of an injected single event or duo, the primary one first.

    Events match within ``fraction`` of the injected duration, as in
    ``golge.validation.injection.recovery_detail``. A single event: its
    promoted single TCE (the primary). A duo: the promoted duo TCE whose two
    events are the injected pair (the primary) and the single TCEs of its two
    events. Empty when there is no primary.
    """
    tol = fraction * injection.duration_days
    epochs = list(injection.data_epochs or injection.epochs)
    if promoted.empty:
        return promoted
    first = promoted["t0_btjd"].to_numpy(dtype=float)
    second = pd.to_numeric(promoted["t0_2_btjd"], errors="coerce").to_numpy(dtype=float)
    kind = promoted["kind"].astype(str).to_numpy()
    at = np.zeros(len(promoted), dtype=bool)
    for epoch in epochs:
        at |= (kind == "single") & (np.abs(first - epoch) < tol)
    if injection.mode == "single":
        return promoted[at].sort_values("snr", ascending=False).head(1)
    if len(epochs) != 2:  # noqa: PLR2004 - a pair
        return promoted.iloc[0:0]
    pair = (kind == "duo") & (np.abs(first - epochs[0]) < tol) & (np.abs(second - epochs[1]) < tol)
    if not pair.any():
        return promoted.iloc[0:0]
    return pd.concat([promoted[pair].head(1), promoted[at]])


def promoted_of(path: Path) -> pd.DataFrame:
    """Return the promoted TCEs of a search output file (empty when there is none)."""
    if not path.is_file():
        return pd.DataFrame()
    tces = pd.read_parquet(path)
    if tces.empty or "promotion" not in tces.columns:
        return tces.iloc[0:0]
    return tces[tces["promotion"].astype(str).str.endswith("promoted")].copy()


class Source:
    """One campaign whose injected searches are measured: its files, read once per star."""

    def __init__(self, name: str, jobs: Sequence[Mapping[str, Any]]) -> None:
        self.name = name
        self.root = campaign_dir(name)
        self.jobs = list(jobs)
        self.triage = script("p3_campaign_triage")
        self.look = script("p3_campaign1_first_look")
        self.pool = self.triage.detections(self.root)
        selection = pd.read_parquet(self.root / "selection.parquet")
        self.selected = selection[selection["selected"]].set_index("tic_id")
        stars = self.selected.loc[
            sorted({int(j["tic_id"]) for j in self.jobs if int(j["tic_id"]) in self.selected.index})
        ].reset_index()
        match = self.look.cross_match(stars)
        self.novel = dict(
            zip(match["tic_id"].astype(int), match["passes_novelty"].astype(bool), strict=True)
        )
        self._star: tuple[int, pd.DataFrame, dict[int, str], pd.DataFrame] | None = None

    def star(self, tic: int) -> tuple[pd.DataFrame, dict[int, str], pd.DataFrame]:
        """Return a star's points, searched products and observed promoted TCEs (the last star is kept)."""
        if self._star is None or self._star[0] != tic:
            points, chosen = self.triage.load_star(self.root, tic)
            observed = promoted_of(self.root / "search" / "observed" / f"tic{tic}_tces.parquet")
            self._star = (tic, points, chosen, observed)
        return self._star[1], self._star[2], self._star[3]


def injected_points(points: pd.DataFrame, injection: Injection) -> pd.DataFrame:
    """Return the star's points with the injected transit in the flux of every product.

    A transit dims every product alike, so the second product is given the
    same signal as the searched one; the background column is left as it is
    (a transit does not change the background).
    """
    out = points.copy()
    model = signal_model(out["time_btjd"].to_numpy(dtype=float), injection)
    out["flux_norm"] = out["flux_norm"].to_numpy(dtype=float) * model
    return out


def measure_injection(
    source: Source, job: Mapping[str, Any], injection: Injection, cfg: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return the triage of one injected event's primary TCE, or None when no promoted TCE recovers it."""
    tic = int(injection.tic_id)
    fraction = float(load_config("validation")["injection"]["match_duration_fraction"])
    found = matching(
        injection, promoted_of(Path(str(job["out_dir"])) / f"tic{tic}_tces.parquet"), fraction
    )
    if found.empty:
        return None
    points, chosen, observed = source.star(tic)
    limit = int(cfg["review"]["max_promoted_tces"])
    # One real transit on this star: its observed promoted TCEs and the
    # injected event's. A star set aside by its observed TCEs alone is
    # removed whatever the event; only the event's own rows are measured then.
    many = len(observed) > limit
    rows = found if many else pd.concat([found, observed], ignore_index=True)
    table = rows[[c for c in source.look.TCE_COLUMNS if c in rows.columns]].reset_index(drop=True)
    total = len(found) + len(observed)
    table["tmag"] = float(source.selected["tmag"].get(tic, np.nan))
    table["star_flag"] = source.selected["flag"].get(tic, None)
    table["promoted_tces_on_star"] = total
    table["set_aside"] = tic in set_aside({tic: total}, limit)
    table["passes_novelty"] = bool(source.novel.get(tic, True))
    with_signal = injected_points(points, injection)
    flags = [
        event_flags(
            with_signal,
            chosen,
            source.triage.epochs_of(tce),
            float(tce["duration_days"]),
            cfg["flags"],
        )
        for _, tce in table.iterrows()
    ]
    table = table.join(pd.DataFrame(flags, index=table.index))
    done = source.triage.triage(
        source.root,
        table,
        cfg["triage"],
        load=lambda _root, _tic: (with_signal, chosen),
        pool=source.pool,
    )
    primary = {str(k): v for k, v in done.iloc[0].to_dict().items()}
    epochs = list(injection.data_epochs or injection.epochs)
    keep = (
        "tce_id",
        "kind",
        "snr",
        "depth",
        "duration_days",
        "t0_btjd",
        "t0_2_btjd",
        "tmag",
        "set_aside",
        "passes_novelty",
        "known_object",
        "survives",
        "triage_reasons",
        "proposed_reasons",
        "promoted_tces_on_star",
        "distinct_events_on_star",
        "radius_rsun",
        "companion_radius_rjup",
        "edge_days",
        "bad_flux_fraction",
        "same_time_stars",
        "same_time_expected",
        "same_time_sigma",
        "cross_product_state",
        "cross_product_sigma",
        "flux_background_state",
        "flux_background_correlation",
        "background_excursion_state",
        "background_excursion_sigma",
        "background_excursion_fraction",
        "flux_shape_state",
        "overshoot_sigma",
        "overshoot_ratio",
        "adjacent_spike_sigma",
        "adjacent_spike_ratio",
        "adjacent_spike_product",
        "orbit_days_from_start",
        "orbit_days_to_end",
        "event_basis_state",
        "event_no_basis",
        *(c for c, _ in TRIAGE_REASONS),
        *(c for c, _, _ in PROPOSED_REASONS),
    )
    return {
        "source": source.name,
        "tic_id": tic,
        "variant": str(job["variant"]),
        "mode": injection.mode,
        "injected_epoch": float(epochs[0]),
        "injected_epoch_2": float(epochs[1]) if len(epochs) > 1 else float("nan"),
        "injected_duration_days": float(injection.duration_days),
        "injected_radius_ratio": float(injection.radius_ratio),
        "injected_depth": float(injection.radius_ratio) ** 2,
        "star_set_aside_by_observed": many,
        "synthetic": True,
        **{k: primary.get(k) for k in dict.fromkeys(keep)},
    }


def injection_campaign_jobs() -> list[dict[str, Any]]:
    """Return the single-run and duo jobs of the injection campaign already searched."""
    from golge import cli  # noqa: PLC0415

    jobs, _, _, _ = cli._injection_jobs(campaign_dir(INJECTION_CAMPAIGN))  # noqa: SLF001
    return [
        j
        for j in jobs
        if str(j["variant"]).startswith(("inj-single-", f"{DUO_ON_DATA}-"))
        and (Path(str(j["out_dir"])) / f"tic{int(j['tic_id'])}_tces.parquet").is_file()
    ]


def measure() -> None:
    """Run the triage on every recovered and promoted injected event; write the events table."""
    cfg = campaign_config()
    recovery = cfg["triage"]["recovery"]
    sources: list[tuple[str, list[dict[str, Any]]]] = [
        (str(name), json.loads((out_root() / str(name) / "jobs.json").read_text(encoding="utf-8")))
        for name in recovery["campaigns"]
    ]
    sources.append((INJECTION_CAMPAIGN, injection_campaign_jobs()))
    target = out_root()
    rows: list[dict[str, Any]] = []
    counts: dict[str, dict[str, int]] = {}
    for name, jobs in sources:
        part = target / f"events_{name}.parquet"
        if part.is_file():
            kept = pd.read_parquet(part)
            rows += [{str(k): v for k, v in r.items()} for r in kept.to_dict("records")]
            print(f"{name}: {len(kept)} events read from {part.name}", flush=True)
            continue
        source = Source(name, jobs)
        ordered = sorted(jobs, key=lambda j: (int(j["tic_id"]), str(j["variant"])))
        tally = {
            "single": 0,
            "duo": 0,
            "single recovered": 0,
            "duo recovered": 0,
            "not searched": 0,
        }
        mine: list[dict[str, Any]] = []
        for number, job in enumerate(ordered, start=1):
            tic = int(job["tic_id"])
            if not (Path(str(job["out_dir"])) / f"tic{tic}_tces.parquet").is_file():
                tally["not searched"] += 1
                continue
            for payload in job.get("injections") or []:
                injection = from_payload(payload)
                if injection.mode not in {"single", "duo"}:
                    continue
                tally[injection.mode] += 1
                row = measure_injection(source, job, injection, cfg)
                if row is not None:
                    tally[f"{injection.mode} recovered"] += 1
                    mine.append(row)
            if number % 200 == 0:
                print(f"{name}: {number} of {len(ordered)} jobs, {len(mine)} events", flush=True)
        counts[name] = tally
        frame = pd.DataFrame(mine)
        frame.to_parquet(part.with_name(part.name + ".partial"), index=False)
        part.with_name(part.name + ".partial").replace(part)
        write_text(target / f"counts_{name}.json", json.dumps(tally, indent=2))
        rows += mine
        print(f"{name}: {tally}", flush=True)
    events = pd.DataFrame(rows)
    events.to_parquet(target / "events.parquet", index=False)
    print(f"{len(events)} recovered and promoted injected events -> {target / 'events.parquet'}")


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


BINS: dict[str, tuple[str, list[float]]] = {
    "distance to the edge minus half the duration (d)": (
        "_edge",
        [-np.inf, 0.45, 1.0, 2.0, 4.0, np.inf],
    ),
    "duration (h)": ("_hours", [0.0, 2.0, 4.0, 8.0, 16.0, np.inf]),
    "depth (ppt)": ("_ppt", [0.0, 1.0, 2.0, 5.0, 10.0, np.inf]),
}


def report() -> None:
    """Write the surviving shares and the verdict of each proposed rule."""
    cfg = campaign_config()["triage"]
    level = cfg["recovery"]
    target = out_root()
    events = pd.read_parquet(target / "events.parquet")
    events["_edge"] = events["edge_days"] - 0.5 * events["duration_days"]
    events["_hours"] = 24.0 * events["duration_days"]
    events["_ppt"] = 1e3 * events["depth"]
    base = events[events["passes_novelty"].astype(bool)]
    in_force = active_reasons(cfg)
    result: dict[str, Any] = {
        "label": LABEL,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "acceptance": dict(level),
        "events": len(events),
        "on_stars_matching_a_known_object_left_out": len(events) - len(base),
        "events_by_source_and_mode": {
            f"{s} {m}": len(g) for (s, m), g in base.groupby(["source", "mode"])
        },
        "survive": share(int(base["survives"].sum()), len(base)),
    }
    planet = base[~(base["companion_radius_rjup"] > float(cfg["depth"]["max_radius_rjup"]))]
    result["survive_among_planet_sized"] = share(int(planet["survives"].sum()), len(planet))
    flagged = base[[c for c, _ in in_force]].astype(bool)
    rules = {}
    for column, text in in_force:
        only = flagged[column] & (flagged.sum(axis=1) == 1)
        rules[text] = {
            "set": share(int(flagged[column].sum()), len(base)),
            "the only rule set": share(int(only.sum()), len(base)),
        }
    result["rules_in_force"] = rules
    proposed: dict[str, dict[str, Any]] = {}
    for column, text, table in PROPOSED_REASONS:
        k = int(base[column].astype(bool).sum())
        row = share(k, len(base))
        new = base[column].astype(bool) & base["survives"].astype(bool)
        accepted = bool(
            row["share"] <= float(level["max_removed_fraction"])
            and row["high"] <= float(level["max_removed_upper"])
        )
        proposed[text] = {
            "table": table,
            "adopted_in_config": bool(cfg[table].get("adopted", False)),
            "set": row,
            "set_on_events_that_survive_the_rules_in_force": share(
                int(new.sum()), int(base["survives"].sum())
            ),
            "by_mode": {
                str(m): share(int(g[column].astype(bool).sum()), len(g))
                for m, g in base.groupby("mode")
            },
            "by_source": {
                str(s): share(int(g[column].astype(bool).sum()), len(g))
                for s, g in base.groupby("source")
            },
            "within_the_level": accepted,
        }
    result["proposed_rules"] = proposed
    tables: dict[str, Any] = {}
    for title, (column, edges) in BINS.items():
        cut = pd.cut(base[column], edges, right=False)
        tables[title] = {
            str(interval): share(int(g["survives"].sum()), len(g))
            for interval, g in base.groupby(cut, observed=True)
        }
    for title, column in (
        ("cotrending state of the event's sector", "event_basis_state"),
        ("mode", "mode"),
        ("source", "source"),
    ):
        tables[title] = {
            str(value): share(int(g["survives"].sum()), len(g)) for value, g in base.groupby(column)
        }
    result["survive_by"] = tables
    write_text(target / "recovery.json", json.dumps(result, indent=2, default=str))

    def cell(row: Mapping[str, Any]) -> str:
        return f"{row['k']} / {row['n']} | {100 * row['share']:.1f} % | {100 * row['low']:.1f} to {100 * row['high']:.1f} %"

    lines = [
        f"# What the triage costs ({result['written_utc']})",
        "",
        f"**Label: {LABEL}.**",
        "",
        f"Recovered and promoted injected events: {len(events)}; on stars matching a known object (left out): {len(events) - len(base)}; measured: {len(base)} ({result['events_by_source_and_mode']}).",
        "",
        "| Set | survive / events | share | 95 % interval |",
        "|---|---|---|---|",
        f"| all | {cell(result['survive'])} |",
        f"| companion at most {cfg['depth']['max_radius_rjup']} Jupiter radii | {cell(result['survive_among_planet_sized'])} |",
        "",
        "## Rules in force",
        "",
        "| Rule | set / events | share | 95 % interval | the only rule set | share |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {text} | {cell(row['set'])} | {row['the only rule set']['k']} | {100 * row['the only rule set']['share']:.1f} % |"
        for text, row in rules.items()
    ]
    lines += [
        "",
        f"## Proposed rules (level: at most {100 * float(level['max_removed_fraction']):.0f} % set, upper end of the interval at most {100 * float(level['max_removed_upper']):.0f} %)",
        "",
        "| Rule | set / events | share | 95 % interval | set on events that survive today | within the level |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {text} | {cell(row['set'])} | {row['set_on_events_that_survive_the_rules_in_force']['k']} / {row['set_on_events_that_survive_the_rules_in_force']['n']} | {'yes' if row['within_the_level'] else 'NO'} |"
        for text, row in proposed.items()
    ]
    for title, rows in tables.items():
        lines += [
            "",
            f"## Surviving share by {title}",
            "",
            "| Bin | survive / events | share | 95 % interval |",
            "|---|---|---|---|",
        ]
        lines += [f"| {name} | {cell(row)} |" for name, row in rows.items()]
    write_text(target / "recovery.md", "\n".join(lines) + "\n")
    print("\n".join(lines))


COMMANDS = {"plan": plan, "run": run, "measure": measure, "report": report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:  # noqa: PLR2004 - the command
        raise SystemExit(__doc__)
    COMMANDS[sys.argv[1]]()
