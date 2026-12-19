"""List the files of the data directory that the survey paper needs (paper/TIKE-FILES.md).

Prints one path per line, relative to the data directory, sorted and unique.
Reads only. Run by scripts/tike_pack_paper.sh.

usage: python scripts/paper_tike_files.py <data directory>
"""

import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

CAMPAIGN_FILES = (
    "selection.parquet",
    "tic_params.parquet",
    "field_sectors.json",
    "search_status.parquet",
    "files.parquet",
    "veto_intervals.parquet",
    "fetch_log.parquet",
    "fetch_failed.parquet",
    "runs.jsonl",
    "LABEL.txt",
)
PREVIEW_FILES = ("promoted_tces.csv", "first_look.json", "novelty.csv")
TABLE_SUFFIXES = {".csv", ".json", ".md", ".tsv", ".txt", ".parquet", ".fits"}
CAMPAIGN = re.compile(r"campaign-(\d+)")
TIC = re.compile(r"\d+")


def tables(root: Path, pattern: str) -> Iterator[Path]:
    """Yield the files under the folders matching ``pattern`` whose suffix is a table's."""
    for folder in sorted(root.glob(pattern)):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix in TABLE_SUFFIXES:
                yield path


def stars(root: Path) -> set[tuple[int, int]]:
    """Return (campaign, TIC) of every triage survivor, second-look event and binary candidate."""
    found: set[tuple[int, int]] = set()
    sources = [
        *root.glob("previews/campaign-*/triage/triage_tces.csv"),
        *root.glob("previews/campaign-*@*/triage/triage_tces.csv"),
        *root.glob("previews/campaign-*@*/second_look/second_look.csv"),
        *root.glob("previews/campaign-*@*/eb_candidates/eb_candidates.csv"),
    ]
    for path in sources:
        campaign = CAMPAIGN.search(str(path.relative_to(root)))
        if campaign is None:
            continue
        table = pd.read_csv(path)
        if "survives" in table and path.name == "triage_tces.csv":
            table = table[table["survives"].astype(str).str.lower() == "true"]
        tics = [int(t) for t in table.get("tic_id", [])]
        for cell in table.get("second_look_neighbour_tics", pd.Series(dtype=str)).dropna():
            tics += [int(t) for t in TIC.findall(str(cell))]
        found |= {(int(campaign.group(1)), t) for t in tics}
    return found


def listing(root: Path) -> list[str]:
    """Return every path the paper needs, relative to the data directory."""
    paths: list[Path] = []
    for campaign in sorted(root.glob("campaigns/campaign-*")):
        paths += [campaign / name for name in CAMPAIGN_FILES]
    for preview in sorted(root.glob("previews/campaign-*")):
        paths += [preview / name for name in PREVIEW_FILES]
    for pattern in (
        "previews/campaign-*/triage",
        "previews/campaign-*@*/triage",
        "previews/campaign-*@*/second_look",
        "previews/campaign-*@*/eb_candidates",
        "previews/vetting@*",
        "previews/followup@*",
    ):
        paths += tables(root, pattern)
    vetted = {
        p.name for p in [*root.glob("previews/vetting@*/*"), *root.glob("previews/followup@*/*")]
    }
    for name in sorted(vetted):
        paths += sorted(root.glob(f"cache/tesscut/tic{name}_s*.fits"))
    for number, tic in sorted(stars(root)):
        base = root / "campaigns" / f"campaign-{number}"
        paths += [
            base / "lightcurves" / f"tic{tic}_{kind}.parquet" for kind in ("points", "segments")
        ]
        paths += sorted((base / "search" / "observed").glob(f"tic{tic}_*"))
    paths += sorted(root.glob("campaigns/cotrend/retention/*_summary.json"))
    paths += sorted(root.glob("runs/p3_*.log"))
    paths += sorted(root.glob("runs/p3_campaign_series.*"))
    return sorted({str(p.relative_to(root)).replace("\\", "/") for p in paths if p.is_file()})


def main() -> None:
    """Print the list."""
    if len(sys.argv) != 2:  # noqa: PLR2004 - one argument
        msg = "usage: python scripts/paper_tike_files.py <data directory>"
        raise SystemExit(msg)
    sys.stdout.write("".join(f"{line}\n" for line in listing(Path(sys.argv[1]))))


if __name__ == "__main__":
    main()
