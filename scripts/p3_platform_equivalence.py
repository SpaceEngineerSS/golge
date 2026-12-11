"""Platform equivalence of the search: ten fixed campaign-2 stars, searched again and compared.

Stars, tables and tolerances: ``configs/equivalence.toml``; the comparison:
``golge.validation.equivalence``. Label of every output: exploratory,
validation incomplete; nothing here is a result.

Usage (GOLGE_DATA_DIR as for any command):

  python scripts/p3_platform_equivalence.py reference
      On the platform whose results are the reference (the development
      machine): copy the ten stars' inputs (selection, file list, stellar
      parameters, veto intervals) and their finished search outputs from the
      reference campaign into ``<data>/equivalence/reference``. Runs no
      search.

  python scripts/p3_platform_equivalence.py run
      On the platform to be checked: build the campaign ``equivalence`` from
      the reference package, fetch the ten stars' light curves through the
      indexed path, search them with the campaign search (the same bases,
      policy and veto intervals) and compare. Resumable; about 2 minutes.

  python scripts/p3_platform_equivalence.py compare
      Compare again without fetching or searching.

``run`` and ``compare`` write ``<data>/campaigns/equivalence/equivalence_report.txt``
(and ``.json``) and end with exit status 0 (equivalent), 1 (not equivalent)
or 2 (the comparison is not valid: other bases, or a star without output).
"""

import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.paths import data_dir
from golge.validation.equivalence import compare_tables

LABEL = "exploratory, validation incomplete"
EQUIVALENT, DIFFERENT, INVALID = 0, 1, 2
NL = chr(10)
# The tag of the reference in force (configs/equivalence.toml [reference]):
# it names the package and the campaign directory of a comparison, so that a
# reference made with newer search code lies beside the earlier one and a
# platform that compared against the earlier one searches again.
TAG = str(load_config("equivalence").get("reference", {}).get("tag", ""))
NAME = f"equivalence-{TAG}" if TAG else "equivalence"


def package_dir() -> Path:
    """Return the directory of the reference package."""
    return data_dir() / "equivalence" / (f"reference-{TAG}" if TAG else "reference")


def where() -> dict[str, str]:
    """Return what identifies this platform in a report."""
    import numpy as np  # noqa: PLC0415
    import scipy  # noqa: PLC0415

    return {
        "system": f"{platform.system()} {platform.release()} {platform.machine()}",
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "pandas": pd.__version__,
    }


def reference() -> int:
    """Write the reference package from the reference campaign's finished outputs."""
    cfg = load_config("equivalence")
    stars = [int(t) for t in cfg["stars"]["tic_ids"]]
    source = campaign_dir(str(cfg["stars"]["campaign"]))
    out = package_dir()
    (out / "search").mkdir(parents=True, exist_ok=True)
    selection = pd.read_parquet(source / "selection.parquet")
    chosen = selection[selection["tic_id"].astype(int).isin(stars) & selection["selected"]]
    if sorted(chosen["tic_id"].astype(int)) != sorted(stars):
        print("not every star of configs/equivalence.toml is a selected star of the campaign")
        return INVALID
    chosen.to_parquet(out / "selection.parquet", index=False)
    files = pd.read_parquet(source / "files.parquet")
    files[files["tic_id"].astype(int).isin(stars)].to_parquet(out / "files.parquet", index=False)
    params = pd.read_parquet(source / "tic_params.parquet")
    params[params["ID"].astype(int).isin(stars)].to_parquet(out / "tic_params.parquet", index=False)
    shutil.copy2(source / "veto_intervals.parquet", out / "veto_intervals.parquet")
    # A tagged reference is searched here, now, with the code as it is: the
    # campaign's stored outputs belong to the search code of their day.
    note = "search outputs copied from the campaign as it was searched; no search was run"
    if TAG:
        root = campaign_dir(NAME)
        prepare(root)
        failures = fetch(root)
        if failures or search(root):
            print(NL.join(failures) or f"a search job failed; see the logs under {root / 'logs'}")
            return INVALID
        source = root
        note = (
            f"the ten stars searched on this platform with the code in force for tag {TAG}; "
            f"inputs from {cfg['stars']['campaign']}"
        )
    copied = 0
    for tic in stars:
        found = sorted((source / "search" / "observed").glob(f"tic{tic}_*"))
        if not any(p.name == f"tic{tic}_summary.json" for p in found):
            print(f"TIC {tic} has no search summary in {source}")
            return INVALID
        for path in found:
            shutil.copy2(path, out / "search" / path.name)
            copied += 1
    record = {
        "label": LABEL,
        "campaign": str(cfg["stars"]["campaign"]),
        "tic_ids": stars,
        "platform": where(),
        "tag": TAG,
        "note": note,
    }
    (out / "reference.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    print(f"reference package: {out} ({len(stars)} stars, {copied} output files)")
    return EQUIVALENT


def prepare(root: Path) -> None:
    """Build the equivalence campaign's inputs from the package (existing files are kept)."""
    package = package_dir()
    root.mkdir(parents=True, exist_ok=True)
    (root / "LABEL.txt").write_text(LABEL + "\n", encoding="utf-8")
    for name in (
        "selection.parquet",
        "files.parquet",
        "tic_params.parquet",
        "veto_intervals.parquet",
    ):
        if not (root / name).is_file():
            shutil.copy2(package / name, root / name)


def fetch(root: Path) -> list[str]:
    """Fetch the stars that have no tables yet; return the failures."""
    from golge.campaign.fetch import fetch_indexed_in_batches  # noqa: PLC0415
    from golge.data import bulk_index  # noqa: PLC0415

    files = bulk_index.files_of(pd.read_parquet(root / "files.parquet"))
    failures: list[str] = []
    results = fetch_indexed_in_batches(
        files,
        root / "lightcurves",
        connections=int(load_config("runtime")["download"]["aws_connections"]),
        batch=len(files),
        after_batch=lambda done: failures.extend(
            f"TIC {r.tic_id}: {'; '.join(r.failures)[:200]}" for r in done if r.failures
        ),
    )
    print(f"fetched now: {len(results)} stars; failures: {len(failures)}")
    for result in results:
        if result.failures:
            for suffix in ("segments", "points"):
                (root / "lightcurves" / f"tic{result.tic_id}_{suffix}.parquet").unlink(
                    missing_ok=True
                )
    return failures


def search(root: Path) -> int:
    """Search the ready stars not searched yet (the campaign search); return the failed jobs."""
    from golge import cli  # noqa: PLC0415
    from golge.campaign.runner import run_jobs  # noqa: PLC0415
    from golge.process import background  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    background(load_config("runtime")["process"])
    jobs, states = cli._validation_jobs(root)  # noqa: SLF001 - the campaign search's own job list
    states.to_parquet(root / "search_status.parquet", index=False)
    print(f"stars: {states['state'].value_counts().to_dict()}; {len(jobs)} ready jobs")
    outcomes = run_jobs(search_star, jobs, root / "manifest.duckdb", workers=2)
    return sum(1 for o in outcomes if o["status"] != "done")


def _star_tables(tic: int, cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Return the comparison rows of one star's tables, by table name."""
    package, ours = package_dir() / "search", campaign_dir(NAME) / "search" / "observed"
    rules = cfg["compare"]
    out: dict[str, list[dict[str, Any]]] = {}
    for table in [*rules["verdict_tables"], *rules["reported_tables"]]:
        ref_path = package / f"tic{tic}_{table}.parquet"
        new_path = ours / f"tic{tic}_{table}.parquet"
        if not ref_path.is_file() and not new_path.is_file():
            continue
        if ref_path.is_file() != new_path.is_file():
            out[table] = [
                {
                    "column": "(file)",
                    "rule": "written on both platforms",
                    "rows": 0,
                    "largest": float("inf"),
                    "limit": 0.0,
                    "ok": False,
                }
            ]
            continue
        out[table] = compare_tables(
            pd.read_parquet(ref_path), pd.read_parquet(new_path), cfg["tolerance"], rules["ignore"]
        )
    return out


def _not_comparable(tic: int, cfg: dict[str, Any]) -> str:
    """Return why a star's outputs cannot be compared, or an empty string."""
    mine = campaign_dir(NAME) / "search" / "observed" / f"tic{tic}_summary.json"
    theirs = package_dir() / "search" / f"tic{tic}_summary.json"
    if not mine.is_file():
        return f"TIC {tic}: no search output here"
    a = json.loads(theirs.read_text(encoding="utf-8"))
    b = json.loads(mine.read_text(encoding="utf-8"))
    unequal = [k for k in cfg["compare"]["summary_keys"] if a.get(k) != b.get(k)]
    if unequal:
        return f"TIC {tic}: the summaries differ in {unequal} (not the same inputs)"
    return ""


def compare(root: Path) -> int:  # noqa: C901 - one linear report
    """Compare the campaign's outputs with the package; write the report; return the status."""
    cfg = load_config("equivalence")
    stars = [int(t) for t in cfg["stars"]["tic_ids"]]
    tolerance, rules = cfg["tolerance"], cfg["compare"]
    there = json.loads((package_dir() / "reference.json").read_text(encoding="utf-8"))
    lines = [
        f"Platform equivalence of the search. Label: {LABEL}.",
        f"reference: {there['platform']}",
        f"here:      {where()}",
        (
            f"limits: max_z {tolerance['max_z']}, rtol {tolerance['rtol']}, "
            f"atol {tolerance['atol']} (configs/equivalence.toml)"
        ),
        "",
    ]
    record: dict[str, Any] = {"label": LABEL, "here": where(), "stars": {}}
    invalid: list[str] = []
    failed: list[str] = []
    worst: dict[tuple[str, str], dict[str, Any]] = {}
    for tic in stars:
        reason = _not_comparable(tic, cfg)
        if reason:
            invalid.append(reason)
            continue
        star = _star_tables(tic, cfg)
        record["stars"][str(tic)] = star
        parts = []
        for table, rows in star.items():
            bad = [str(r["column"]) for r in rows if not r["ok"]]
            if bad and table in rules["verdict_tables"]:
                failed.append(f"TIC {tic} {table}: {bad}")
            parts.append(f"{table} {rows[0]['rows']} rows {'DIFFER' if bad else 'ok'}")
            for row in rows:
                key = (table, str(row["column"]))
                if key not in worst or float(row["largest"]) > float(worst[key]["largest"]):
                    worst[key] = {**row, "tic_id": tic}
        lines.append(f"TIC {tic}: " + ", ".join(parts))
    lines += ["", "Largest difference of every column over the stars (0 = identical):"]
    order = sorted(worst.items(), key=lambda kv: (kv[0][0] not in rules["verdict_tables"], kv[0]))
    for (table, column), row in order:
        lines.append(
            f"  {'ok    ' if row['ok'] else 'DIFFER'} {table:14s} {column:24s} "
            f"largest {float(row['largest']):.3g} (limit {row.get('limit', '')}; "
            f"{row['rule']}; TIC {row['tic_id']})"
        )
    beside = sorted(
        f"{table}.{column}"
        for (table, column), row in worst.items()
        if not row["ok"] and table in rules["reported_tables"]
    )
    if invalid:
        status, verdict = INVALID, "NOT VALID: " + "; ".join(invalid)
    elif failed:
        status, verdict = DIFFERENT, "NOT EQUIVALENT: " + "; ".join(failed)
    else:
        status = EQUIVALENT
        verdict = f"EQUIVALENT: the TCE tables of {len(stars)} stars agree within the limits"
    lines += ["", f"VERDICT: {verdict}"]
    if beside:
        lines.append(f"Outside the limits in the tables reported beside the verdict: {beside}")
    record.update({"status": status, "verdict": verdict, "outside_in_reported_tables": beside})
    (root / "equivalence_report.txt").write_text(NL.join(lines) + NL, encoding="utf-8")
    (root / "equivalence_report.json").write_text(
        json.dumps(record, indent=1, default=str), encoding="utf-8"
    )
    print(NL.join(lines))
    print(f"report: {root / 'equivalence_report.txt'}")
    return status


def main() -> int:
    """Run the command named on the command line."""
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "reference":
        return reference()
    if command not in {"run", "compare"}:
        print(__doc__)
        return INVALID
    root = campaign_dir(NAME)
    if command == "run":
        prepare(root)
        failures = fetch(root)
        if failures:
            print("\n".join(failures))
            return INVALID
        if search(root):
            print("a search job failed; see the logs under", root / "logs")
            return INVALID
    return compare(root)


if __name__ == "__main__":
    sys.exit(main())
