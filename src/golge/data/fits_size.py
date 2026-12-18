"""Check that a FITS file holds every byte its headers declare.

A partly downloaded light curve kept in the cache was read again by every
rerun of campaign 15's fetch: astropy warned that the file "may have been
truncated" and the QLP reader then failed with "buffer is too small for
requested array" (2026-12-18). The size a file must have follows from its
headers alone (FITS Standard 4.0, sections 3.1, 4.4.1 and 7.3), so a short
file is found by reading its header blocks, without reading its data.
"""

import io
import math
from pathlib import Path
from typing import BinaryIO

# FITS Standard 4.0, section 3.1: headers and data come in blocks of 2880
# bytes, a header is a sequence of 80-byte cards ending with the END card.
BLOCK_BYTES = 2880
CARD_BYTES = 80


class TruncatedFitsError(ValueError):
    """A FITS file ends before the data its headers declare."""


def _integer(cards: dict[str, str], keyword: str, default: int | None = None) -> int:
    if keyword not in cards:
        if default is None:
            msg = f"header has no {keyword}"
            raise TruncatedFitsError(msg)
        return default
    return int(cards[keyword].split("/", 1)[0].strip())


def _read_header(stream: BinaryIO) -> tuple[dict[str, str], int] | None:
    """Read one header from the stream's position: (cards, blocks), or None at its end."""
    cards: dict[str, str] = {}
    blocks = 0
    while True:
        block = stream.read(BLOCK_BYTES)
        if len(block) < BLOCK_BYTES:
            return None
        blocks += 1
        for start in range(0, BLOCK_BYTES, CARD_BYTES):
            card = block[start : start + CARD_BYTES].decode("ascii", errors="replace")
            keyword = card[:8].strip()
            if keyword == "END":
                return cards, blocks
            if card[8:10] == "= ":
                cards.setdefault(keyword, card[10:])


def declared_bytes(stream: BinaryIO, size: int) -> int:
    """Return how many bytes the headers of a FITS file declare, up to its last data byte.

    Every HDU's data size is ``|BITPIX|/8 * GCOUNT * (PCOUNT + NAXIS1 * ...
    * NAXISn)`` (FITS Standard 4.0, section 7.3; equation 2 for the primary
    HDU, where PCOUNT = 0 and GCOUNT = 1). Bytes after the last HDU that do
    not begin an extension are ignored. The padding of the last HDU's data
    is not required: the data must be there, its fill to a whole block not.
    A header cut short counts as declaring one block more than the file has.
    """
    offset = 0
    last = 0
    while offset < size:
        stream.seek(offset)
        head = stream.read(8)
        stream.seek(offset)
        if head != (b"SIMPLE  " if offset == 0 else b"XTENSION"):
            if offset == 0:
                msg = "not a FITS file: it does not begin with SIMPLE"
                raise TruncatedFitsError(msg)
            break
        header = _read_header(stream)
        if header is None:
            return max(size, offset) + BLOCK_BYTES
        cards, blocks = header
        axes = _integer(cards, "NAXIS")
        data = 0
        if axes > 0:
            elements = math.prod(_integer(cards, f"NAXIS{i}") for i in range(1, axes + 1))
            data = (
                abs(_integer(cards, "BITPIX"))
                // 8
                * _integer(cards, "GCOUNT", 1)
                * (_integer(cards, "PCOUNT", 0) + elements)
            )
        start = offset + blocks * BLOCK_BYTES
        last = start + data
        offset = start + math.ceil(data / BLOCK_BYTES) * BLOCK_BYTES
    return last


def check_fits_bytes(body: bytes, name: str) -> None:
    """Raise ``TruncatedFitsError`` if a downloaded FITS body is shorter than its headers say."""
    expected = declared_bytes(io.BytesIO(body), len(body))
    if len(body) < expected:
        msg = f"{name}: {len(body)} bytes, its headers declare {expected}"
        raise TruncatedFitsError(msg)


def check_fits_file(path: Path) -> None:
    """Raise ``TruncatedFitsError`` if a FITS file is shorter than its headers say."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        expected = declared_bytes(stream, size)
    if size < expected:
        msg = f"{path.name}: {size} bytes, its headers declare {expected}"
        raise TruncatedFitsError(msg)
