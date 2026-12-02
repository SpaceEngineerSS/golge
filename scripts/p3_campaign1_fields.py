"""Rank the candidate fields of the exploratory campaign (configs/exploratory.toml).

Usage: python scripts/p3_campaign1_fields.py <out.json>

Per field:
- the (sector, camera, CCD) placements of the field centre, from the pilot
  selection's TESScut record (offline);
- which of those sectors have a QLP bulk script, a basis on disk, and which
  QLP CCD-sectors have none ("missing");
- the seasons of its QLP sectors ([stitch] season_gap_days);
- the galactic latitude of the centre;
- the QLP stars within count_radius_deg in one sector: the TIC stars of the
  target magnitude range there (one filtered TIC query) that the sector's QLP
  index names. The sector is the field's first with a basis, or its first
  QLP sector; its index must exist (golge bulk-index).

Then the operator's rule ([field_choice]) is applied and the choice printed.
The table is written to <out.json>.
"""

import itertools
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord

from golge.campaign.select import SectorDates
from golge.campaign.store import campaign_dir
from golge.catalog.tic import tic_from_config
from golge.config import load_config
from golge.cotrend.apply import basis_file
from golge.data import bulk_index


def seasons(sectors: list[int], dates: SectorDates, gap_days: float) -> int:
    """Return the number of runs of sectors separated by more than ``gap_days``."""
    mids = sorted(dates.midpoint_days(s) for s in sectors if s in dates.start)
    return (
        0
        if not mids
        else 1 + int(sum(b - a > gap_days + 27.0 for a, b in itertools.pairwise(mids)))
    )


def field_row(field: dict[str, float], cfg: dict[str, Any]) -> dict[str, Any]:
    """Return one field's row of the ranking table."""
    ra, dec = float(field["ra"]), float(field["dec"])
    pilot = pd.read_parquet(campaign_dir("pilot") / "selection.parquet")
    near = pilot[(np.abs(pilot["ra_deg"] - ra) < 1.0) & (np.abs(pilot["dec_deg"] - dec) < 1.0)]
    counts: dict[tuple[int, int, int], int] = {}
    for placements in near["observed_ccds"]:
        for entry in placements:
            key = (int(entry[0]), int(entry[1]), int(entry[2]))
            counts[key] = counts.get(key, 0) + 1
    # A sector whose pilot stars straddle two CCDs counts once, on the CCD of most stars.
    best: dict[int, tuple[int, int, int]] = {}
    for key in sorted(counts, key=lambda k: -counts[k]):
        best.setdefault(key[0], key)
    scripts = bulk_index.page_links("QLP")
    apply_cfg = load_config("cotrend")["apply"]
    bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    qlp = sorted(k for k in best.values() if k[0] in scripts)
    with_basis = [k for k in qlp if basis_file(bases, k).is_file()]
    missing = [k for k in qlp if k not in with_basis]
    selection = load_config("selection")
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    gap = float(load_config("search")["stitch"]["season_gap_days"])
    count_sector = (with_basis or qlp)[0][0]
    targets = load_config("exploratory")["targets"]
    stars = tic_from_config().bright_cone(
        ra, dec, float(cfg["count_radius_deg"]), (targets["tmag_min"], targets["tmag_max"])
    )
    found = bulk_index.lookup("QLP", [count_sector], [int(t) for t in stars["ID"]])
    return {
        "ra": ra,
        "dec": dec,
        "gal_lat_deg": round(float(SkyCoord(ra * u.deg, dec * u.deg).galactic.b.deg), 1),
        "pilot_stars": len(near),
        "sectors": sorted(best),
        "sectors_without_qlp_script": sorted(s for s in best if s not in scripts),
        "qlp_ccd_sectors": [list(k) for k in qlp],
        "existing_bases": [list(k) for k in with_basis],
        "missing_bases": [list(k) for k in missing],
        "seasons": seasons([k[0] for k in qlp], dates, gap),
        "tic_stars_in_radius": len(stars),
        "count_sector": count_sector,
        "qlp_stars_in_radius": int(found["tic_id"].nunique()),
    }


def main() -> None:
    """Print the table and the choice; write both to the output file."""
    cfg = load_config("exploratory")["field_choice"]
    rows = [field_row(dict(f), cfg) for f in cfg["candidates"]]
    for row in rows:
        row["qualifies"] = bool(
            abs(row["gal_lat_deg"]) >= float(cfg["min_abs_gal_lat_deg"])
            and row["seasons"] >= int(cfg["min_seasons"])
            and row["qlp_stars_in_radius"] >= int(cfg["min_qlp_stars"])
        )
    qualified = [r for r in rows if r["qualifies"]]
    if qualified:
        chosen = min(qualified, key=lambda r: (len(r["missing_bases"]), -len(r["existing_bases"])))
        flag = ""
    else:
        fallback = cfg["fallback"]
        chosen = next(r for r in rows if (r["ra"], r["dec"]) == (fallback["ra"], fallback["dec"]))
        flag = str(cfg["fallback_flag"])
    out = {"rule": {k: v for k, v in cfg.items() if k != "candidates"}, "fields": rows}
    out["chosen"] = {"ra": chosen["ra"], "dec": chosen["dec"], "flag": flag}
    Path(sys.argv[1]).write_text(json.dumps(out, indent=2), encoding="utf-8")
    for row in rows:
        print(json.dumps(row))
    print("chosen:", out["chosen"])


if __name__ == "__main__":
    main()
