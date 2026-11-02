"""TGLC light-curve URLs for Sectors 12-55 from the official download scripts.

The MAST API does not index TGLC Sectors 12-55 (ADR 0003). Each sector's
official download script (``configs/endpoints.toml``, ``[tglc]``) holds one
``curl`` line per file, with the file's archive URL. The scripts are 0.6 to
2.2 GB, so a star's line is found by binary search with HTTP range requests.

Lines are ordered by output path. Within one camera-CCD block the path groups
are "00" plus the first 14 digits of the Gaia DR3 ID, followed by the file
name with the full ID, so the order equals that of ``(camera-CCD, ID + "-")``
compared as text (checked on Sector 17, 2026-11-03). The search compares that
key, verifies the order at every probe, and returns the URL exactly as written
in the script. No path or URL is constructed.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from golge.config import load_config
from golge.data.tglc_lists import RangeReader, UnsortedListError

_LINE = re.compile(
    r"--output '(?P<path>s(?P<sector>\d{4})/(?P<ccd>cam\d-ccd\d)/[^']*gaiaid-(?P<gaia>\d+)-[^']*)' "
    r"'(?P<url>https://[^']+)'"
)


@dataclass(frozen=True, slots=True)
class ScriptHit:
    """A light-curve URL found in a download script, with where it was found."""

    url: str
    script_url: str
    byte_offset: int
    checked_utc: datetime


def script_url(sector: int) -> str:
    """Return the official download-script URL of a TGLC sector."""
    return str(load_config("endpoints")["tglc"]["download_script"]).format(sector=sector)


def _key(ccd: str, gaia_id: str) -> tuple[str, str]:
    return ccd, gaia_id + "-"


def _parse(chunk: bytes, *, at_file_start: bool) -> list[tuple[int, tuple[str, str], str]]:
    """Return (offset in chunk, sort key, url) for every complete curl line."""
    text = chunk.decode("utf-8", errors="replace")
    lines = text.split("\n")
    complete = lines[:-1] if at_file_start else lines[1:-1]
    position = 0 if at_file_start else len(lines[0]) + 1
    out = []
    for line in complete:
        match = _LINE.search(line)
        if match is not None:
            key = _key(match.group("ccd"), match.group("gaia"))
            out.append((position, key, match.group("url")))
        position += len(line) + 1
    return out


def check_script_order(
    url: str, size: int, read: RangeReader, probes: int = 16, chunk_bytes: int = 8192
) -> None:
    """Sample evenly spaced offsets and require their keys to increase.

    A single binary search cannot reveal a script made of several sorted runs,
    so this runs once per script before any search.

    Raises
    ------
    UnsortedListError
        If the sampled keys are not strictly increasing.
    """
    previous: tuple[str, str] | None = None
    for index in range(probes):
        offset = size * index // probes
        rows = _parse(read(url, offset, min(offset + chunk_bytes, size)), at_file_start=offset == 0)
        if not rows:
            continue
        first = rows[0][1]
        if previous is not None and first <= previous:
            msg = f"{url} is not in (camera-CCD, Gaia ID) text order near byte {offset}"
            raise UnsortedListError(msg)
        previous = first


def find_url(
    placement: tuple[int, int, int],
    gaia_id: int,
    *,
    size: int,
    read: RangeReader,
    chunk_bytes: int = 8192,
) -> ScriptHit | None:
    """Find a star's light-curve URL in a sector's download script.

    Parameters
    ----------
    placement
        (sector, camera, ccd) where the star fell, from TESScut.
    gaia_id
        Gaia DR3 source ID.
    size
        Script size in bytes.
    read
        Reader of byte ranges, see ``golge.data.tglc_lists.http_range_reader``.
    chunk_bytes
        Bytes per probe; must exceed two script lines.

    Returns
    -------
    ScriptHit or None
        The URL, or None when the star has no line in the script.

    Raises
    ------
    UnsortedListError
        If two probes show lines out of the expected order.
    """
    sector, camera, ccd = placement
    url = script_url(sector)
    target = _key(f"cam{camera}-ccd{ccd}", str(gaia_id))
    low, high = 0, size
    seen: list[tuple[int, tuple[str, str]]] = []
    while high - low > chunk_bytes:
        middle = (low + high) // 2
        rows = _parse(read(url, middle, min(middle + chunk_bytes, size)), at_file_start=False)
        if not rows:
            high = middle
            continue
        first = rows[0][1]
        for position, value in seen:
            if (position < middle and value > first) or (position > middle and value < first):
                msg = f"{url} is not in (camera-CCD, Gaia ID) text order near byte {middle}"
                raise UnsortedListError(msg)
        seen.append((middle, first))
        if first < target:
            low = middle
        else:
            high = middle
    rows = _parse(read(url, low, min(high + chunk_bytes, size)), at_file_start=low == 0)
    keys = [key for _, key, _ in rows]
    if keys != sorted(keys):
        msg = f"{url} is not in (camera-CCD, Gaia ID) text order between bytes {low} and {high}"
        raise UnsortedListError(msg)
    for offset, key, line_url in rows:
        if key == target:
            return ScriptHit(line_url, url, low + offset, datetime.now(UTC).replace(microsecond=0))
    return None
