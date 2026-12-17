"""The sectors of fields at their centre and on their edge ring (TESScut; network).

Usage: python scripts/p3_campaign_ring_sectors.py <queue.json> <out.json> [<campaign>...]

For every field of a ranking written by scripts/p3_campaign_requeue.py and
for every campaign named (its ``[fields.<campaign>]`` table), the sectors
observed at the centre and at the points of the edge ring, as
``explore-select`` indexes them (``golge.campaign.explore.ring_points``;
the ring of the field's table, else ``[field_rule] novelty_ring``): which of
them are regular sectors with a light-curve script per product, and which
are among the sectors Hawthorn et al. (2024) used
(configs/selection.toml [novelty]). The table is what the novelty test of
the field rule reads for the ring. Fields already in ``<out.json>`` are
kept and not queried again.
"""

import json
import sys
import time
from pathlib import Path
from typing import Any

from golge.campaign.explore import regular_sectors, ring_points
from golge.config import load_config
from golge.data import bulk_index, mast

PAUSE_S = 1.0  # between two TESScut queries: a courtesy, not a limit of the service


def ring_row(ra: float, dec: float, radius: float, ring: int) -> dict[str, Any]:
    """Return the sectors of one field at its centre and on its ring."""
    selection = load_config("selection")
    used = {int(s) for s in selection["novelty"]["hawthorn_sectors"]}
    placed = []
    for a, d in ring_points(ra, dec, radius, ring):
        placed.append([[int(v) for v in c] for c in mast.observed_ccds(a, d)])
        time.sleep(PAUSE_S)
    every = sorted({c[0] for ccds in placed for c in ccds})
    regular = regular_sectors(every, selection["baseline"]["non_regular_sectors"])
    links = {p: bulk_index.page_links(p) for p in bulk_index.TABLES}
    return {
        "field": [ra, dec, radius],
        "ring": ring,
        "centre_sectors": sorted({c[0] for c in placed[0]}),
        "all_sectors": every,
        "regular_sectors": regular,
        "indexed": {p: [s for s in regular if s in links[p]] for p in links},
        "hawthorn_used": sorted(set(regular) & used),
        "ccd_sectors_all": sorted({tuple(c) for ccds in placed for c in ccds}),
    }


def main() -> None:
    """Query the fields of the ranking and of the campaigns named; write the ring table."""
    cfg = load_config("exploratory")
    default_ring = int(cfg["field_rule"]["novelty_ring"])
    out_path = Path(sys.argv[2])
    out = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    fields: dict[str, tuple[float, float, float, int]] = {}
    for name in sys.argv[3:]:
        field = cfg["fields"][name]
        fields[name] = (
            float(field["ra"]),
            float(field["dec"]),
            float(field["radius_deg"]),
            int(field.get("ring", default_ring)),
        )
    for row in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["queue"]:
        name = f"queue ({row['ra']:.0f},{row['dec']:+.0f})"
        fields[name] = (float(row["ra"]), float(row["dec"]), float(row["radius_deg"]), default_ring)
    for name, (ra, dec, radius, ring) in fields.items():
        if any(tuple(e["field"]) == (ra, dec, radius) for e in out.values()):
            continue
        out[name] = ring_row(ra, dec, radius, ring)
        out_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
        print(
            name,
            out[name]["regular_sectors"],
            "Hawthorn-used:",
            out[name]["hawthorn_used"],
            flush=True,
        )


if __name__ == "__main__":
    main()
