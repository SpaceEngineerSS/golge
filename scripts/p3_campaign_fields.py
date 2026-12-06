"""Rank candidate fields for the exploratory campaigns after campaign 2.

Usage: python scripts/p3_campaign_fields.py <out.json>

The operator's field rule of 2026-12-06 (configs/exploratory.toml
[field_rule]; docs/reports/p3-campaign1-field.md):

1. at least two seasons of QLP sectors, all outside the sectors Hawthorn et
   al. (2024) used (configs/selection.toml [novelty] hawthorn_sectors);
2. |galactic latitude| of at least min_abs_gal_lat_deg; not in a continuous
   viewing zone; no overlap with an earlier campaign;
3. at least min_qlp_stars QLP targets per CCD-sector where possible;
4. among the qualifying fields, the fewest CCD-sectors with a recorded "no
   basis" decision first, then the most sectors.

How the candidate list is built (deterministic; no light curve is read):

- the grid of field centres of [field_rule] (RA and Dec steps), computed
  here;
- cuts computed here, without any service: galactic latitude, ecliptic
  latitude (the continuous viewing zones lie within cvz_radius_deg of the
  ecliptic poles; a field below min_ecliptic_lat_deg lies in the southern
  survey of Sectors 1-13 and 27-39, which Hawthorn et al. used, so it cannot
  pass rule 1 and is not queried), and the distance to the earlier fields;
- for each remaining centre, the (sector, camera, CCD) placements of the
  centre from one TESScut sector query (the same query the campaign itself
  uses), the QLP bulk-script page for which sectors have QLP light curves,
  the sector table for the seasons, and the bases directory for recorded
  decisions;
- for each field that passes rules 1 and 2, the number of TIC stars in the
  target magnitude range within count_radius_deg (one filtered TIC query).
  QLP extracts every such star on silicon, so this stands for the QLP
  targets of rule 3; the exact number is known only from a sector's QLP
  index, which is built when the campaign draws its targets.

Ties in rule 4 are broken by the larger star count, then RA, then Dec. The
queue is the ranked list without fields that overlap a field ranked above
them. The radius of each field is the smallest multiple of 0.5 deg expected
to hold the target number of eligible stars (eligible_fraction of the TIC
stars, as measured in campaign 2), at most max_radius_deg.
"""

import itertools
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from astropy import units as u
from astropy.coordinates import SkyCoord

from golge.campaign.select import SectorDates
from golge.catalog.tic import tic_from_config
from golge.cli import _adopt_root, _gate_bases_root
from golge.config import load_config
from golge.cotrend.stream_bases import status
from golge.data import bulk_index, mast

POLE_DEG = 90.0


def seasons(sectors: list[int], dates: SectorDates, gap_days: float) -> int:
    """Return the number of runs of sectors separated by more than ``gap_days``."""
    mids = sorted(dates.midpoint_days(s) for s in sectors if s in dates.start)
    return (
        0
        if not mids
        else 1 + int(sum(b - a > gap_days + 27.0 for a, b in itertools.pairwise(mids)))
    )


def main() -> None:  # noqa: C901, PLR0912, PLR0915 - one linear ranking
    """Build the candidate list, rank it, write the table and print the queue."""
    cfg = load_config("exploratory")
    rule, targets = cfg["field_rule"], cfg["targets"]
    selection = load_config("selection")
    used = {int(s) for s in selection["novelty"]["hawthorn_sectors"]}
    non_regular = {int(s) for s in selection["baseline"]["non_regular_sectors"]}
    dates = SectorDates.from_config(load_config("tess_sectors"), non_regular)
    gap = float(load_config("search")["stitch"]["season_gap_days"])
    earlier = [
        (float(f["ra"]), float(f["dec"]), float(f["radius_deg"]))
        for name, f in cfg["fields"].items()
        if name in rule["earlier_campaigns"]
    ]
    scripts = bulk_index.page_links("QLP")
    apply_cfg = load_config("cotrend")["apply"]
    from golge.campaign.store import campaign_dir  # noqa: PLC0415

    bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    decided = [_gate_bases_root(), _adopt_root()]
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    rows: list[dict[str, Any]] = []
    grid = [
        (float(ra), float(dec))
        for dec in np.arange(rule["dec_min"], rule["dec_max"] + 0.1, rule["dec_step"])
        for ra in np.arange(0.0, 360.0, rule["ra_step"])
    ]
    for ra, dec in grid:
        coord = SkyCoord(ra * u.deg, dec * u.deg)
        row: dict[str, Any] = {
            "ra": ra,
            "dec": dec,
            "gal_lat_deg": round(float(coord.galactic.b.deg), 1),
            "ecl_lat_deg": round(float(coord.barycentrictrueecliptic.lat.deg), 1),
            "reason": "",
        }
        near = [
            (r, d)
            for r, d, radius in earlier
            if coord.separation(SkyCoord(r * u.deg, d * u.deg)).deg
            < radius + float(rule["max_radius_deg"])
        ]
        if abs(row["gal_lat_deg"]) < float(rule["min_abs_gal_lat_deg"]):
            row["reason"] = "galactic latitude"
        elif abs(row["ecl_lat_deg"]) > 90.0 - float(rule["cvz_radius_deg"]) - float(
            rule["max_radius_deg"]
        ):
            row["reason"] = "continuous viewing zone"
        elif row["ecl_lat_deg"] < float(rule["min_ecliptic_lat_deg"]):
            row["reason"] = "southern survey (Hawthorn-used sectors); not queried"
        elif near:
            row["reason"] = f"overlaps an earlier campaign at {near[0]}"
        elif abs(dec) + float(rule["max_radius_deg"]) >= POLE_DEG or not (
            float(rule["max_radius_deg"]) / np.cos(np.radians(dec))
            < ra
            < 360.0 - float(rule["max_radius_deg"]) / np.cos(np.radians(dec))
        ):
            row["reason"] = "on the RA 0/360 boundary or at a pole (the TIC box query)"
        rows.append(row)
        if row["reason"]:
            continue
        placed = [k for k in mast.observed_ccds(ra, dec) if k[0] not in non_regular]
        time.sleep(pause)
        qlp = sorted(k for k in placed if k[0] in scripts)
        sectors = sorted({k[0] for k in qlp})
        states = {f"s{k[0]:04d}_c{k[1]}_{k[2]}": status(k, bases, decided) for k in qlp}
        row.update(
            sectors=sectors,
            sectors_without_qlp_script=sorted({k[0] for k in placed} - set(sectors)),
            qlp_ccd_sectors=[list(k) for k in qlp],
            hawthorn_sectors=sorted(set(sectors) & used),
            seasons=seasons(sectors, dates, gap),
            basis_states=states,
            no_basis_decisions=sum(1 for s in states.values() if s == "none"),
        )
        if row["hawthorn_sectors"]:
            row["reason"] = "a QLP sector among the Hawthorn-used sectors"
        elif row["seasons"] < int(rule["min_seasons"]):
            row["reason"] = "fewer than two seasons of QLP sectors"
    tic = tic_from_config()
    for row in rows:
        if row["reason"]:
            continue
        stars = tic.bright_cone(
            row["ra"],
            row["dec"],
            float(rule["count_radius_deg"]),
            (targets["tmag_min"], targets["tmag_max"]),
        )
        row["tic_stars_in_radius"] = len(stars)
        density = len(stars) / (np.pi * float(rule["count_radius_deg"]) ** 2)
        need = float(targets["stars"]) / float(rule["eligible_fraction"])
        radius = np.ceil(2.0 * np.sqrt(need / (np.pi * density))) / 2.0 if density > 0 else 99.0
        row["radius_deg"] = float(min(radius, float(rule["max_radius_deg"])))
        row["expected_eligible"] = round(
            float(rule["eligible_fraction"]) * density * np.pi * row["radius_deg"] ** 2
        )
        if len(stars) < int(rule["min_qlp_stars"]):
            row["reason"] = "fewer TIC stars in the count radius than the QLP target minimum"
    qualified = [r for r in rows if not r["reason"]]
    qualified.sort(
        key=lambda r: (
            r["no_basis_decisions"],
            -len(r["sectors"]),
            -r["tic_stars_in_radius"],
            r["ra"],
            r["dec"],
        )
    )
    queue: list[dict[str, Any]] = []
    for rank, row in enumerate(qualified, start=1):
        row["rank"] = rank
        here = SkyCoord(row["ra"] * u.deg, row["dec"] * u.deg)
        clash = [
            q
            for q in queue
            if here.separation(SkyCoord(q["ra"] * u.deg, q["dec"] * u.deg)).deg
            < q["radius_deg"] + row["radius_deg"]
        ]
        if clash:
            row["queue"] = f"skipped: overlaps the field ranked {clash[0]['rank']}"
        else:
            row["queue"] = f"queued {len(queue) + 1}"
            queue.append(row)
    out = {
        "rule": dict(rule),
        "candidates": len(rows),
        "reasons": {
            reason: sum(1 for r in rows if r["reason"] == reason)
            for reason in sorted({r["reason"].split(" at (")[0] for r in rows})
        },
        "fields": rows,
        "queue": [
            {k: q[k] for k in ("rank", "ra", "dec", "radius_deg", "sectors", "seasons")}
            for q in queue
        ],
    }
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1), encoding="utf-8")
    for row in qualified:
        print(
            json.dumps(
                {
                    k: row[k]
                    for k in (
                        "rank",
                        "queue",
                        "ra",
                        "dec",
                        "gal_lat_deg",
                        "ecl_lat_deg",
                        "sectors",
                        "seasons",
                        "no_basis_decisions",
                        "tic_stars_in_radius",
                        "radius_deg",
                        "expected_eligible",
                    )
                }
            )
        )
    print("reasons:", out["reasons"])


if __name__ == "__main__":
    main()
