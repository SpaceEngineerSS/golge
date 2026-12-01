"""Measure and freeze the cotrending state of fold 1's QLP star-sectors (operator rule, 2026-12-01).

Usage: python scripts/p3_gate_fold1_bases.py [--freeze | --check]

The rule (ADR 0001, amendment of 2026-12-01, fixed before the corrected duo
results existed): if at least ``FAST_PATH_MIN_FRACTION`` of fold 1's QLP
star-sectors lie on a CCD-sector that already has a basis, fold 1 is searched
with the existing bases (fast path) and the rest uncotrended, with the
uncotrended thresholds; below it, bases are built for every CCD-sector with
at least ``[bases] min_stars`` fold 1 stars before the search.

A QLP star-sector is one of a star's stitched QLP sectors
(``golge.validation.run.star_keys``); its state comes from the frozen basis
policy and the bases on disk (``golge.cotrend.stream_bases.policy_status``):
"basis" (cotrended), or "none" / "uncotrended" (searched uncotrended).

Prints the counts, the fraction and the path. With ``--freeze`` it also
writes ``<gate>/stages/fold1_bases.json`` (the list of every star-sector's
state, with its sha256) once; an existing file is left unchanged. It refuses
before every fold 1 star is fetched. With ``--check`` (run by
``scripts/p3_gate_fold1_run.sh`` before every search round) it exits 1 unless
the frozen file exists, names the fast path, and every star-sector's state
today equals the frozen one. Nothing is searched.
"""

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.stream_bases import key_name, policy_status
from golge.validation.run import star_keys

# The operator's threshold between the fast path and new bases (a decision
# rule of 2026-12-01 for this one fold, not a pipeline tunable).
FAST_PATH_MIN_FRACTION = 0.5
FAST_PATH = "fast path: existing bases only"
BUILD_PATH = "build bases for CCD-sectors with at least min_stars fold 1 stars"


def star_sector_states(gate: Path) -> dict[str, dict[str, str]]:
    """Return each fetched fold 1 star's QLP CCD-sectors with their states; refuse if incomplete."""
    apply_cfg = load_config("cotrend")["apply"]
    priority = list(load_config("search")["stitch"]["priority"])
    work = campaign_dir("cotrend") / "gate_bases"
    source = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    decided = [work, campaign_dir("cotrend") / "adopt"]
    policy = json.loads((work / "policy.json").read_text(encoding="utf-8"))
    selection = pd.read_parquet(gate / "selection.parquet")
    selection = selection[selection["selected"]]
    if set(selection["fold"]) != {1}:
        msg = "the gate's star list is not fold 1 (run golge gate-prepare --fold 1)"
        raise SystemExit(msg)
    states: dict[str, dict[str, str]] = {}
    for tic in (int(t) for t in selection["tic_id"]):
        path = gate / "lightcurves" / f"tic{tic}_segments.parquet"
        if not path.is_file():
            continue
        keys = star_keys(pd.read_parquet(path), priority)
        states[str(tic)] = {key_name(k): policy_status(k, source, decided, policy) for k in keys}
    if len(states) < len(selection):
        msg = f"{len(selection) - len(states)} of {len(selection)} fold 1 stars are not fetched yet"
        raise SystemExit(msg)
    return states


def measure(states: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Return the counts, the cotrended fraction and the path the rule gives."""
    min_stars = int(load_config("validation")["bases"]["min_stars"])
    counts = Counter(s for per_star in states.values() for s in per_star.values())
    total = sum(counts.values())
    fraction = counts["basis"] / total if total else float("nan")
    stars_on = Counter(
        k for per_star in states.values() for k, s in per_star.items() if s != "basis"
    )
    return {
        "fold": 1,
        "stars": len(states),
        "stars_with_qlp": sum(bool(v) for v in states.values()),
        "qlp_star_sectors": total,
        "by_state": dict(sorted(counts.items())),
        "cotrended_fraction": fraction,
        "fast_path_min_fraction": FAST_PATH_MIN_FRACTION,
        "path": FAST_PATH if fraction >= FAST_PATH_MIN_FRACTION else BUILD_PATH,
        "ccd_sectors_without_basis": len(stars_on),
        "ccd_sectors_min_stars_would_build": sum(n >= min_stars for n in stars_on.values()),
        "states": states,
    }


def check(out: Path, states: dict[str, dict[str, str]]) -> None:
    """Exit 1 unless the frozen list exists, names the fast path and equals ``states``."""
    if not out.is_file():
        msg = f"not frozen yet: {out}"
        raise SystemExit(msg)
    frozen = json.loads(out.read_text(encoding="utf-8"))
    if frozen["path"] != FAST_PATH:
        msg = f"the frozen path is not the fast path: {frozen['path']}"
        raise SystemExit(msg)
    if frozen["states"] != states:
        msg = "the star-sector states differ from the frozen list"
        raise SystemExit(msg)
    print(f"matches the frozen list (sha256 {frozen['sha256']})")


def main() -> None:
    """Count fold 1's QLP star-sectors by state; print the fraction and the path."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    gate = campaign_dir("gate")
    out = gate / "stages" / "fold1_bases.json"
    states = star_sector_states(gate)
    if args.check:
        check(out, states)
        return
    body = measure(states)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    print(json.dumps({k: v for k, v in body.items() if k != "states"}, indent=2))
    print(f"sha256 {digest}")
    if not args.freeze:
        return
    if out.is_file():
        print(f"already frozen: {out}")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    frozen = {
        **body,
        "sha256": digest,
        "frozen_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    out.write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    print(f"frozen: {out}")


if __name__ == "__main__":
    main()
