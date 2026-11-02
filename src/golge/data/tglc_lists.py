"""Membership tests against the official TGLC per-sector target lists.

TGLC light curves for Sectors 12-55 exist but are not indexed by the MAST API
(configs/endpoints.toml, ``[tglc]``). Each sector's target list is a CSV of
``GAIADR3_ID,TIC_ID,RA,DEC`` rows sorted by Gaia DR3 ID, between 0.4 and
1.2 GB in size. Instead of downloading a list, a star's Gaia DR3 ID is found
by binary search with HTTP range requests. The sort order is checked at every
probe; if it is ever violated the search stops with an error, because the
method depends on it.
"""

import logging
from collections.abc import Callable

import requests

from golge.config import load_config
from golge.net import EndpointError, RetryPolicy, get

_LOG = logging.getLogger(__name__)

RangeReader = Callable[[str, int, int], bytes]


class UnsortedListError(RuntimeError):
    """A target list was found not to be sorted by Gaia DR3 ID."""


def target_list_url(sector: int) -> str:
    """Return the official target-list URL of a TGLC sector."""
    return str(load_config("endpoints")["tglc"]["target_list"]).format(sector=sector)


def content_length(url: str, timeout_s: float) -> int:
    """Return the size in bytes of a remote file, from a HEAD request.

    Raises
    ------
    EndpointError
        If the request fails or the server gives no length.
    """
    try:
        response = requests.head(url, timeout=timeout_s, allow_redirects=True)
    except requests.RequestException as exc:
        raise EndpointError(url, None, str(exc)) from exc
    if not response.ok or "Content-Length" not in response.headers:
        raise EndpointError(url, response.status_code, "no Content-Length")
    return int(response.headers["Content-Length"])


def http_range_reader(timeout_s: float, retry: RetryPolicy) -> RangeReader:
    """Return a function that reads bytes ``[start, end)`` of a URL."""

    def read(url: str, start: int, end: int) -> bytes:
        headers = {"Range": f"bytes={start}-{end - 1}"}
        return get(url, timeout_s=timeout_s, headers=headers, retry=retry)

    return read


def _first_id_after(chunk: bytes, *, at_file_start: bool) -> tuple[int | None, list[int]]:
    """Return the first complete row's ID in a chunk and all complete row IDs."""
    lines = chunk.split(b"\n")
    # The first piece is a partial line unless the chunk starts the file.
    complete = lines[:-1] if at_file_start else lines[1:-1]
    ids = [int(line.split(b",", 1)[0]) for line in complete if line and not line.startswith(b"#")]
    return (ids[0] if ids else None), ids


def contains(url: str, size: int, gaia_id: int, read: RangeReader, chunk_bytes: int = 4096) -> bool:
    """Return whether a sorted target list contains a Gaia DR3 ID.

    Parameters
    ----------
    url
        Target-list URL.
    size
        File size in bytes.
    gaia_id
        Gaia DR3 source ID to look for.
    read
        Reader of byte ranges, see :func:`http_range_reader`.
    chunk_bytes
        Bytes read per probe; must exceed the longest row.

    Raises
    ------
    UnsortedListError
        If two probes show IDs out of order.
    """
    low, high = 0, size
    seen: list[tuple[int, int]] = []
    while high - low > chunk_bytes:
        middle = (low + high) // 2
        first, _ = _first_id_after(
            read(url, middle, min(middle + chunk_bytes, size)), at_file_start=False
        )
        if first is None:
            high = middle
            continue
        for position, value in seen:
            if (position < middle and value > first) or (position > middle and value < first):
                msg = f"{url} is not sorted by Gaia DR3 ID near byte {middle}"
                raise UnsortedListError(msg)
        seen.append((middle, first))
        if first == gaia_id:
            return True
        if first < gaia_id:
            low = middle
        else:
            high = middle
    _, ids = _first_id_after(read(url, low, min(high + chunk_bytes, size)), at_file_start=low == 0)
    if ids != sorted(ids):
        msg = f"{url} is not sorted by Gaia DR3 ID between bytes {low} and {high}"
        raise UnsortedListError(msg)
    return gaia_id in ids


def check_sorted(
    url: str, size: int, read: RangeReader, probes: int = 16, chunk_bytes: int = 4096
) -> None:
    """Sample evenly spaced offsets and require their Gaia DR3 IDs to increase.

    Binary search alone cannot reveal a list made of several sorted runs, so
    this check runs once per list before any search.

    Raises
    ------
    UnsortedListError
        If the sampled IDs are not strictly increasing.
    """
    previous: int | None = None
    for index in range(probes):
        offset = size * index // probes
        chunk = read(url, offset, min(offset + chunk_bytes, size))
        first, _ = _first_id_after(chunk, at_file_start=offset == 0)
        if first is None:
            continue
        if previous is not None and first <= previous:
            msg = (
                f"{url} is not sorted by Gaia DR3 ID: {first} follows {previous} near byte {offset}"
            )
            raise UnsortedListError(msg)
        previous = first
