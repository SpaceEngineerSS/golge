"""Rank the saved candidate fields again with the cost terms of the field rule (offline).

Operator rule of 2026-12-09, added to the rule of 2026-12-06
(``configs/exploratory.toml [field_rule]``): a field may have at most
``max_qlp_sectors`` QLP sectors and at most ``max_fraction_30min`` of its
QLP CCD-sectors at the 30-minute cadence (sectors up to
``last_30min_sector``). The first rule ranked by the most sectors, so every
campaign took about a day and its bases dominated.

No network: the candidates, their sectors, CCD-sectors, basis decisions and
star counts are read from the table ``scripts/p3_campaign_fields.py`` wrote
(for the list of 2026-12-06: ``<data>/runs/p3_campaign_fields_20261206.json``).
What that table holds is the placement of each field's centre; the ring of
a field can add sectors, as it did for campaign 3 (16 at the centre, 18
with the ring), and the cost terms are applied to the centre's count.

The order among the fields that pass is the rule's own: the fewest
CCD-sectors with a recorded "no basis" decision, then the most sectors, then
the most TIC stars in the count radius. A field that overlaps a campaign
already drawn, or a field queued above it, is skipped.

Two terms of 2026-12-12 (after campaigns 4 to 6; ``[field_rule]``
``min_abs_ecl_lat_deg``, ``no_basis_share_30min``, ``no_basis_share_fast``),
applied when the rule holds them:

- a field nearer the ecliptic than ``min_abs_ecl_lat_deg`` is ranked after
  every other field;
- "the most sectors" becomes "the most sectors expected to have a basis":
  the field's QLP CCD-sectors times one minus the share expected to have no
  basis. A CCD-sector with a basis counts 0 towards that share, one with a
  recorded "no basis" decision 1, an undecided one the share measured for its
  cadence. The states are read from the bases directory at the time of the
  ranking, not from the candidate table.

The novelty test and the ring (2026-12-17, ``[field_rule] novelty_ring``):
the candidate table tests the sectors of a field's centre, but
``explore-select`` indexes every sector observed at the centre or at the
points of the field's edge ring, and campaign 6 got Sector 42, which
Hawthorn et al. (2024) used, from its ring. With a ring table (the sectors
at the centre and on the ring, ``scripts/p3_campaign_ring_sectors.py``) a
field whose ring holds a Hawthorn-used sector does not pass, and a field
that is not in the ring table is not queued at all: it is listed as "ring
not queried". The cost terms stay on the centre's count; the ring's real
sector counts are reported beside them.

Usage: python scripts/p3_campaign_requeue.py <fields.json> <out.json> [<rings.json>]
"""

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import astropy.units as u
from astropy.coordinates import SkyCoord

from golge.campaign.store import campaign_dir
from golge.cli import _adopt_root, _gate_bases_root
from golge.config import load_config
from golge.cotrend.stream_bases import status


def cost(row: Mapping[str, Any], rule: Mapping[str, Any]) -> tuple[int, int, int]:
    """Return a field's QLP sectors, QLP CCD-sectors and those at the 30-minute cadence."""
    keys = [tuple(int(v) for v in key) for key in row["qlp_ccd_sectors"]]
    slow = sum(1 for key in keys if key[0] <= int(rule["last_30min_sector"]))
    return len(row["sectors"]), len(keys), slow


def passes(row: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Return whether a qualifying field also meets the two cost terms."""
    sectors, keys, slow = cost(row, rule)
    return sectors <= int(rule["max_qlp_sectors"]) and (
        keys > 0 and slow / keys <= float(rule["max_fraction_30min"]) + 1e-9
    )


def no_basis_share(
    row: Mapping[str, Any], rule: Mapping[str, Any], states: Mapping[str, str]
) -> float:
    """Return the share of a field's QLP CCD-sectors expected to have no cotrending basis.

    ``states``: "basis", "none" or "pending" by CCD-sector name
    (``s0026_c1_2``); a CCD-sector that is not in it is undecided.
    """
    keys = [tuple(int(v) for v in key) for key in row["qlp_ccd_sectors"]]
    if not keys:
        return 1.0
    total = 0.0
    for sector, camera, ccd in keys:
        state = states.get(f"s{sector:04d}_c{camera}_{ccd}", "pending")
        if state == "basis":
            continue
        if state == "none":
            total += 1.0
        elif sector <= int(rule["last_30min_sector"]):
            total += float(rule["no_basis_share_30min"])
        else:
            total += float(rule["no_basis_share_fast"])
    return total / len(keys)


def near_ecliptic(row: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    """Return whether the field's centre is nearer the ecliptic than the rule allows."""
    return abs(float(row["ecl_lat_deg"])) < float(rule["min_abs_ecl_lat_deg"])


def ring_of(row: Mapping[str, Any], rings: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the ring table's entry of a field (matched by its centre and radius), or None."""
    want = (float(row["ra"]), float(row["dec"]), float(row["radius_deg"]))
    for entry in rings.values():
        if tuple(float(v) for v in entry["field"]) == want:
            return dict(entry)
    return None


def ring_verdict(row: Mapping[str, Any], rings: Mapping[str, Any]) -> str:
    """Return why a field fails the novelty test on its ring ("" when it passes)."""
    entry = ring_of(row, rings)
    if entry is None:
        return "ring not queried"
    used = [int(s) for s in entry["hawthorn_used"]]
    return f"Hawthorn-used sectors on the ring: {used}" if used else ""


def ring_cost(entry: Mapping[str, Any], rule: Mapping[str, Any]) -> dict[str, Any]:
    """Return a field's real QLP sectors (centre and ring) and those at 30 min."""
    sectors = [int(s) for s in entry["indexed"]["QLP"]]
    slow = [s for s in sectors if s <= int(rule["last_30min_sector"])]
    return {
        "sectors": sectors,
        "n_sectors": len(sectors),
        "at_30min": len(slow),
        "share_30min": round(len(slow) / len(sectors), 3) if sectors else None,
        "tess_spoc_sectors": [int(s) for s in entry["indexed"].get("TESS-SPOC", [])],
    }


def _apart(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    first = SkyCoord(float(a["ra"]) * u.deg, float(a["dec"]) * u.deg)
    second = SkyCoord(float(b["ra"]) * u.deg, float(b["dec"]) * u.deg)
    return bool(first.separation(second).deg >= float(a["radius_deg"]) + float(b["radius_deg"]))


def requeue(
    rows: Sequence[Mapping[str, Any]],
    rule: Mapping[str, Any],
    taken: Sequence[Mapping[str, Any]],
    states: Mapping[str, str] | None = None,
    rings: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return the new queue: the qualifying fields that pass the cost terms, in rank order.

    ``rows``: the candidate table (a row with a ``reason`` did not qualify);
    ``taken``: the fields of the campaigns already drawn (ra, dec, radius_deg);
    ``states``: the basis state of CCD-sectors by name, for the terms of
    2026-12-12 (used when the rule holds them); ``rings``: the ring table,
    for the novelty test on the ring (when given, a field must pass it).
    """
    kept = [dict(r) for r in rows if not r.get("reason") and passes(r, rule)]
    terms = "no_basis_share_30min" in rule
    for row in kept:
        if terms:
            share = no_basis_share(row, rule, states or {})
            row["ecl_lat_below_minimum"] = near_ecliptic(row, rule)
            row["no_basis_share_expected"] = round(share, 3)
            row["no_basis_decisions"] = sum(
                1
                for s, cam, ccd in row["qlp_ccd_sectors"]
                if (states or {}).get(f"s{int(s):04d}_c{int(cam)}_{int(ccd)}") == "none"
            )
            row["sectors_with_basis_expected"] = round(
                len(row["qlp_ccd_sectors"]) * (1.0 - share), 2
            )
    kept.sort(
        key=lambda r: (
            bool(r.get("ecl_lat_below_minimum", False)),
            r["no_basis_decisions"],
            -float(r.get("sectors_with_basis_expected", len(r["sectors"]))),
            -r["tic_stars_in_radius"],
            r["ra"],
            r["dec"],
        )
    )
    queue: list[dict[str, Any]] = []
    for row in kept:
        if rings is not None and ring_verdict(row, rings):
            continue
        if all(_apart(row, other) for other in [*taken, *queue]):
            sectors, keys, slow = cost(row, rule)
            entry = ring_of(row, rings) if rings is not None else None
            queue.append(
                {
                    **row,
                    "cost": {"sectors": sectors, "ccd_sectors": keys, "at_30min": slow},
                    **({"ring": ring_cost(entry, rule)} if entry is not None else {}),
                }
            )
    return queue


def main() -> None:
    """Write the new queue and print it."""
    cfg = load_config("exploratory")
    rule = cfg["field_rule"]
    table = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    taken = [cfg["fields"][name] for name in rule["earlier_campaigns"]]
    apply_cfg = load_config("cotrend")["apply"]
    bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    decided = [_gate_bases_root(), _adopt_root()]
    states = {
        f"s{k[0]:04d}_c{k[1]}_{k[2]}": status(k, bases, decided)
        for k in {
            (int(a), int(b), int(c))
            for r in table["fields"]
            for a, b, c in r.get("qlp_ccd_sectors", [])
        }
    }
    rings = (
        json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
        if len(sys.argv) > 3  # noqa: PLR2004 - the optional ring table
        else None
    )
    queue = requeue(table["fields"], rule, taken, states, rings)
    without = requeue(table["fields"], rule, taken, states) if rings is not None else queue
    left_out = [
        {"ra": q["ra"], "dec": q["dec"], "radius_deg": q["radius_deg"], "why": why}
        for q in without
        if rings is not None and (why := ring_verdict(q, rings))
    ]
    out: dict[str, Any] = {
        "rule": dict(rule),
        "source": str(sys.argv[1]),
        "qualified_before_the_cost_terms": sum(1 for r in table["fields"] if not r.get("reason")),
        "ring_table": str(sys.argv[3]) if rings is not None else None,
        "left_out_by_the_ring_test": left_out,
        "queue": [
            {
                "queue": place,
                **{k: q[k] for k in ("ra", "dec", "radius_deg", "sectors", "seasons", "cost")},
                "no_basis_decisions": q["no_basis_decisions"],
                **{
                    k: q[k]
                    for k in (
                        "gal_lat_deg",
                        "ecl_lat_deg",
                        "ecl_lat_below_minimum",
                        "no_basis_share_expected",
                        "sectors_with_basis_expected",
                        "expected_eligible",
                    )
                    if k in q
                },
                "basis_states": {
                    f"s{int(a):04d}_c{int(b)}_{int(c)}": states.get(
                        f"s{int(a):04d}_c{int(b)}_{int(c)}", "pending"
                    )
                    for a, b, c in q["qlp_ccd_sectors"]
                },
                "tic_stars_in_radius": q["tic_stars_in_radius"],
                "rank_2026_12_06": q["rank"],
                **({"ring": q["ring"]} if "ring" in q else {}),
            }
            for place, q in enumerate(queue, start=1)
        ],
    }
    Path(sys.argv[2]).write_text(json.dumps(out, indent=1), encoding="utf-8")
    for row in out["queue"]:
        print(
            f"{row['queue']:2d}  ({row['ra']:.0f}, {row['dec']:+.0f})  r {row['radius_deg']}  "
            f"{row['cost']['sectors']} sectors, {row['cost']['at_30min']} of "
            f"{row['cost']['ccd_sectors']} CCD-sectors at 30 min, {row['seasons']} seasons, "
            f"{row['tic_stars_in_radius']} stars, sectors {row['sectors']}, "
            f"ecl. lat. {row.get('ecl_lat_deg')}, no-basis share expected "
            f"{row.get('no_basis_share_expected')}, with basis expected "
            f"{row.get('sectors_with_basis_expected')}"
            + (
                f"; with the ring {row['ring']['n_sectors']} sectors {row['ring']['sectors']}, "
                f"{row['ring']['at_30min']} at 30 min"
                if "ring" in row
                else ""
            )
        )
    for row in left_out:
        print(f"left out ({row['ra']:.0f}, {row['dec']:+.0f}): {row['why']}")


if __name__ == "__main__":
    main()
