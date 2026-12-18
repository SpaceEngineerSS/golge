"""Fetch every HLSP light curve of a star and write it in the internal schema."""

import dataclasses
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from golge.data import mast
from golge.data.atomic import replacing
from golge.data.cache import discard, fetch_mast_file, fetch_script_file, fetch_url
from golge.data.fits_size import TruncatedFitsError
from golge.data.readers import READERS, FileProvenance
from golge.data.schema import POINT_SCHEMA, SEGMENT_SCHEMA, Segment

_LOG = logging.getLogger(__name__)

# What a reader raises on a file it cannot read; astropy raises TypeError
# ("buffer is too small for requested array") on a truncated table.
READ_ERRORS = (KeyError, ValueError, OSError, TypeError)


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Outcome of fetching one star."""

    tic_id: int
    segments: int
    points: int
    products: tuple[str, ...]
    failures: tuple[str, ...]
    fetch_s: float
    normalise_s: float
    unreadable: tuple[str, ...] = ()
    """The failures that a new download did not cure: files still short or unreadable."""


def own_star(segment: Segment, tic_id: int) -> Segment:
    """Return the segment labelled with the requested star's TIC.

    Files are fetched for one star (MAST products of its TIC, TGLC files of its
    Gaia ID), so they are its light curves. A file whose header names another
    TIC (a TIC duplicate of the same Gaia source; seen on TGLC files of two
    gate stars, 2026-11-22) is relabelled, and the header's TIC kept in the
    segment's notes.
    """
    if int(segment.tic_id) == int(tic_id):
        return segment
    note = f"file header TIC {int(segment.tic_id)}; relabelled to the requested TIC {int(tic_id)}"
    return dataclasses.replace(segment, tic_id=int(tic_id), notes=(*segment.notes, note))


Refetch = Callable[[str, FileProvenance], FileProvenance]


@dataclass
class _Read:
    points: list[pa.Table] = dataclasses.field(default_factory=list)
    summaries: list[pa.Table] = dataclasses.field(default_factory=list)
    failures: list[str] = dataclasses.field(default_factory=list)
    unreadable: list[str] = dataclasses.field(default_factory=list)


def _failure(name: str, error: BaseException) -> str:
    return f"{name}: {type(error).__name__}: {error}"


def _read_files(
    tic_id: int, downloaded: Sequence[tuple[str, FileProvenance]], refetch: Refetch | None
) -> _Read:
    """Read a star's cached files; with ``refetch``, a file that fails is downloaded once more.

    The failed file is removed from the cache first (``cache.discard``); the
    new download checks that the file is whole, with its own bounded retries
    (``[download] whole_file_attempts``). A file still short or unreadable
    goes to ``unreadable``; a new download that fails for another reason (the
    network) goes to ``failures``, for the next run to retry.
    """
    out = _Read()
    for product, cached in downloaded:
        reader = READERS.get(product)
        if reader is None:
            out.failures.append(f"{cached.path.name}: no reader for product {product!r}")
            continue
        try:
            segment = own_star(reader(cached), tic_id)
        except READ_ERRORS as exc:
            if refetch is None:
                out.failures.append(_failure(cached.path.name, exc))
                continue
            _LOG.warning("TIC %d: %s", tic_id, _failure(cached.path.name, exc))
            discard(cached.path, f"unreadable: {type(exc).__name__}")
            try:
                again = refetch(product, cached)
            except TruncatedFitsError as error:
                out.unreadable.append(_failure(cached.path.name, error))
                continue
            except (OSError, ValueError, RuntimeError) as error:
                out.failures.append(_failure(cached.path.name, error))
                continue
            try:
                segment = own_star(reader(again), tic_id)
            except READ_ERRORS as error:
                out.unreadable.append(_failure(cached.path.name, error))
                continue
        out.points.append(segment.points())
        out.summaries.append(segment.summary())
    return out


def write_tables(
    tic_id: int,
    downloaded: Sequence[tuple[str, FileProvenance]],
    out_dir: Path,
    refetch: Refetch | None = None,
) -> tuple[pa.Table, pa.Table, list[str]]:
    """Read cached light-curve files and write a star's points and segments tables.

    ``downloaded`` holds (product, cached file) pairs as returned by
    ``golge.data.cache.fetch_mast_file``. Returns the segments table, the
    points table and the files that could not be read. With ``refetch``, a
    file that cannot be read is removed from the cache and downloaded once
    more (``_read_files``).
    """
    read = _read_files(tic_id, downloaded, refetch)
    segment_table, point_table = _write(tic_id, read, out_dir)
    return segment_table, point_table, [*read.failures, *read.unreadable]


def _write(tic_id: int, read: _Read, out_dir: Path) -> tuple[pa.Table, pa.Table]:
    points, summaries = read.points, read.summaries
    point_table = pa.concat_tables(points) if points else POINT_SCHEMA.empty_table()
    segment_table = pa.concat_tables(summaries) if summaries else SEGMENT_SCHEMA.empty_table()
    out_dir.mkdir(parents=True, exist_ok=True)
    # The segments table marks the star as fetched (fetch_indexed_in_batches):
    # it is written last, and both tables whole or not at all.
    with replacing(out_dir / f"tic{tic_id}_points.parquet") as partial:
        pq.write_table(point_table, partial)
    with replacing(out_dir / f"tic{tic_id}_segments.parquet") as partial:
        pq.write_table(segment_table, partial)
    return segment_table, point_table


def fetch_star(
    tic_id: int, out_dir: Path, extra_urls: Sequence[tuple[str, str]] = ()
) -> FetchResult:
    """Download, read and normalise all QLP, TESS-SPOC and TGLC light curves of a star.

    Parameters
    ----------
    tic_id
        TIC identifier.
    out_dir
        Where ``tic<id>_points.parquet`` and ``tic<id>_segments.parquet`` go.
    extra_urls
        (product, URL) pairs for files the MAST API does not index, such as
        TGLC Sectors 12-55 found in the official download scripts.

    Files that cannot be read are listed in ``failures`` instead of stopping
    the star.
    """
    start = time.perf_counter()
    observations = mast.product_observations(tic_id)
    products = mast.light_curve_products(observations) if len(observations) else []
    downloaded = []
    for row in products:
        product = mast.product_from_filename(str(row["productFilename"]))
        cached = fetch_mast_file(product, str(row["dataURI"]), str(row["productFilename"]))
        downloaded.append((product, cached))
    for product, url in extra_urls:
        downloaded.append((product, fetch_url(product, url)))
    fetched = time.perf_counter()

    segment_table, point_table, failures = write_tables(tic_id, downloaded, out_dir)
    done = time.perf_counter()
    for failure in failures:
        _LOG.warning("TIC %d: %s", tic_id, failure)
    return FetchResult(
        tic_id=tic_id,
        segments=segment_table.num_rows,
        points=point_table.num_rows,
        products=tuple(sorted({p for p, _ in downloaded})),
        failures=tuple(failures),
        fetch_s=fetched - start,
        normalise_s=done - fetched,
    )


def fetch_indexed(
    files: Mapping[int, Sequence[tuple[str, str]]],
    out_dir: Path,
    extra_urls: Mapping[int, Sequence[tuple[str, str]]],
    connections: int,
) -> list[FetchResult]:
    """Download and normalise the light curves of stars whose files come from the indexes.

    The same result as ``fetch_star`` for every star, without a MAST query:
    ``files`` holds each star's (product, URL) pairs from the per-sector
    indexes of the official bulk scripts (``golge.data.bulk_index``), and
    ``extra_urls`` its files found elsewhere (TGLC Sectors 12-55). All files
    are downloaded first, ``connections`` at a time, then each star's tables
    are written. A file that cannot be downloaded is listed in its star's
    ``failures``; the star's other files are kept. A file that cannot be read
    is removed from the cache and downloaded again (``_read_files``); a file
    still short or unreadable is listed in ``unreadable`` as well.
    """
    start = time.perf_counter()
    wanted = sorted({pair for pairs in files.values() for pair in pairs})

    def one(pair: tuple[str, str]) -> FileProvenance | Exception:
        try:
            return fetch_script_file(pair[0], pair[1])
        except (OSError, ValueError, RuntimeError) as error:
            return error

    with ThreadPoolExecutor(max_workers=max(1, connections)) as pool:
        got = dict(zip(wanted, pool.map(one, wanted), strict=True))
    url_of = {
        outcome.path: pair[1] for pair, outcome in got.items() if not isinstance(outcome, Exception)
    }

    def refetch(product: str, cached: FileProvenance) -> FileProvenance:
        return fetch_script_file(product, url_of[cached.path])

    fetched = time.perf_counter()
    share = (fetched - start) / max(1, len(files))
    results = []
    for tic_id in sorted(files):
        begin = time.perf_counter()
        downloaded: list[tuple[str, FileProvenance]] = []
        missing: list[str] = []
        short: list[str] = []
        for pair in files[tic_id]:
            outcome = got[pair]
            if isinstance(outcome, Exception):
                failure = _failure(pair[1].rsplit("/", 1)[-1], outcome)
                (short if isinstance(outcome, TruncatedFitsError) else missing).append(failure)
            else:
                downloaded.append((pair[0], outcome))
        for product, url in extra_urls.get(tic_id, ()):
            downloaded.append((product, fetch_url(product, url)))
        read = _read_files(tic_id, downloaded, refetch)
        segment_table, point_table = _write(tic_id, read, out_dir)
        unreadable = [*short, *read.unreadable]
        failures = [*missing, *read.failures, *unreadable]
        for failure in failures:
            _LOG.warning("TIC %d: %s", tic_id, failure)
        results.append(
            FetchResult(
                tic_id=tic_id,
                segments=segment_table.num_rows,
                points=point_table.num_rows,
                products=tuple(sorted({p for p, _ in downloaded})),
                failures=tuple(failures),
                fetch_s=share,
                normalise_s=time.perf_counter() - begin,
                unreadable=tuple(unreadable),
            )
        )
    return results


def fetch_indexed_in_batches(
    files: Mapping[int, Sequence[tuple[str, str]]],
    out_dir: Path,
    *,
    connections: int,
    batch: int,
    after_batch: Callable[[list[FetchResult]], None],
) -> list[FetchResult]:
    """Run ``fetch_indexed`` over the stars not fetched yet, ``batch`` stars at a time.

    Resumable: a star whose segments table exists in ``out_dir`` is skipped.
    ``after_batch`` is called with each batch's results once its tables are
    written; the caller logs there and keeps the raw cache under the disk
    budget (``golge.data.budget.evict``), so the raw files of a batch are
    never evicted before they are read.
    """
    todo = [t for t in sorted(files) if not (out_dir / f"tic{t}_segments.parquet").is_file()]
    results: list[FetchResult] = []
    for start in range(0, len(todo), max(1, batch)):
        part = {t: files[t] for t in todo[start : start + max(1, batch)]}
        done = fetch_indexed(part, out_dir, {}, connections)
        after_batch(done)
        results.extend(done)
    return results


def reingest_star(tic_id: int, src_dir: Path, out_dir: Path) -> int:
    """Rebuild a star's tables from the cached files its segments table lists.

    No network: every file of ``tic<id>_segments.parquet`` in ``src_dir`` is
    read from the cache (``golge.data.cache.cache_path``), its sha256 is
    checked against the segment row, and the current readers write fresh
    points and segments tables to ``out_dir`` (P3.0d: the orbit identifier
    and background columns). Returns the number of segments.
    """
    import hashlib  # noqa: PLC0415

    import pandas as pd  # noqa: PLC0415

    from golge.data.cache import cache_path  # noqa: PLC0415
    from golge.data.readers import FileProvenance  # noqa: PLC0415

    old = pd.read_parquet(src_dir / f"tic{tic_id}_segments.parquet")
    points, summaries = [], []
    for row in old.to_dict("records"):
        product = str(row["source_product"])
        path = cache_path(product, str(row["file_name"]))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != row["sha256"]:
            msg = f"{path}: sha256 {digest} != {row['sha256']} recorded at fetch"
            raise ValueError(msg)
        provenance = FileProvenance(
            path=path,
            source_url=str(row["source_url"]),
            sha256=digest,
            retrieved_utc=pd.Timestamp(row["retrieved_utc"]).to_pydatetime(),
        )
        segment = own_star(READERS[product](provenance), tic_id)
        points.append(segment.points())
        summaries.append(segment.summary())
    point_table = pa.concat_tables(points) if points else POINT_SCHEMA.empty_table()
    segment_table = pa.concat_tables(summaries) if summaries else SEGMENT_SCHEMA.empty_table()
    out_dir.mkdir(parents=True, exist_ok=True)
    # The segments table marks the star as fetched (fetch_indexed_in_batches):
    # it is written last, and both tables whole or not at all.
    with replacing(out_dir / f"tic{tic_id}_points.parquet") as partial:
        pq.write_table(point_table, partial)
    with replacing(out_dir / f"tic{tic_id}_segments.parquet") as partial:
        pq.write_table(segment_table, partial)
    return int(segment_table.num_rows)
