"""Check an ``explore-bases`` attempt of a queued campaign for an empty answer of the TIC query.

``explore-bases`` takes the candidates of every basis from one TIC query of
the field. On 2026-12-06 that query came back empty for campaign 3 (a
``NoResultsWarning`` in the log, no error), so every CCD-sector of the
addendum was recorded without a basis "for fewer than basis_min basis
stars", and the search then ran on those decisions. An empty answer for a
field in which the target draw found thousands of stars is a failure of the
service, not a property of the field.

This check runs after each attempt (``scripts/p3_campaign_chain.sh``). The
attempt counts as failed by the network when its log holds the empty-answer
warning, or when every CCD-sector it decided has an empty plan (no star
drawn at all). The decisions of that attempt with an empty plan are then
moved aside (never deleted) to
``gate_bases/stages/withdrawn_<utc>_empty_tic_answer/``, so that a rerun
builds them, and the check prints a line that the chain reads as a network
failure. A CCD-sector decided without a basis from a plan that holds stars
is a real decision and is never touched.

usage: python scripts/p3_campaign_bases_check.py <campaign> <attempt start, epoch seconds> <log>
exit: 0 nothing to withdraw; 75 an empty answer, decisions withdrawn
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.paths import data_dir

EMPTY_ANSWER = "Query returned no results"
REASON = "fewer than basis_min basis stars"
NETWORK_EXIT = 75


def empty_decisions(work: Path, keys: list[str], since: float) -> list[str]:
    """Return the CCD-sectors decided since ``since`` without a basis from an empty plan."""
    found = []
    for key in keys:
        summary_path = work / "retention" / f"{key}_summary.json"
        plan_path = work / "retention" / f"{key}_plan.parquet"
        if not summary_path.is_file() or not plan_path.is_file():
            continue
        if summary_path.stat().st_mtime < since:
            continue
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if (
            summary.get("basis") is False
            and summary.get("n_basis") == 0
            and summary.get("n_retention") == 0
            and summary.get("reason") == REASON
            and len(pd.read_parquet(plan_path)) == 0
        ):
            found.append(key)
    return found


def decided_since(work: Path, keys: list[str], since: float) -> list[str]:
    """Return the CCD-sectors whose summary was written since ``since``."""
    paths = {key: work / "retention" / f"{key}_summary.json" for key in keys}
    return [k for k, p in paths.items() if p.is_file() and p.stat().st_mtime >= since]


def main() -> int:
    """Withdraw the decisions of an attempt that drew nothing; return the exit code."""
    name, since, log = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3])
    data = data_dir().resolve()
    work = campaign_dir("cotrend") / "gate_bases"
    addendum_path = work / f"policy_{name}.json"
    if not addendum_path.is_file():
        return 0
    keys = list(json.loads(addendum_path.read_text(encoding="utf-8"))["build"])
    empty = empty_decisions(work, keys, since)
    decided = decided_since(work, keys, since)
    warned = EMPTY_ANSWER in log.read_text(encoding="utf-8", errors="replace")
    if not empty or not (warned or len(empty) == len(decided)):
        return 0
    target = work / "stages" / f"withdrawn_{datetime.now(UTC):%Y%m%dT%H%M%SZ}_empty_tic_answer"
    moves = [
        (work / "retention" / f"{key}_{part}", target / f"{key}_{part}")
        for key in empty
        for part in ("summary.json", "plan.parquet")
    ]
    for source, dest in moves:
        if data not in source.resolve().parents or data not in dest.resolve().parents:
            print(f"a path outside the data directory, nothing moved: {source} -> {dest}")
            return 1
    target.mkdir(parents=True, exist_ok=False)
    (target / "moved.json").write_text(
        json.dumps([{"from": str(s), "to": str(d)} for s, d in moves], indent=1), encoding="utf-8"
    )
    for source, dest in moves:
        source.rename(dest)
    print(
        f"no response from MAST: the TIC query of the field returned no stars "
        f"({len(empty)} of {len(decided)} CCD-sectors decided in this attempt drew nothing); "
        f"their decisions were moved aside to {target} and the step is to be rerun"
    )
    return NETWORK_EXIT


if __name__ == "__main__":
    sys.exit(main())
