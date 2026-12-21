"""Measure and freeze the cotrending state of fold 1's QLP star-sectors (operator rule, 2026-12-01).

Usage: python scripts/p3_gate_fold1_bases.py [--fold N] [--freeze | --check]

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

Below the threshold, ``--freeze`` also writes the build list once, as the
policy addendum ``<cotrend>/gate_bases/policy_fold1.json``
(``golge.cotrend.stream_bases.freeze_addendum``): the CCD-sectors with at
least ``min_stars`` fold 1 stars whose frozen state is "uncotrended", that
is, never drawn. A CCD-sector with a recorded decision ("none") is not drawn
again. ``golge gate-bases`` then builds them.

With ``--check`` (run by ``scripts/p3_gate_fold1_run.sh`` before every search
round) it exits 1 unless the frozen file exists, every CCD-sector of the
build list is decided (a basis, or "none"), and every other star-sector's
state equals the frozen one.

``--fold`` (default 1): gate fold 2 uses the same rule on its own stars, with
its own files, ``fold2_bases.json`` and ``policy_fold2.json``
(docs/reports/p4-gate-v2-proposal.md, section 9). A CCD-sector that an
earlier addendum put on the build list and that was never decided is
"pending": it is not cotrended, ``golge gate-bases`` decides it, and
``--check`` waits for it like the build list.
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
from golge.cotrend.stream_bases import freeze_addendum, key_name, load_policy, policy_status
from golge.validation.run import star_keys

# The operator's threshold between the fast path and new bases (a decision
# rule of 2026-12-01 for this one fold, not a pipeline tunable).
FAST_PATH_MIN_FRACTION = 0.5
FAST_PATH = "fast path: existing bases only"
BUILD_PATH = "build bases for CCD-sectors with at least min_stars stars of the fold"


def star_sector_states(gate: Path, fold: int) -> dict[str, dict[str, str]]:
    """Return each fetched star's QLP CCD-sectors with their states; refuse if incomplete."""
    apply_cfg = load_config("cotrend")["apply"]
    priority = list(load_config("search")["stitch"]["priority"])
    work = campaign_dir("cotrend") / "gate_bases"
    source = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    decided = [work, campaign_dir("cotrend") / "adopt"]
    policy = load_policy(work)
    selection = pd.read_parquet(gate / "selection.parquet")
    selection = selection[selection["selected"]]
    if set(selection["fold"]) != {fold}:
        msg = f"the gate's star list is not fold {fold} (run golge gate-prepare --fold {fold})"
        raise SystemExit(msg)
    states: dict[str, dict[str, str]] = {}
    for tic in (int(t) for t in selection["tic_id"]):
        path = gate / "lightcurves" / f"tic{tic}_segments.parquet"
        if not path.is_file():
            continue
        keys = star_keys(pd.read_parquet(path), priority)
        states[str(tic)] = {key_name(k): policy_status(k, source, decided, policy) for k in keys}
    if len(states) < len(selection):
        msg = f"{len(selection) - len(states)} of {len(selection)} stars are not fetched yet"
        raise SystemExit(msg)
    return states


def measure(states: dict[str, dict[str, str]], fold: int) -> dict[str, Any]:
    """Return the counts, the cotrended fraction and the path the rule gives."""
    min_stars = int(load_config("validation")["bases"]["min_stars"])
    counts = Counter(s for per_star in states.values() for s in per_star.values())
    total = sum(counts.values())
    fraction = counts["basis"] / total if total else float("nan")
    stars_on = Counter(
        k for per_star in states.values() for k, s in per_star.items() if s != "basis"
    )
    return {
        "fold": fold,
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


def build_list(frozen: dict[str, Any]) -> tuple[list[str], dict[str, int]]:
    """Return the CCD-sectors to build under the frozen list, and the stars per CCD-sector."""
    if frozen["path"] == FAST_PATH:
        return [], {}
    min_stars = int(load_config("validation")["bases"]["min_stars"])
    state_of = {k: s for per_star in frozen["states"].values() for k, s in per_star.items()}
    counts = Counter(k for per_star in frozen["states"].values() for k in per_star)
    build = sorted(k for k, n in counts.items() if n >= min_stars and state_of[k] == "uncotrended")
    return build, dict(counts)


def check(out: Path, states: dict[str, dict[str, str]]) -> None:
    """Exit 1 unless the frozen list exists, its build list is decided and the rest is unchanged."""
    if not out.is_file():
        msg = f"not frozen yet: {out}"
        raise SystemExit(msg)
    frozen = json.loads(out.read_text(encoding="utf-8"))
    build = set(build_list(frozen)[0])
    build |= {k for per in frozen["states"].values() for k, s in per.items() if s == "pending"}
    now = {k: s for per_star in states.values() for k, s in per_star.items()}
    pending = sorted(k for k in build if now.get(k) not in ("basis", "none"))
    if pending:
        msg = f"{len(pending)} of {len(build)} CCD-sectors of the build list are not decided yet"
        raise SystemExit(msg)
    kept = {t: {k: s for k, s in per.items() if k not in build} for t, per in states.items()}
    was = {
        t: {k: s for k, s in per.items() if k not in build} for t, per in frozen["states"].items()
    }
    if kept != was or set(states) != set(frozen["states"]):
        msg = "the star-sector states differ from the frozen list"
        raise SystemExit(msg)
    built = Counter(now[k] for k in build)
    print(f"matches the frozen list (sha256 {frozen['sha256']}); build list: {dict(built)}")


def freeze_build(out: Path, fold: int) -> None:
    """Write the policy addendum of the frozen list's build path once."""
    frozen = json.loads(out.read_text(encoding="utf-8"))
    build, counts = build_list(frozen)
    if not build:
        return
    min_stars = int(load_config("validation")["bases"]["min_stars"])
    work = campaign_dir("cotrend") / "gate_bases"
    addendum = freeze_addendum(work, f"fold{fold}", build, counts, min_stars)
    print(f"build list: {len(addendum['build'])} CCD-sectors, sha256 {addendum['sha256']}")


def main() -> None:
    """Count the fold's QLP star-sectors by state; print the fraction and the path."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--fold", type=int, default=1)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    gate = campaign_dir("gate")
    out = gate / "stages" / f"fold{args.fold}_bases.json"
    if args.freeze and out.is_file():
        print(f"already frozen: {out}")
        freeze_build(out, args.fold)
        return
    states = star_sector_states(gate, args.fold)
    if args.check:
        check(out, states)
        return
    body = measure(states, args.fold)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    print(json.dumps({k: v for k, v in body.items() if k != "states"}, indent=2))
    print(f"sha256 {digest}")
    if not args.freeze:
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    frozen = {
        **body,
        "sha256": digest,
        "frozen_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    out.write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    print(f"frozen: {out}")
    freeze_build(out, args.fold)


if __name__ == "__main__":
    main()
