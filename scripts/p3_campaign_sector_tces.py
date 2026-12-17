"""Count a campaign's promoted TCEs that name a given sector (reads the triage table only).

Usage: python scripts/p3_campaign_sector_tces.py <campaign> <sector>

For the novelty of a campaign whose edge ring holds a sector that Hawthorn
et al. (2024) used (campaign 6, Sector 42;
docs/reports/p3-campaign-queue-fields.md): how many promoted TCEs have that
sector among their sectors (the ``sectors`` column of the search's TCE
table), by kind, and how many of them are left for review, survive the
triage or stand on stars with a TESS-SPOC light curve. Reads the campaign's
newest triage table; writes nothing.
"""

import re
import sys
from pathlib import Path

import pandas as pd

from golge.paths import data_dir


def named(cell: object, sector: int) -> bool:
    """Return whether a ``sectors`` cell ("[42 43]") names the sector."""
    return sector in {int(s) for s in re.findall(r"\d+", str(cell))}


def newest_table(name: str) -> Path:
    """Return the campaign's newest triage table (a re-triage before the first report)."""
    previews = data_dir() / "previews"
    tagged = sorted(
        previews.glob(f"{name}@*/triage/triage_tces.csv"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in (*tagged, previews / name / "triage" / "triage_tces.csv"):
        if path.is_file():
            return path
    msg = f"{name}: no triage table under {previews}"
    raise SystemExit(msg)


def main() -> None:
    """Print the counts."""
    name, sector = sys.argv[1], int(sys.argv[2])
    path = newest_table(name)
    table = pd.read_csv(path)
    hit = table[[named(cell, sector) for cell in table["sectors"]]]
    review = hit[~hit["known_object"].astype(bool) & ~hit["set_aside"].astype(bool)]
    spoc = int(hit["star_has_tess_spoc"].astype(bool).sum())
    sample = int(hit["star_in_hawthorn_sample"].astype(bool).sum())
    kinds = hit["kind"].value_counts().to_dict()
    aside = int(hit["set_aside"].astype(bool).sum())
    alive = int(hit["survives"].astype(bool).sum())
    counted = (
        f"promoted TCEs: {len(table)}; naming Sector {sector}: {len(hit)} "
        f"on {hit['tic_id'].nunique()} stars, by kind {kinds}"
    )
    judged = (
        f"of those: on set-aside stars {aside}; left for review {len(review)} "
        f"on {review['tic_id'].nunique()} stars; survive the triage {alive}"
    )
    stars = (
        f"of those: on stars with a TESS-SPOC light curve {spoc}; "
        f"on stars of the Hawthorn sample {sample}"
    )
    lines = [f"{name}, Sector {sector} (table: {path})", counted, judged, stars]
    sys.stdout.write(chr(10).join(lines) + chr(10))


if __name__ == "__main__":
    if len(sys.argv) != 3:  # noqa: PLR2004 - the campaign and the sector
        raise SystemExit(__doc__)
    main()
