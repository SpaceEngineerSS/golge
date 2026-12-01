"""Measure and freeze the cotrending state of fold 1's QLP star-sectors (operator rule, 2026-12-01).

Usage: python scripts/p3_gate_fold1_bases.py [--freeze]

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
before every fold 1 star is fetched. Nothing is searched.
"""

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime

import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.stream_bases import key_name, policy_status
from golge.validation.run import star_keys

# The operator's threshold between the fast path and new bases (a decision
# rule of 2026-12-01 for this one fold, not a pipeline tunable).
FAST_PATH_MIN_FRACTION = 0.5


def main() -> None:
    """Count fold 1's QLP star-sectors by state; print the fraction and the path."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    gate = campaign_dir("gate")
    apply_cfg = load_config("cotrend")["apply"]
    priority = list(load_config("search")["stitch"]["priority"])
    min_stars = int(load_config("validation")["bases"]["min_stars"])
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
    missing = []
    for tic in (int(t) for t in selection["tic_id"]):
        path = gate / "lightcurves" / f"tic{tic}_segments.parquet"
        if not path.is_file():
            missing.append(tic)
            continue
        keys = star_keys(pd.read_parquet(path), priority)
        states[str(tic)] = {key_name(k): policy_status(k, source, decided, policy) for k in keys}
    if missing:
        msg = f"{len(missing)} of {len(selection)} fold 1 stars are not fetched yet"
        raise SystemExit(msg)
    counts = Counter(s for per_star in states.values() for s in per_star.values())
    total = sum(counts.values())
    fraction = counts["basis"] / total if total else float("nan")
    stars_on = Counter(
        k for per_star in states.values() for k, s in per_star.items() if s != "basis"
    )
    would_build = sorted(k for k, n in stars_on.items() if n >= min_stars)
    body = {
        "fold": 1,
        "stars": len(states),
        "stars_with_qlp": sum(bool(v) for v in states.values()),
        "qlp_star_sectors": total,
        "by_state": dict(sorted(counts.items())),
        "cotrended_fraction": fraction,
        "fast_path_min_fraction": FAST_PATH_MIN_FRACTION,
        "path": "fast path: existing bases only"
        if fraction >= FAST_PATH_MIN_FRACTION
        else "build bases for CCD-sectors with at least min_stars fold 1 stars",
        "ccd_sectors_without_basis": len(stars_on),
        "ccd_sectors_min_stars_would_build": len(would_build),
        "states": states,
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    print(json.dumps({k: v for k, v in body.items() if k != "states"}, indent=2))
    print(f"sha256 {digest}")
    if args.freeze:
        out = gate / "stages" / "fold1_bases.json"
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
