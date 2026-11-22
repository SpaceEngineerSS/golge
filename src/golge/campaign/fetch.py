"""Fetch every HLSP light curve of a star and write it in the internal schema."""

import dataclasses
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from golge.data import mast
from golge.data.cache import fetch_mast_file, fetch_url
from golge.data.readers import READERS, FileProvenance
from golge.data.schema import POINT_SCHEMA, SEGMENT_SCHEMA, Segment

_LOG = logging.getLogger(__name__)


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


def write_tables(
    tic_id: int, downloaded: Sequence[tuple[str, FileProvenance]], out_dir: Path
) -> tuple[pa.Table, pa.Table, list[str]]:
    """Read cached light-curve files and write a star's points and segments tables.

    ``downloaded`` holds (product, cached file) pairs as returned by
    ``golge.data.cache.fetch_mast_file``. Returns the segments table, the
    points table and the files that could not be read.
    """
    points, summaries, failures = [], [], []
    for product, cached in downloaded:
        reader = READERS.get(product)
        if reader is None:
            failures.append(f"{cached.path.name}: no reader for product {product!r}")
            continue
        try:
            segment = own_star(reader(cached), tic_id)
        except (KeyError, ValueError, OSError) as exc:
            failures.append(f"{cached.path.name}: {type(exc).__name__}: {exc}")
            continue
        points.append(segment.points())
        summaries.append(segment.summary())
    point_table = pa.concat_tables(points) if points else POINT_SCHEMA.empty_table()
    segment_table = pa.concat_tables(summaries) if summaries else SEGMENT_SCHEMA.empty_table()
    out_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(point_table, out_dir / f"tic{tic_id}_points.parquet")
    pq.write_table(segment_table, out_dir / f"tic{tic_id}_segments.parquet")
    return segment_table, point_table, failures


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
    pq.write_table(point_table, out_dir / f"tic{tic_id}_points.parquet")
    pq.write_table(segment_table, out_dir / f"tic{tic_id}_segments.parquet")
    return int(segment_table.num_rows)
