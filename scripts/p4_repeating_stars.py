# ruff: noqa: E501 - table rows are kept on one line each
"""The stars that only the repeating rule removed (docs/reports/p4-repeating-stars.md).

Usage: python scripts/p4_repeating_stars.py stars|planets|fits|report [<workers>]

- ``stars`` (P1 to P4): every star of campaigns 21 to 108 with a clean TCE, one
  line each in ``stars.jsonl``.
- ``planets`` (P6): the made-up planets of the recovery that the repeating rule
  took part in removing, searched again and read by P1 to P3, ``planets.jsonl``.
- ``fits`` (P6): T3J on 60 of those that pass, ``fits.jsonl``.
- ``report``: ``result.json``.

Every step goes on where it stopped. Everything goes to
``<data>/previews/repeating_stars/``; nothing in a campaign, its triage or the
recovery is changed. Exploratory; nothing is called a planet.
"""

import json
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import p4_joint_fit as joint
import p4_planet_recovery as recovery6000
from golge.campaign.explore import RSUN_IN_RJUP, preview_dir
from golge.config import load_config
from golge.data.atomic import write_text
from golge.vetting import shape

LABEL = "exploratory, validation incomplete"
ONLY = "repeating events"
CAMPAIGNS = range(21, 109)
MIN_PERIOD_DAYS = 10.0
FIT_SEED, FITS = 20270104, 60
COLUMNS = [
    "tic_id",
    "tce_id",
    "kind",
    "snr",
    "t0_btjd",
    "t0_2_btjd",
    "duration_days",
    "depth",
    "triage_reasons",
    "known_object",
]


def out_dir() -> Path:
    """Return ``<data>/previews/repeating_stars``."""
    return preview_dir("repeating_stars")


def clean_tces(table: pd.DataFrame) -> pd.DataFrame:
    """Return the TCEs on which the repeating rule is the only one set, on no known object (P1)."""
    alone = table["triage_reasons"].fillna("").astype(str) == ONLY
    return table[alone & ~table["known_object"].astype(bool)]


def events_of(tce: Mapping[str, Any]) -> list[float]:
    """Return the event times of a TCE: two for a duo, else one."""
    second = pd.to_numeric(pd.Series([tce.get("t0_2_btjd")]), errors="coerce").iloc[0]
    pair = str(tce["kind"]) == "duo" and np.isfinite(second)
    return [float(tce["t0_btjd"]), *([float(second)] if pair else [])]


def first_event(clean: pd.DataFrame) -> tuple[list[float], float]:
    """Return the event times and T14 that J2 starts from (P2)."""
    for kind in ("single", "duo", "periodic"):
        own = clean[clean["kind"].astype(str) == kind]
        if len(own):
            best = own.sort_values("snr", ascending=False).iloc[0].to_dict()
            return events_of({str(k): v for k, v in best.items()}), float(best["duration_days"])
    msg = "a star without a clean TCE was read"
    raise ValueError(msg)


def unexplained(clean: pd.DataFrame, found: joint.Ephemeris, t14: float) -> list[float]:
    """Return the clean single and duo events more than one T14 from every epoch (P2)."""
    out = []
    for tce in clean[clean["kind"].astype(str) != "periodic"].to_dict("records"):
        for t in events_of({str(k): v for k, v in tce.items()}):
            nearest = found.t0 + round((t - found.t0) / found.period) * found.period
            if abs(t - nearest) > t14:
                out.append(t)
    return sorted(set(out))


def read_star(points: pd.DataFrame, clean: pd.DataFrame) -> dict[str, Any]:
    """Run P2 and P3 on a star's searched points; ``stopped`` says where it ended, "" when it passes."""
    vetted, t14 = first_event(clean)
    out: dict[str, Any] = {"t14_days": t14, "first_events": vetted, "clean_tces": len(clean)}
    boxes = joint.box_depths(points, t14)
    found, why = joint.find_period(boxes, vetted, t14)
    if found is None:
        return out | {"stopped": "no period", "why": why}
    out["ephemeris"] = asdict(found)
    extra = unexplained(clean, found, t14)
    if extra:
        return out | {"stopped": "unexplained dips", "why": f"{len(extra)} events off the period"}
    signs = joint.binary_signs(boxes, found)
    out["signs"] = signs
    if signs["odd_even_differ"]:
        return out | {
            "stopped": "odd and even dips differ",
            "why": f"{signs['odd_even_sigma']:.1f} sigma",
        }
    if signs["secondary_seen"]:
        return out | {
            "stopped": "secondary eclipse",
            "why": f"{signs['secondary_sigma']:.1f} sigma",
        }
    return out | {"stopped": "", "why": ""}


def fit_star(points: pd.DataFrame, star: shape.Star, read: Mapping[str, Any]) -> dict[str, Any]:
    """Run T3J (P4) on a star that passed P2 and P3."""
    found, t14 = joint.Ephemeris(**read["ephemeris"]), float(read["t14_days"])
    return joint.fit_and_judge(
        points, joint.box_depths(points, t14), found, star, t14, found.cycles
    )


def star_points(campaign: str, tic: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return a star's points and segments."""
    root = recovery6000.campaign_root(campaign) / "lightcurves"
    return (
        pd.read_parquet(root / f"tic{tic}_points.parquet"),
        pd.read_parquet(root / f"tic{tic}_segments.parquet"),
    )


# --- the real stars -----------------------------------------------------------


def one_star(task: tuple[str, int]) -> dict[str, Any]:
    """Run P2 to P4 on one star of a campaign."""
    began = time.time()
    campaign, tic = task
    table = pd.read_csv(
        preview_dir(campaign) / "triage2" / "triage2_tces.csv", usecols=COLUMNS, low_memory=False
    )
    clean = clean_tces(table[table["tic_id"].astype("int64") == tic])
    points = joint.searched(*star_points(campaign, tic))
    line: dict[str, Any] = {"campaign": campaign, "tic_id": tic, **read_star(points, clean)}
    if not line["stopped"]:
        star = joint.host_star(campaign, tic)
        if star is None:
            line |= {"T3J": joint.INCONCLUSIVE, "reason": "no stellar parameters"}
        else:
            line |= fit_star(points, star, line)
        line["short_period"] = bool(line["ephemeris"]["period"] < MIN_PERIOD_DAYS)
        line["goes_on"] = bool(line["T3J"] == joint.PASS and not line["short_period"])
    return line | {"seconds": round(time.time() - began, 1)}


def stars(workers: int) -> None:
    """Run every star of P1 that has no line yet."""
    tasks = []
    for number in CAMPAIGNS:
        path = preview_dir(f"campaign-{number}") / "triage2" / "triage2_tces.csv"
        if path.is_file():
            clean = clean_tces(pd.read_csv(path, usecols=COLUMNS, low_memory=False))
            tasks += [(f"campaign-{number}", int(t)) for t in sorted(set(clean["tic_id"]))]
    run_all(one_star, tasks, out_dir() / "stars.jsonl", workers)


# --- P6: the made-up planets --------------------------------------------------


def with_planet(row: Mapping[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame, Any]:
    """Search a star again with its planet of the recovery; return its points, verdicts and planet."""
    import p3_triage_recovery as recovery  # noqa: PLC0415
    from golge import cli  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    campaign, tic = str(row["campaign"]), int(row["tic_id"])
    need = float(load_config("validation")["injection"]["duo_epoch_coverage"])
    cfgs = (load_config("search"), load_config("detrend"))
    cover = cli._star_coverage(recovery6000.job_for(row, Path(), None), cfgs).coverage  # noqa: SLF001 - as in the recovery
    points, segments = star_points(campaign, tic)
    span = (float(points["time_btjd"].min()), float(points["time_btjd"].max()))
    injection, _ = recovery6000.draw_planet(row, span, cover, need)
    if injection is None:
        msg = f"TIC {tic} lost its planet"
        raise RuntimeError(msg)
    with tempfile.TemporaryDirectory(prefix="golge-planet-") as folder:
        search_star(recovery6000.job_for(row, Path(folder), injection))
        promoted = recovery.promoted_of(Path(folder) / f"tic{tic}_tces.parquet")
    table, _ = recovery6000.judged(
        recovery6000.campaign_context(campaign), tic, promoted, injection
    )
    return joint.searched(recovery.injected_points(points, injection), segments), table, injection


def one_planet(row: Mapping[str, Any]) -> dict[str, Any]:
    """Run P1 to P3 on one made-up planet."""
    points, table, injection = with_planet(row)
    clean = clean_tces(table)
    line: dict[str, Any] = {"campaign": row["campaign"], "tic_id": int(row["tic_id"])}
    if clean.empty:
        return line | {"stopped": "no clean TCE", "why": ""}
    line |= read_star(points, clean)
    if "ephemeris" in line:
        times = np.array(line["ephemeris"]["times"])
        true = (
            injection.t0_btjd
            + np.round((times - injection.t0_btjd) / injection.period_days) * injection.period_days
        )
        span = times.max() - times.min()
        apart = (
            abs(line["ephemeris"]["period"] - injection.period_days) * span / injection.period_days
        )
        line["right_period"] = bool(
            np.abs(times - true).max() <= 0.5 * injection.duration_days
            and apart <= 0.5 * injection.duration_days
        )
    return line


def removed_planets() -> list[dict[str, Any]]:
    """Return the planned rows of the recovery's planets that the repeating rule took part in removing."""
    rows = recovery6000.planned()
    latest = {
        int(x["tic_id"]): x for x in recovery6000.lines(recovery6000.out_dir() / "planets.jsonl")
    }
    return [
        rows[tic]
        for tic, x in sorted(latest.items())
        if x.get("found") and not x["kept"] and any(ONLY in r for r in x["reasons"])
    ]


def planets(workers: int) -> None:
    """Run P1 to P3 on every removed planet that has no line yet."""
    rows = sorted(
        removed_planets(), key=lambda r: (int(str(r["campaign"]).split("-")[1]), int(r["tic_id"]))
    )
    run_all(one_planet, rows, out_dir() / "planets.jsonl", workers)


def one_fit(row: Mapping[str, Any]) -> dict[str, Any]:
    """Fit one made-up planet that passed P1 to P3."""
    points, table, injection = with_planet(row)
    line: dict[str, Any] = {"campaign": row["campaign"], "tic_id": int(row["tic_id"])}
    line |= read_star(points, clean_tces(table))
    star = joint.host_star(str(row["campaign"]), int(row["tic_id"]))
    if star is None:
        return line | {"T3J": joint.INCONCLUSIVE, "reason": "no stellar parameters"}
    line |= fit_star(points, star, line)
    line["true_radius_rjup"] = (
        float(injection.radius_ratio) * float(row["radius_rsun"]) * RSUN_IN_RJUP
    )
    return line


def fits(workers: int) -> None:
    """Fit 60 of the made-up planets that pass P1 to P3."""
    passed = sorted(
        int(x["tic_id"])
        for x in recovery6000.lines(out_dir() / "planets.jsonl")
        if x.get("stopped") == ""
    )
    drawn = np.random.default_rng(FIT_SEED).permutation(len(passed))[:FITS]
    rows = recovery6000.planned()
    run_all(one_fit, [rows[passed[i]] for i in drawn], out_dir() / "fits.jsonl", workers)


# --- the runner and the report ------------------------------------------------


def key_of(task: Any) -> tuple[str, int]:  # noqa: ANN401 - a pair or a planned row
    """Return the campaign and star of a task."""
    return (
        (str(task[0]), int(task[1]))
        if isinstance(task, tuple)
        else (str(task["campaign"]), int(task["tic_id"]))
    )


def attempt(work: Callable[[Any], dict[str, Any]], task: Any) -> dict[str, Any]:  # noqa: ANN401
    """Return a task's line; a failure is written as its reason and stops nothing."""
    try:
        return work(task)
    except Exception as exc:  # noqa: BLE001 - counted and reported, never silent
        campaign, tic = key_of(task)
        return {"campaign": campaign, "tic_id": tic, "failed": f"{type(exc).__name__}: {exc}"[:400]}


def run_all(
    work: Callable[[Any], dict[str, Any]], tasks: Sequence[Any], target: Path, workers: int
) -> None:
    """Run the tasks without a line yet and append one line for each."""
    target.parent.mkdir(parents=True, exist_ok=True)
    done = {
        (x["campaign"], int(x["tic_id"])) for x in recovery6000.lines(target) if not x.get("failed")
    }
    todo = [t for t in tasks if key_of(t) not in done]
    print(f"{target.name}: {len(tasks)} in all, {len(todo)} to run", flush=True)
    with ProcessPoolExecutor(workers) as pool, target.open("a", encoding="utf-8") as handle:
        for n, future in enumerate(as_completed([pool.submit(attempt, work, t) for t in todo]), 1):
            line = future.result()
            handle.write(json.dumps(line, default=str) + "\n")
            handle.flush()
            said = line.get("failed") or line.get("stopped") or line.get("T3J") or "passes"
            print(time.strftime("%H:%M:%S"), n, "of", len(todo), line["tic_id"], said, flush=True)


def counted(path: Path, column: str) -> dict[str, int]:
    """Return how often each value of a column stands in a file's last lines."""
    latest = {(x["campaign"], x["tic_id"]): x for x in recovery6000.lines(path)}
    values = [(x.get("failed") and "failed") or x.get(column, "") for x in latest.values()]
    return {str(k): int(v) for k, v in pd.Series(values, dtype=object).value_counts().items()}


def report() -> None:
    """Write the counts of every step and ``N_eff`` with the planets brought back (P6)."""
    out = out_dir()
    again = {int(x["tic_id"]): x for x in recovery6000.lines(out / "planets.jsonl")}
    fitted = {int(x["tic_id"]): x for x in recovery6000.lines(out / "fits.jsonl")}
    back = {t for t, x in again.items() if x.get("stopped") == ""}
    passed = sum(x.get("T3J") == joint.PASS for x in fitted.values())
    rate = passed / len(fitted) if fitted else 0.0
    pool = int(
        json.loads((recovery6000.out_dir() / "pool.json").read_text(encoding="utf-8"))["stars"]
    )
    latest = {
        int(x["tic_id"]): x for x in recovery6000.lines(recovery6000.out_dir() / "planets.jsonl")
    }
    table = pd.DataFrame(list(latest.values()))
    first = table["kept"].eq(other=True)
    returned = table["tic_id"].astype(int).isin(back) & ~first
    worth = {}
    for radius in recovery6000.LIMIT_BINS:
        for period in recovery6000.LIMIT_PERIODS:
            before = recovery6000.star_worth(table.assign(kept=first), radius, period)
            added = recovery6000.star_worth(table.assign(kept=returned), radius, period)
            worth[f"{radius[0]} to {radius[1]} RJ, {period[0]:g} to {period[1]:g} d"] = {
                "before": pool * float(before.mean()),
                "with_the_rule": pool * float((before + rate * added).mean()),
            }
    result = {
        "label": LABEL,
        "stars_stopped": counted(out / "stars.jsonl", "stopped"),
        "stars_T3J": counted(out / "stars.jsonl", "T3J"),
        "planets_stopped": counted(out / "planets.jsonl", "stopped"),
        "planets_that_pass_with_the_right_period": sum(
            bool(again[t].get("right_period")) for t in back
        ),
        "fits": len(fitted),
        "fits_T3J": counted(out / "fits.jsonl", "T3J"),
        "n_eff": worth,
    }
    write_text(out / "result.json", json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))


def main() -> None:
    """Run one step."""
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4  # noqa: PLR2004 - a step and a number
    steps: dict[str, Callable[[], None]] = {
        "stars": lambda: stars(workers),
        "planets": lambda: planets(workers),
        "fits": lambda: fits(workers),
        "report": report,
    }
    if sys.argv[1:2] == [] or sys.argv[1] not in steps:
        raise SystemExit(__doc__)
    steps[sys.argv[1]]()


if __name__ == "__main__":
    main()
