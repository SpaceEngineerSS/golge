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

Usage: python scripts/p3_campaign_requeue.py <fields.json> <out.json>
"""

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import astropy.units as u
from astropy.coordinates import SkyCoord

from golge.config import load_config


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


def _apart(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    first = SkyCoord(float(a["ra"]) * u.deg, float(a["dec"]) * u.deg)
    second = SkyCoord(float(b["ra"]) * u.deg, float(b["dec"]) * u.deg)
    return bool(first.separation(second).deg >= float(a["radius_deg"]) + float(b["radius_deg"]))


def requeue(
    rows: Sequence[Mapping[str, Any]], rule: Mapping[str, Any], taken: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Return the new queue: the qualifying fields that pass the cost terms, in rank order.

    ``rows``: the candidate table (a row with a ``reason`` did not qualify);
    ``taken``: the fields of the campaigns already drawn (ra, dec, radius_deg).
    """
    kept = [dict(r) for r in rows if not r.get("reason") and passes(r, rule)]
    kept.sort(
        key=lambda r: (
            r["no_basis_decisions"],
            -len(r["sectors"]),
            -r["tic_stars_in_radius"],
            r["ra"],
            r["dec"],
        )
    )
    queue: list[dict[str, Any]] = []
    for row in kept:
        if all(_apart(row, other) for other in [*taken, *queue]):
            sectors, keys, slow = cost(row, rule)
            queue.append(
                {**row, "cost": {"sectors": sectors, "ccd_sectors": keys, "at_30min": slow}}
            )
    return queue


def main() -> None:
    """Write the new queue and print it."""
    cfg = load_config("exploratory")
    rule = cfg["field_rule"]
    table = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    taken = [cfg["fields"][name] for name in rule["earlier_campaigns"]]
    queue = requeue(table["fields"], rule, taken)
    out: dict[str, Any] = {
        "rule": dict(rule),
        "source": str(sys.argv[1]),
        "qualified_before_the_cost_terms": sum(1 for r in table["fields"] if not r.get("reason")),
        "queue": [
            {
                "queue": place,
                **{k: q[k] for k in ("ra", "dec", "radius_deg", "sectors", "seasons", "cost")},
                "no_basis_decisions": q["no_basis_decisions"],
                "tic_stars_in_radius": q["tic_stars_in_radius"],
                "rank_2026_12_06": q["rank"],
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
            f"{row['tic_stars_in_radius']} stars, sectors {row['sectors']}"
        )


if __name__ == "__main__":
    main()
