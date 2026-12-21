"""Membership tests against the official TGLC per-sector target lists.

TGLC light curves for Sectors 12-55 exist but are not indexed by the MAST API
(configs/endpoints.toml, ``[tglc]``). Each sector's target list is a CSV of
``GAIADR3_ID,TIC_ID,RA,DEC`` rows between 0.4 and 1.2 GB in size. The rows are
sorted by the Gaia DR3 ID as decimal text, not as a number: in the Sector 17
list "2247423486827984896" is followed by "304229167984803200" (checked
2026-11-02). Instead of downloading a list, a star's ID is found by binary
search over that text order with HTTP range requests. The order is checked
before and during every search; if it is violated the search stops with an
error, because the method depends on it.
"""

import logging
from collections.abc import Callable

import requests

from golge.config import load_config
from golge.net import Backoff, EndpointError, get, network_backoff, retry_transient

_LOG = logging.getLogger(__name__)

RangeReader = Callable[[str, int, int], bytes]


class UnsortedListError(RuntimeError):
    """A target list was found not to be sorted by Gaia DR3 ID."""


def target_list_url(sector: int) -> str:
    """Return the official target-list URL of a TGLC sector."""
    return str(load_config("endpoints")["tglc"]["target_list"]).format(sector=sector)


def _head_length(url: str, timeout_s: float) -> int:
    try:
        response = requests.head(url, timeout=timeout_s, allow_redirects=True)
    except requests.RequestException as exc:
        raise EndpointError(url, None, str(exc)) from exc
    if not response.ok:
        raise EndpointError(url, response.status_code, response.reason or "error")
    if "Content-Length" not in response.headers:
        raise EndpointError(url, response.status_code, "no Content-Length")
    return int(response.headers["Content-Length"])


def content_length(url: str, timeout_s: float, backoff: Backoff | None = None) -> int:
    """Return the size in bytes of a remote file, from a HEAD request.

    Transient failures (HTTP 429 and 5xx, dropped connections, timeouts) are
    retried with ``backoff``, by default the configured one
    (``golge.net.network_backoff``); each retry is logged. Campaign 16's
    selection stopped on one HTTP 503 to this request (2026-12-18).

    Raises
    ------
    EndpointError
        If the request fails for good or the server gives no length.
    """
    return retry_transient(
        lambda: _head_length(url, timeout_s), backoff or network_backoff(), f"HEAD {url}"
    )


def http_range_reader(timeout_s: float, backoff: Backoff | None = None) -> RangeReader:
    """Return a function that reads bytes ``[start, end)`` of a URL.

    Transient failures are retried with ``backoff``, by default the
    configured one (``golge.net.network_backoff``).
    """
    patience = backoff or network_backoff()

    def read(url: str, start: int, end: int) -> bytes:
        headers = {"Range": f"bytes={start}-{end - 1}"}
        return get(url, timeout_s=timeout_s, headers=headers, backoff=patience)

    return read


def _first_id_after(chunk: bytes, *, at_file_start: bool) -> tuple[bytes | None, list[bytes]]:
    """Return the first complete row's ID text in a chunk and all complete row IDs."""
    lines = chunk.split(b"\n")
    # The first piece is a partial line unless the chunk starts the file.
    complete = lines[:-1] if at_file_start else lines[1:-1]
    ids = [line.split(b",", 1)[0] for line in complete if line and not line.startswith(b"#")]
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
    key = str(gaia_id).encode("ascii")
    low, high = 0, size
    seen: list[tuple[int, bytes]] = []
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
                msg = f"{url} is not sorted by Gaia DR3 ID text near byte {middle}"
                raise UnsortedListError(msg)
        seen.append((middle, first))
        if first == key:
            return True
        if first < key:
            low = middle
        else:
            high = middle
    _, ids = _first_id_after(read(url, low, min(high + chunk_bytes, size)), at_file_start=low == 0)
    if ids != sorted(ids):
        msg = f"{url} is not sorted by Gaia DR3 ID text between bytes {low} and {high}"
        raise UnsortedListError(msg)
    return key in ids


def check_sorted(
    url: str, size: int, read: RangeReader, probes: int = 16, chunk_bytes: int = 4096
) -> None:
    """Sample evenly spaced offsets and require their ID texts to increase.

    Binary search alone cannot reveal a list made of several sorted runs, so
    this check runs once per list before any search.

    Raises
    ------
    UnsortedListError
        If the sampled IDs are not strictly increasing.
    """
    previous: bytes | None = None
    for index in range(probes):
        offset = size * index // probes
        chunk = read(url, offset, min(offset + chunk_bytes, size))
        first, _ = _first_id_after(chunk, at_file_start=offset == 0)
        if first is None:
            continue
        if previous is not None and first <= previous:
            msg = (
                f"{url} is not sorted by Gaia DR3 ID text: {first.decode()} follows "
                f"{previous.decode()} near byte {offset}"
            )
            raise UnsortedListError(msg)
        previous = first


def needed_pairs(
    tics: list[int], sectors: list[list[int]], first: int, last: int
) -> set[tuple[int, int]]:
    """Return the (TIC, sector) pairs a target-list check must hold for these stars.

    Only sectors ``first`` to ``last`` have official target lists.
    """
    return {
        (int(t), int(s))
        for t, observed in zip(tics, sectors, strict=True)
        for s in observed
        if first <= int(s) <= last
    }


def lists_cover(checked: set[tuple[int, int]], needed: set[tuple[int, int]]) -> bool:
    """Return whether a stored target-list check covers every needed (TIC, sector) pair.

    A fold's fetch must not reuse another fold's lookup (gate fold 1
    post-mortem, b3): a check that misses any pair is rebuilt.
    """
    return needed <= checked


def stored_urls(stored: object, tics: set[int]) -> dict[int, list[tuple[str, str]]] | None:
    """Return a stored TGLC script lookup when it was made for exactly these stars, else None.

    The lookup is ``{"stars": [...], "urls": {tic: [[product, url], ...]}}``;
    the older form (the URL map alone, with no star list) is never reused.
    """
    if not isinstance(stored, dict) or "stars" not in stored or "urls" not in stored:
        return None
    if {int(t) for t in stored["stars"]} != tics:
        return None
    return {int(t): [(str(p), str(u)) for p, u in v] for t, v in stored["urls"].items()}
