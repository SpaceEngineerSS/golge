"""Record the TESS sector start and stop dates from the HEASARC sector table.

Usage: ``uv run python scripts/record_sector_table.py``. Needs network access.
Rewrites ``configs/tess_sectors.toml``. Only sectors whose stop date is before
the retrieval date are kept, because the HEASARC table also lists planned
sectors.
"""

import html
import re
from datetime import UTC, date, datetime
from pathlib import Path

from golge.endpoints import endpoint
from golge.net import get

OUTPUT = Path(__file__).resolve().parents[1] / "configs" / "tess_sectors.toml"
HTTP_TIMEOUT_S = 120

# Rows are split at each sector link: some rows in the page lack a <tr> tag.
_ROW_START = re.compile(r'<td><a href="sector\d+_summary\.html">', re.IGNORECASE)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.DOTALL | re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_SECTOR = re.compile(r"^s0*(\d+)$")
_DATE = re.compile(r"^\d{4} [A-Z][a-z]{2} \d{1,2}$")


def _text(cell: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", cell)).replace("\xa0", " ").split())


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y %b %d").replace(tzinfo=UTC).date()


def parse(page: str) -> dict[int, dict[str, str]]:
    """Return sector number to start, stop, pointing and comment, from the table HTML."""
    sectors: dict[int, dict[str, str]] = {}
    starts = [m.start() for m in _ROW_START.finditer(page)]
    for begin, end in zip(starts, [*starts[1:], len(page)], strict=True):
        cells = [_text(c) for c in _CELL.findall(page[begin:end])]
        match = _SECTOR.match(cells[0]) if cells else None
        if match is None:
            continue
        dates = [c for c in cells[1:] if _DATE.match(c)]
        if len(dates) < 2:  # noqa: PLR2004
            continue
        number = int(match.group(1))
        last_date = max(i for i, c in enumerate(cells) if _DATE.match(c))
        sectors[number] = {
            "pointing": cells[1] if not _DATE.match(cells[1]) else "",
            "start": _parse_date(dates[0]).isoformat(),
            "stop": _parse_date(dates[1]).isoformat(),
            "comment": " ".join(c for c in cells[last_date + 1 :] if c and c != "Download"),
        }
    return sectors


def main() -> None:
    """Fetch the table and write the TOML file."""
    url = endpoint("heasarc", "sector_table")
    retrieved = datetime.now(UTC)
    sectors = parse(get(url, timeout_s=HTTP_TIMEOUT_S).decode("utf-8", errors="replace"))
    finished = {
        n: s for n, s in sectors.items() if date.fromisoformat(s["stop"]) < retrieved.date()
    }
    lines = [
        "# TESS sector dates from the HEASARC sector table. Written by",
        "# scripts/record_sector_table.py; do not edit by hand.",
        f'source_url = "{url}"',
        f'retrieved_utc = "{retrieved.isoformat(timespec="seconds")}"',
        f"sectors_listed = {len(sectors)}",
        "",
    ]
    for number in sorted(finished):
        entry = finished[number]
        lines.extend(
            [
                f"[sector.{number}]",
                f'start = "{entry["start"]}"',
                f'stop = "{entry["stop"]}"',
                f'pointing = "{entry["pointing"]}"',
                f'comment = "{entry["comment"]}"',
                "",
            ]
        )
    OUTPUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"{len(sectors)} sectors listed, {len(finished)} finished before {retrieved.date()}")


if __name__ == "__main__":
    main()
