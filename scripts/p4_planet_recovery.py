# ruff: noqa: E501 - table rows are kept on one line each
"""How many planets the search of campaigns 21 to 108 would find (docs/reports/p4-planet-recovery.md).

Usage: python scripts/p4_planet_recovery.py plan|check|run|report [<workers>]

- ``plan`` (R2): the pool of stars and the 6,000 drawn from it, ``pool.json``
  and ``stars.csv``; then, campaign by campaign, the search job of every drawn
  star, ``jobs/<campaign>.json``.
- ``check`` (R5): searches 40 stars again without a planet and compares their
  TCE tables with those of the finished search, ``check.json``.
- ``run`` (R3, R4): refuses to start until the check has passed; one planet
  per star, its search and its stage-2 triage, one line per star in
  ``planets.jsonl``. Goes on where it stopped.
- ``report`` (R6): ``result.json`` and ``result.md``.

Everything goes to ``<data>/previews/planet_recovery/``. The search files of a
star are written into a temporary folder of their own and removed once its line
is written. The campaigns' own searches are only read. All planets here are
synthetic; nothing is a detection.
"""

import json
import math
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import chi2

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golge.campaign.explore import RSUN_IN_RJUP, preview_dir
from golge.config import load_config
from golge.data.atomic import write_text
from golge.paths import data_dir
from golge.validation.injection import Coverage, Injection, clopper_pearson, duration_days

LABEL = "exploratory, validation incomplete; synthetic (made-up planets)"
SEED, CHECK_SEED = 20270102, 20270103
STARS, CHECKED, DRAWS = 6000, 40, 500
MAX_SECONDS = 600.0
RADIUS_RJUP, PERIOD_DAYS = (0.3, 2.0), (10.0, 500.0)
RADIUS_BINS = ((0.3, 0.6), (0.6, 1.2), (1.2, 2.0))
LIMIT_BINS = (*RADIUS_BINS, (0.6, 2.0))
PERIOD_BINS = ((10.0, 20.0), (20.0, 50.0), (50.0, 150.0), (150.0, 500.0))
LIMIT_PERIODS = ((10.0, 500.0), (50.0, 500.0))
TMAG_BINS = ((0.0, 10.0), (10.0, 11.0), (11.0, 12.0), (12.0, 13.0), (13.0, 99.0))
BOOTSTRAPS, CONFIDENCE = 10_000, 0.95
G_CGS, MSUN_G, RSUN_CM = 6.6743e-8, 1.98847e33, 6.957e10
RUN_COLUMNS = ("config_hash", "run_id")


def out_dir() -> Path:
    """Return ``<data>/previews/planet_recovery``."""
    return preview_dir("planet_recovery")


def campaign_root(name: str) -> Path:
    """Return a campaign's folder."""
    return data_dir() / "campaigns" / name


# --- R2: the stars ------------------------------------------------------------


def draw_stars(pool: Sequence[tuple[str, int]], n: int, seed: int) -> list[tuple[str, int]]:
    """Return ``n`` stars of the pool in a seeded random order; a star of two campaigns counts once."""
    first: dict[int, str] = {}
    for name, tic in sorted(pool, key=lambda s: (int(s[0].split("-")[1]), s[1])):
        first.setdefault(int(tic), name)
    ordered = sorted(first)
    chosen = np.random.default_rng(seed).permutation(len(ordered))[:n]
    return [(first[ordered[i]], ordered[i]) for i in chosen]


def plan_campaign(task: tuple[str, list[int]]) -> tuple[str, int]:
    """Write the search jobs of a campaign's drawn stars, or why a star takes no part."""
    from golge import cli  # noqa: PLC0415
    from golge.catalog import claret  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        star_parameters,
    )

    name, tics = task
    target = out_dir() / "jobs" / f"{name}.json"
    if target.is_file():
        return name, len(json.loads(target.read_text(encoding="utf-8")))
    root = campaign_root(name)
    ld = load_config("validation")["limb_darkening"]
    model = ClaretModel(GridModel(claret.load(ld)), GridModel(claret.load_phoenix(ld)), ld)
    jobs = {int(j["tic_id"]): j for j in cli._validation_jobs(root)[0]}  # noqa: SLF001 - the campaign search's own jobs
    out: list[dict[str, Any]] = []
    for tic in tics:
        row: dict[str, Any] = {"campaign": name, "tic_id": tic, "refused": ""}
        out.append(row)
        job = jobs.get(tic)
        if job is None:
            row["refused"] = "no search job"
            continue
        done = json.loads(
            (root / "search" / "observed" / f"tic{tic}_summary.json").read_text(encoding="utf-8")
        )
        size = [
            float(v) if (v := job["stellar"].get(k)) is not None else np.nan
            for k in ("rad", "mass")
        ]
        if not (np.isfinite(size).all() and min(size) > 0):
            row["refused"] = "no radius or mass"
        elif float(done["seconds"]["total"]) > MAX_SECONDS:
            row["refused"] = "search over 600 s"
        elif done.get("bases_tag") != job.get("bases_tag"):
            row["refused"] = "other bases than the finished search"
        else:
            try:
                coefficients = model.coefficients(star_parameters(job["stellar"], ld))
            except LimbDarkeningError:
                row["refused"] = "no limb darkening"
                continue
            row |= {
                "job": job,
                "radius_rsun": size[0],
                "mass_msun": size[1],
                "u1": float(coefficients.u1),
                "u2": float(coefficients.u2),
            }
    write_text(target, json.dumps(out, default=str))
    return name, len(out)


def plan(workers: int) -> None:
    """Draw the stars and write every campaign's jobs (resumable)."""
    import p4_joint_fit as joint  # noqa: PLC0415

    out = out_dir()
    (out / "jobs").mkdir(parents=True, exist_ok=True)
    listing = out / "stars.csv"
    if not listing.is_file():
        pool = [
            (name, tic)
            for name, tic in joint.hosts()
            if (campaign_root(name) / "search" / "observed" / f"tic{tic}_summary.json").is_file()
        ]
        size = len({tic for _, tic in pool})
        write_text(out / "pool.json", json.dumps({"stars": size, "drawn": STARS, "seed": SEED}))
        stars = pd.DataFrame(draw_stars(pool, STARS, SEED), columns=["campaign", "tic_id"])
        check = {tic for _, tic in draw_stars(pool, CHECKED, CHECK_SEED)}
        stars["part"] = "planet"
        extra = pd.DataFrame(
            [(n, t, "check") for n, t in draw_stars(pool, CHECKED, CHECK_SEED)],
            columns=["campaign", "tic_id", "part"],
        )
        write_text(listing, pd.concat([stars, extra]).to_csv(index=False))
        print(f"pool {size} stars, {len(stars)} drawn, {len(check)} to check", flush=True)
    stars = pd.read_csv(listing)
    tasks = [
        (str(name), sorted({int(t) for t in group["tic_id"]}))
        for name, group in stars.groupby("campaign")
    ]
    with ProcessPoolExecutor(workers) as executor:
        for name, n in executor.map(plan_campaign, tasks):
            print(time.strftime("%H:%M:%S"), name, n, "stars", flush=True)


def planned() -> dict[int, dict[str, Any]]:
    """Return the planned row of every drawn star, by TIC."""
    rows: dict[int, dict[str, Any]] = {}
    for path in sorted((out_dir() / "jobs").glob("campaign-*.json")):
        for row in json.loads(path.read_text(encoding="utf-8")):
            rows[int(row["tic_id"])] = row
    return rows


# --- R5: the check ------------------------------------------------------------


def job_for(row: Mapping[str, Any], folder: Path, injection: Injection | None) -> dict[str, Any]:
    """Return the campaign's own job of a star, written elsewhere, with the planet if one is given."""
    from golge.validation.injection import to_payload  # noqa: PLC0415

    job = {**row["job"], "out_dir": str(folder), "log_dir": str(folder)}
    # JSON turns the integer keys of the job's tables into text.
    job["placements"] = {int(k): tuple(v) for k, v in job.get("placements", {}).items()}
    if injection is not None:
        job |= {
            "variant": "inj-planet",
            "search_variant": "observed",
            "step": "injection",
            "injections": [to_payload(injection)],
            "synthetic": True,
        }
    return job


def table_differences(ours: pd.DataFrame, theirs: pd.DataFrame) -> str:
    """Return what differs between two TCE tables apart from the columns that name the run."""
    a, b = (
        t.drop(columns=[c for c in RUN_COLUMNS if c in t.columns]).reset_index(drop=True)
        for t in (ours, theirs)
    )
    if list(a.columns) != list(b.columns) or len(a) != len(b):
        return f"{len(a)} rows and {len(a.columns)} columns, not {len(b)} and {len(b.columns)}"
    bad = [c for c in a.columns if a[c].astype(str).tolist() != b[c].astype(str).tolist()]
    return "" if not bad else f"columns {', '.join(bad)}"


def check_star(row: Mapping[str, Any]) -> dict[str, Any]:
    """Search a star again without a planet and compare."""
    from golge.search.pipeline import search_star  # noqa: PLC0415

    tic = int(row["tic_id"])
    with tempfile.TemporaryDirectory(prefix="golge-planet-") as folder:
        search_star(job_for(row, Path(folder), None))
        ours = pd.read_parquet(Path(folder) / f"tic{tic}_tces.parquet")
    finished = campaign_root(row["campaign"]) / "search" / "observed" / f"tic{tic}_tces.parquet"
    return {
        "campaign": row["campaign"],
        "tic_id": tic,
        "tces": len(ours),
        "differs": table_differences(ours, pd.read_parquet(finished)),
    }


def check(workers: int) -> None:
    """Run R5; every one of the 40 stars must give the finished search's table."""
    stars = pd.read_csv(out_dir() / "stars.csv")
    rows = planned()
    wanted = [rows[int(t)] for t in stars.loc[stars["part"] == "check", "tic_id"]]
    able = [r for r in wanted if "job" in r]
    with ProcessPoolExecutor(workers) as executor:
        done = list(executor.map(check_star, able))
    result = {
        "label": LABEL,
        "stars": len(wanted),
        "without_a_job": [
            {k: r[k] for k in ("tic_id", "refused")} for r in wanted if "job" not in r
        ],
        "searched": len(done),
        "tces": sum(d["tces"] for d in done),
        "different": [d for d in done if d["differs"]],
        "passed": bool(done) and not any(d["differs"] for d in done),
    }
    write_text(out_dir() / "check.json", json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))


# --- R3: the planet -----------------------------------------------------------


def draw_planet(
    row: Mapping[str, Any], span: tuple[float, float], coverage: Coverage, need: float
) -> tuple[Injection | None, dict[str, Any]]:
    """Return the first covered draw of R3 and the covered share of all draws."""
    tic, rad = int(row["tic_id"]), float(row["radius_rsun"])
    density = float(row["mass_msun"]) * MSUN_G / (4.0 / 3.0 * math.pi * (rad * RSUN_CM) ** 3)
    rng = np.random.default_rng([SEED, tic])
    first: Injection | None = None
    facts: dict[str, Any] = {}
    covered_draws = 0
    for _ in range(DRAWS):
        radius = float(np.exp(rng.uniform(*np.log(RADIUS_RJUP))))
        period = float(np.exp(rng.uniform(*np.log(PERIOD_DAYS))))
        impact, phase = float(rng.uniform()), float(rng.uniform())
        k = radius / (rad * RSUN_IN_RJUP)
        t14 = duration_days(period, k, impact, density)
        if not np.isfinite(t14):
            continue
        epochs = np.arange(span[0] + phase * period, span[1], period)
        covered = [float(e) for e in epochs if coverage.fraction(float(e), t14) >= need]
        if not covered:
            continue
        covered_draws += 1
        if first is None:
            first = Injection(
                tic,
                "planet",
                period,
                float(epochs[0]),
                k,
                impact,
                t14,
                tuple(float(e) for e in epochs),
                float(row["u1"]),
                float(row["u2"]),
                data_epochs=tuple(covered),
            )
            a_over_r = (G_CGS * density * (period * 86400.0) ** 2 / (3.0 * math.pi)) ** (1 / 3)
            facts = {
                "radius_rjup": radius,
                "period_days": period,
                "impact": impact,
                "radius_ratio": k,
                "t14_days": t14,
                "covered_transits": len(covered),
                "transit_probability": 1.0 / a_over_r,
            }
    return first, facts | {"covered_share": covered_draws / DRAWS}


# --- R4: search and triage ----------------------------------------------------


@lru_cache(maxsize=2)
def campaign_context(name: str) -> dict[str, Any]:
    """Return what the triage reads once per campaign: detections, selection and configuration."""
    import p3_campaign_triage as stage1  # noqa: PLC0415
    from golge.campaign.explore import campaign_config  # noqa: PLC0415

    root = campaign_root(name)
    selection = pd.read_parquet(root / "selection.parquet")
    return {
        "root": root,
        "pool": stage1.detections(root),
        "selected": selection[selection["selected"]].set_index("tic_id"),
        "cfg": campaign_config(name),
    }


def judged(
    context: Mapping[str, Any], tic: int, promoted: pd.DataFrame, injection: Injection
) -> tuple[pd.DataFrame, str]:
    """Return the stage-2 verdicts of a star's promoted TCEs, and A2's reading of the star."""
    import p3_campaign1_first_look as look  # noqa: PLC0415
    import p3_campaign_triage as stage1  # noqa: PLC0415
    import p3_triage_recovery as recovery  # noqa: PLC0415
    import p4_campaign_triage as stage2  # noqa: PLC0415
    import p4_prereg2_costs as part_b  # noqa: PLC0415
    from golge.campaign import prereg2  # noqa: PLC0415
    from golge.campaign.explore import event_flags, set_aside  # noqa: PLC0415

    cfg, root, selected = context["cfg"], context["root"], context["selected"]
    points, chosen = stage1.load_star(root, tic)
    points = recovery.injected_points(points, injection)
    table = promoted[[c for c in look.TCE_COLUMNS if c in promoted.columns]].reset_index(drop=True)
    star = selected.loc[[tic]].reset_index()
    table["tmag"] = float(selected["tmag"].get(tic, np.nan))
    table["star_flag"] = selected["flag"].get(tic, None)
    table["promoted_tces_on_star"] = len(table)
    table["set_aside"] = tic in set_aside(
        {tic: len(table)}, int(cfg["review"]["max_promoted_tces"])
    )
    table["passes_novelty"] = bool(look.cross_match(star)["passes_novelty"].iloc[0])
    flags = [
        event_flags(
            points, chosen, stage1.epochs_of(tce), float(tce["duration_days"]), cfg["flags"]
        )
        for _, tce in table.iterrows()
    ]
    table = table.join(pd.DataFrame(flags, index=table.index))
    table = stage1.triage(
        root,
        table,
        cfg["triage"],
        load=lambda _root, _tic: (points, chosen),
        pool=context["pool"],
    )
    rules = load_config("exploratory")["prereg2"]
    edges = [
        prereg2.event_edge_v2(
            points,
            chosen,
            stage1.epochs_of(tce),
            float(tce["duration_days"]),
            cfg["triage"]["edge"],
            rules["edge"],
        )
        for _, tce in table.iterrows()
    ]
    table = stage2.verdicts(table.join(pd.DataFrame(edges, index=table.index)), cfg["triage"])
    events = prereg2.star_events(table)
    if len(events) < int(rules["repeating"]["min_events"]) or (table["kind"] == "periodic").any():
        return table, "not asked"
    again = part_b.classify(table, points, chosen, rules["repeating"])
    return table, "consistent" if bool(again["consistent"]) else "not consistent"


def one_planet(row: Mapping[str, Any]) -> dict[str, Any]:
    """Put one planet into one star, search it, triage it, and return the star's line."""
    import p3_triage_recovery as recovery  # noqa: PLC0415
    import p4_prereg2_costs as part_b  # noqa: PLC0415
    from golge import cli  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    began = time.time()
    name, tic = str(row["campaign"]), int(row["tic_id"])
    line: dict[str, Any] = {"campaign": name, "tic_id": tic, "refused": row["refused"]}
    if "job" not in row:
        return line
    validation = load_config("validation")["injection"]
    root = campaign_root(name)
    cover = cli._star_coverage(  # noqa: SLF001 - as the earlier injections
        job_for(row, Path(), None), (load_config("search"), load_config("detrend"))
    ).coverage
    when = pd.read_parquet(
        root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
    )["time_btjd"]
    span = (float(when.min()), float(when.max()))
    injection, facts = draw_planet(row, span, cover, float(validation["duo_epoch_coverage"]))
    line |= facts
    if injection is None:
        return line | {"refused": "no covered draw"}
    context = campaign_context(name)
    line["tmag"] = float(context["selected"]["tmag"].get(tic, np.nan))
    with tempfile.TemporaryDirectory(prefix="golge-planet-") as folder:
        search_star(job_for(row, Path(folder), injection))
        promoted = recovery.promoted_of(Path(folder) / f"tic{tic}_tces.parquet")
    fraction = float(validation["match_duration_fraction"])
    before = recovery.promoted_of(root / "search" / "observed" / f"tic{tic}_tces.parquet")
    there = part_b.matched_rows(injection, before, fraction)[1] > 0
    ours, reached = part_b.matched_rows(injection, promoted, fraction)
    line |= {
        "promoted": len(promoted),
        "promoted_there_before": there,
        "transits_reached": reached,
        "found": bool(len(ours)) and not there,
        "kept": False,
        "kinds": ",".join(sorted(set(ours["kind"].astype(str)))) if len(ours) else "",
        "reasons": [],
        "repeating": "",
    }
    if line["found"]:
        table, line["repeating"] = judged(context, tic, promoted, injection)
        mine = table[table["tce_id"].isin(set(ours["tce_id"]))]
        line["kept"] = bool(mine["survives"].any())
        line["reasons"] = sorted(set(mine["triage_reasons"].astype(str)) - {""})
        line["known_object"] = bool(mine["known_object"].any())
    line["seconds"] = round(time.time() - began, 1)
    return line


def lines(path: Path) -> list[dict[str, Any]]:
    """Return the lines written so far; a line cut off by a stop is left out."""
    out = []
    for text in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            out.append(json.loads(text))
        except json.JSONDecodeError:
            continue
    return out


def attempt(row: Mapping[str, Any]) -> dict[str, Any]:
    """Return a star's line; a failure is written as its reason and stops nothing."""
    try:
        return one_planet(row)
    except Exception as exc:  # noqa: BLE001 - counted and reported, never silent
        return {
            "campaign": row["campaign"],
            "tic_id": int(row["tic_id"]),
            "refused": "",
            "failed": f"{type(exc).__name__}: {exc}"[:400],
        }


def run(workers: int) -> None:
    """Run every drawn star that has no line yet, campaign by campaign."""
    checked = out_dir() / "check.json"
    if not (checked.is_file() and json.loads(checked.read_text(encoding="utf-8"))["passed"]):
        msg = "the check of R5 has not been passed"
        raise SystemExit(msg)
    stars = pd.read_csv(out_dir() / "stars.csv")
    rows = planned()
    target = out_dir() / "planets.jsonl"
    done = {int(x["tic_id"]) for x in lines(target) if not x.get("failed")}
    todo = [
        rows[int(t)] for t in stars.loc[stars["part"] == "planet", "tic_id"] if int(t) not in done
    ]
    todo.sort(key=lambda r: (int(str(r["campaign"]).split("-")[1]), int(r["tic_id"])))
    print(f"{len(done)} done, {len(todo)} to run", flush=True)
    found = kept = 0
    with (
        ProcessPoolExecutor(workers) as executor,
        target.open("a", encoding="utf-8") as handle,
    ):
        for n, future in enumerate(as_completed([executor.submit(attempt, r) for r in todo]), 1):
            line = future.result()
            handle.write(json.dumps(line, default=str) + "\n")
            handle.flush()
            found, kept = found + bool(line.get("found")), kept + bool(line.get("kept"))
            if line.get("failed"):
                print("FAILED", line["tic_id"], line["failed"], flush=True)
            if n % 50 == 0:
                print(
                    time.strftime("%H:%M:%S"),
                    n,
                    "of",
                    len(todo),
                    "found",
                    found,
                    "kept",
                    kept,
                    flush=True,
                )


# --- R6: the numbers ----------------------------------------------------------


def share(k: int, n: int) -> dict[str, Any]:
    """Return a count, its total, the share and its 95 % interval."""
    low, high = clopper_pearson(k, n)
    return {"k": k, "n": n, "share": k / n if n else None, "low": low, "high": high}


def star_worth(
    table: pd.DataFrame, radius: tuple[float, float], period: tuple[float, float]
) -> np.ndarray:
    """Return every drawn star's term of ``N_eff`` for a bin (0 for a star that took no part)."""
    inside = (
        table["kept"].eq(other=True)
        & table["radius_rjup"].between(*radius)
        & table["period_days"].between(*period)
    )
    part = (math.log(radius[1] / radius[0]) / math.log(RADIUS_RJUP[1] / RADIUS_RJUP[0])) * (
        math.log(period[1] / period[0]) / math.log(PERIOD_DAYS[1] / PERIOD_DAYS[0])
    )
    term = table["covered_share"] * table["transit_probability"]
    return np.where(inside, term.fillna(0.0), 0.0) / part


def stars_worth(
    table: pd.DataFrame, pool: int, radius: tuple[float, float], period: tuple[float, float]
) -> dict[str, float]:
    """Return ``N_eff`` of a bin with its bootstrap interval, and the limits for 0 to 12 stars."""
    terms = star_worth(table, radius, period)
    rng = np.random.default_rng(SEED)
    means = [float(rng.choice(terms, size=len(terms)).mean()) for _ in range(BOOTSTRAPS)]
    n_eff = pool * float(terms.mean())
    low, high = (pool * float(q) for q in np.percentile(means, [2.5, 97.5]))
    limits = {
        f"limit_{n}": float(chi2.ppf(CONFIDENCE, 2 * (n + 1)) / 2) / n_eff if n_eff else math.inf
        for n in range(13)
    }
    return {"n_eff": n_eff, "low": low, "high": high, **limits}


def report() -> None:
    """Write the shares, ``N_eff`` and the limits for every count that may be needed."""
    out = out_dir()
    pool = int(json.loads((out / "pool.json").read_text(encoding="utf-8"))["stars"])
    # A star that failed and was run again has two lines: the last one counts.
    latest = {int(x["tic_id"]): x for x in lines(out / "planets.jsonl")}
    table = pd.DataFrame(list(latest.values()))
    if "failed" not in table:
        table["failed"] = None
    table["kept"] = table["kept"].eq(other=True)
    table["found"] = table["found"].eq(other=True)
    took = table[(table["refused"] == "") & table["failed"].isna()]
    groups: dict[str, Any] = {}
    for title, column, bins in (
        ("radius_rjup", "radius_rjup", RADIUS_BINS),
        ("period_days", "period_days", PERIOD_BINS),
        ("covered_transits", "covered_transits", ((1, 1), (2, 2), (3, 10_000))),
        ("tmag", "tmag", TMAG_BINS),
    ):
        groups[title] = {}
        for low, high in bins:
            values = took[column]
            inside = took[
                (values >= low)
                & ((values < high) if title != "covered_transits" else (values <= high))
            ]
            groups[title][f"{low} to {high}"] = {
                "found": share(int(inside["found"].sum()), len(inside)),
                "kept": share(int(inside["kept"].sum()), len(inside)),
            }
    lost = took[took["found"] & ~took["kept"]]
    result = {
        "label": LABEL,
        "pool": pool,
        "drawn": len(table),
        "complete": len(table) == STARS and not table["failed"].notna().any(),
        "failed": int(table["failed"].notna().sum()),
        "no_part": table.loc[table["refused"] != "", "refused"].value_counts().to_dict(),
        "planets": len(took),
        "promoted_there_before": int(took["promoted_there_before"].eq(other=True).sum()),
        "found": share(int(took["found"].sum()), len(took)),
        "kept": share(int(took["kept"].sum()), len(took)),
        "by": groups,
        "found_but_removed_by": pd.Series(
            [r for reasons in lost["reasons"] for r in {p for x in reasons for p in x.split("; ")}],
            dtype=object,
        )
        .value_counts()
        .to_dict(),
        "found_not_kept_but_listed_as_repeating": int((lost["repeating"] == "consistent").sum()),
        "n_eff": {
            f"{r[0]} to {r[1]} RJ, {p[0]:g} to {p[1]:g} d": stars_worth(table, pool, r, p)
            for r in LIMIT_BINS
            for p in LIMIT_PERIODS
        },
    }
    write_text(out / "result.json", json.dumps(result, indent=1, default=str))
    print(json.dumps(result, indent=1, default=str))


def main() -> None:
    """Run one step."""
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4  # noqa: PLR2004 - a step and a number
    match sys.argv[1:2]:
        case ["plan"]:
            plan(workers)
        case ["check"]:
            check(workers)
        case ["run"]:
            run(workers)
        case ["report"]:
            report()
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
