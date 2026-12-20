"""Run the vetting's T6 again on stars already vetted, and the verdict with it.

The vetting of the survivor stars after the review of 2026-12-19 read a data
copy that held no known-object tables (``<data>/known``), which
``p3_eb_candidates.known_matches`` skips without counting them as not
reached; SIMBAD also timed out for most stars. This script runs T6 again
with the tables in place, through ``p3_vetting``'s own ``catalogue_entries``,
``catalogues.verdict`` and ``catalogues.overall``, and keeps T1 to T5 as
``vetting.json`` has them. It writes ``t6_rerun.json`` beside ``vetting.json``
with the old and new T6 and verdict; ``vetting.json`` is not changed.
No rule or threshold changes: the configuration is ``p3_vetting.cfg_vetting()``.

Usage: ``python scripts/p3_vetting_t6.py <TIC> [<TIC>...]`` with the same
``GOLGE_DATA_DIR`` and ``GOLGE_PREVIEW_TAG`` as the vetting run.
"""

import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import p3_vetting as pv
from golge.campaign.explore import preview_dir
from golge.catalog.tic import tic_from_config
from golge.vetting import catalogues

WHY = (
    "T6 run again: the vetting's data copy held no known-object tables"
    " and SIMBAD timed out for most stars"
)


def keep_stored_simbad(
    stored: dict[str, Any],
    entries: list[catalogues.Entry],
    unreached: list[str],
    provenance: dict[str, Any],
) -> tuple[list[catalogues.Entry], list[str]]:
    """Return the entries and services not reached, with the vetting's SIMBAD answer kept.

    When SIMBAD does not answer now but answered during the vetting, the
    vetting's SIMBAD entries stand in for it; the provenance says so.
    """
    old = stored["catalogues"]
    if "SIMBAD" not in unreached or "SIMBAD" in (old.get("not_reached") or []):
        return entries, unreached
    kept = [
        catalogues.Entry(
            str(e["catalogue"]),
            str(e["name"]),
            str(e["kind"]),
            bool(e["on_target"]),
            float(e["separation_arcsec"]),
            str(e.get("detail", "")),
        )
        for e in old["entries"]
        if str(e["catalogue"]) == "SIMBAD"
    ]
    provenance["simbad"] = {
        **old["provenance"]["simbad"],
        "kept_from": "vetting.json (SIMBAD did not answer the re-run)",
        "rerun_error": provenance.get("simbad", {}).get("error"),
    }
    return entries + kept, [s for s in unreached if s != "SIMBAD"]


def rerun(tic: int) -> dict[str, Any]:
    """Run T6 again on one vetted star, write t6_rerun.json and return it."""
    out = preview_dir("vetting") / str(tic)
    stored: dict[str, Any] = json.loads((out / "vetting.json").read_text(encoding="utf-8"))
    cfg = pv.cfg_vetting()
    row = pv.tic_row(tic)
    ra, dec = float(row["ra"]), float(row["dec"])
    gaia = pv.gaia_cone(ra, dec, float(cfg["neighbour_arcsec"]))
    target_source, _ = pv.dr3_source(row, gaia)
    cone = tic_from_config().region(ra, dec, float(cfg["neighbour_arcsec"]) / 3600.0)
    tic_stars = [
        (int(i), float(a), float(d))
        for i, a, d in zip(cone["ID"], cone["ra"], cone["dec"], strict=True)
    ]
    # catalogue_entries reads only the star's TIC number and its TIC row.
    star = cast("pv.Star", SimpleNamespace(tic=tic, row=row))
    entries, unreached, provenance = pv.catalogue_entries(star, gaia, target_source, tic_stars, cfg)
    entries, unreached = keep_stored_simbad(stored, entries, unreached, provenance)
    t6, reason = catalogues.verdict(entries, unreached)
    results = {**stored["results"], "T6": t6}
    verdict, deciding = catalogues.overall({k: results[k] for k in sorted(results)})
    record: dict[str, Any] = {
        "tic_id": tic,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "why": WHY,
        "old": {
            "T6": stored["results"].get("T6"),
            "verdict": stored["verdict"],
            "not_reached": stored["catalogues"].get("not_reached"),
            "known_tables": stored["catalogues"]["provenance"].get("known_tables"),
        },
        "new": {
            "T6": t6,
            "T6_reason": reason,
            "verdict": verdict,
            "deciding": deciding,
            "not_reached": unreached,
            "entries": [asdict(e) for e in entries],
            "provenance": provenance,
        },
    }
    (out / "t6_rerun.json").write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
    return record


def main() -> None:
    """Run T6 again on each star given and print the old and new results."""
    tics = [int(a) for a in sys.argv[1:]]
    if not tics:
        msg = "usage: python scripts/p3_vetting_t6.py <TIC> [<TIC>...]"
        raise SystemExit(msg)
    for tic in tics:
        r = rerun(tic)
        found = [
            (e["catalogue"], e["name"], e["kind"], e["on_target"]) for e in r["new"]["entries"]
        ]
        print(
            f"TIC {tic}: T6 {r['old']['T6']} -> {r['new']['T6']}; "
            f"verdict {r['old']['verdict']} -> {r['new']['verdict']}; "
            f"not reached {r['new']['not_reached']}; "
            f"entries {found}"
        )


if __name__ == "__main__":
    main()
