"""On-disk cache of downloaded light-curve files with provenance sidecars."""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from golge.config import load_config
from golge.data.bulk_index import data_uri
from golge.data.fits_size import TruncatedFitsError, check_fits_bytes, check_fits_file
from golge.data.readers import FileProvenance
from golge.endpoints import endpoint
from golge.mast_limit import limited
from golge.net import EndpointError, RetryPolicy, get, network_backoff
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)


def cache_path(product: str, file_name: str) -> Path:
    """Return the cache location of one file."""
    return data_dir() / "cache" / "mast" / product.lower() / file_name


def discard(path: Path, reason: str) -> None:
    """Remove one cached file and its provenance sidecar, logging why."""
    _LOG.warning("Removing cached %s (%s); it will be downloaded again", path, reason)
    path.unlink(missing_ok=True)
    path.with_name(path.name + ".provenance.json").unlink(missing_ok=True)


def _whole(path: Path, record: Mapping[str, object]) -> str | None:
    """Return why a cached file is not whole, or None when it is.

    Its size must be the one recorded at download, and a FITS file must hold
    every byte its headers declare (``golge.data.fits_size``).
    """
    recorded = record.get("size_bytes")
    size = path.stat().st_size
    if recorded is not None and int(str(recorded)) != size:
        return f"{size} bytes on disk, {recorded} recorded at download"
    if path.suffix.lower() == ".fits":
        try:
            check_fits_file(path)
        except TruncatedFitsError as error:
            return str(error)
    return None


def _cached(path: Path) -> FileProvenance | None:
    """Return a cached file's provenance; None when it is missing or was not whole and removed."""
    sidecar = path.with_name(path.name + ".provenance.json")
    if not (path.is_file() and sidecar.is_file()):
        return None
    record = json.loads(sidecar.read_text(encoding="utf-8"))
    broken = _whole(path, record)
    if broken is not None:
        discard(path, broken)
        return None
    return FileProvenance(
        path=path,
        source_url=record["source_url"],
        sha256=record["sha256"],
        retrieved_utc=datetime.fromisoformat(record["retrieved_utc"]),
    )


def _download(  # noqa: PLR0913 - one file's location, its source and its check
    product: str,
    file_name: str,
    url: str,
    params: Mapping[str, str] | None,
    source_url: str,
    *,
    check: Callable[[bytes], bool] | None = None,
    mirror_of: str | None = None,
    patient: bool = True,
) -> FileProvenance:
    # patient: transient failures are retried with the [network] backoff
    # (about 2 h); the AWS copy is not, because MAST is its fallback.
    path = cache_path(product, file_name)
    cached = _cached(path)
    if cached is not None:
        return cached
    http = load_config("runtime")["http"]
    attempts = int(load_config("runtime")["download"]["whole_file_attempts"])
    for attempt in range(1, attempts + 1):
        retrieved = datetime.now(UTC).replace(microsecond=0)
        body = get(
            url,
            params=params,
            timeout_s=float(http["timeout_s"]),
            retry=None if patient else RetryPolicy.from_config(http),
            backoff=network_backoff() if patient else None,
        )
        if check is not None and not check(body):
            msg = f"{url}: body fails its integrity check"
            raise ValueError(msg)
        try:
            if path.suffix.lower() == ".fits":
                check_fits_bytes(body, file_name)
            break
        except TruncatedFitsError as error:
            if attempt == attempts:
                _LOG.warning("%s from %s: still not whole after %d downloads", error, url, attempts)
                raise
            _LOG.warning(
                "%s from %s (download %d of %d); downloading it again",
                error,
                url,
                attempt,
                attempts,
            )
            time.sleep(float(http["retry_pause_s"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written under a temporary name and renamed, so a stopped run leaves no
    # partial file under the cache name; a write cut short on the file system
    # is caught by the size before the rename.
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(body)
    if partial.stat().st_size != len(body):
        written = partial.stat().st_size
        partial.unlink(missing_ok=True)
        msg = f"{partial}: {written} bytes written of {len(body)}"
        raise OSError(msg)
    partial.replace(path)
    provenance = FileProvenance(
        path=path,
        source_url=source_url,
        sha256=hashlib.sha256(body).hexdigest(),
        retrieved_utc=retrieved,
    )
    record: dict[str, object] = {
        "source_url": source_url,
        "sha256": provenance.sha256,
        "retrieved_utc": retrieved.isoformat(),
        "size_bytes": len(body),
    }
    if mirror_of is not None:
        record["mirror_of"] = mirror_of
    path.with_name(path.name + ".provenance.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )
    _LOG.debug("Cached %s (%d bytes)", path, len(body))
    return provenance


HLSP_URI_PREFIX = "mast:HLSP/"  # MAST data URIs of HLSP files (product list "dataURI")
_S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
_MAST_PACE = threading.Lock()
_MAST_LAST = [0.0]


def aws_object(data_uri: str, file_name: str) -> tuple[str, str] | None:
    """Return (URL, ETag) of a MAST HLSP file in the AWS Open Data copy, or None.

    The bucket is listed under the directory of the MAST data URI; the URL is
    the listed key whose name is ``file_name``, so nothing is guessed. None
    for non-HLSP URIs and for keys the listing does not hold.
    """
    if not data_uri.startswith(HLSP_URI_PREFIX):
        return None
    directory = data_uri[len(HLSP_URI_PREFIX) :].rsplit("/", 1)[0]
    bucket = endpoint("aws", "bucket")
    prefix = f"{endpoint('aws', 'hlsp_prefix')}{directory}/"
    http = load_config("runtime")["http"]
    body = get(
        bucket,
        params={"list-type": "2", "prefix": prefix},
        timeout_s=float(http["timeout_s"]),
        retry=RetryPolicy.from_config(http),
    )
    root = ET.fromstring(body)  # noqa: S314 - the listing of a public bucket
    for item in root.iter(f"{_S3_NS}Contents"):
        key = item.findtext(f"{_S3_NS}Key") or ""
        if key.rsplit("/", 1)[-1] == file_name:
            return f"{bucket}/{key}", (item.findtext(f"{_S3_NS}ETag") or "").strip('"')
    return None


def _etag_ok(body: bytes, etag: str) -> bool:
    """Return whether a single-part object's body matches its ETag (its MD5)."""
    if "-" in etag or not etag:  # multipart upload: the ETag is not an MD5
        return True
    return hashlib.md5(body, usedforsecurity=False).hexdigest() == etag


def _paced_mast(fetch: Callable[[], FileProvenance]) -> FileProvenance:
    """Run one MAST download at most every ``mast_min_interval_s`` across threads."""
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    with _MAST_PACE:
        time.sleep(max(0.0, pause - (time.monotonic() - _MAST_LAST[0])))
        try:
            # A MAST download holds a shared MAST slot (golge.mast_limit).
            return limited(fetch)()
        finally:
            _MAST_LAST[0] = time.monotonic()


def fetch_mast_file(product: str, data_uri: str, file_name: str) -> FileProvenance:
    """Return a cached MAST file, downloading it by data URI if needed.

    With ``configs/runtime.toml [download] aws_first``, HLSP files come from
    the AWS Open Data copy (``aws_object``), checked against the listing's
    ETag; a missing key, an HTTP error or a failed check falls back to MAST,
    paced. The sidecar records the URL used and the MAST data URI.
    """
    base = endpoint("mast", "download")
    mast_url = f"{base}?uri={data_uri}"
    cached = _cached(cache_path(product, file_name))
    if cached is not None:
        return cached
    if bool(load_config("runtime")["download"]["aws_first"]):
        try:
            found = aws_object(data_uri, file_name)
            if found is not None:
                url, etag = found
                return _download(
                    product,
                    file_name,
                    url,
                    None,
                    url,
                    check=lambda b: _etag_ok(b, etag),
                    mirror_of=mast_url,
                    patient=False,
                )
        except (EndpointError, ET.ParseError, ValueError) as error:
            _LOG.warning("AWS copy of %s failed (%s); using MAST", file_name, error)
    return _paced_mast(lambda: _download(product, file_name, base, {"uri": data_uri}, mast_url))


def fetch_script_file(product: str, url: str) -> FileProvenance:
    """Return a cached light curve named on a bulk-script line, downloading it if needed.

    ``url`` is the line's URL, verbatim (``golge.data.bulk_index``). As in
    ``fetch_mast_file``: with ``aws_first`` the file comes from the AWS Open
    Data copy, found by listing the directory of the URL's MAST data URI and
    checked against the listing's ETag; a missing key, an HTTP error or a
    failed check falls back to the script's own URL at MAST, paced. Safe to
    call from several threads.
    """
    file_name = url.rsplit("/", 1)[-1]
    cached = _cached(cache_path(product, file_name))
    if cached is not None:
        return cached
    if bool(load_config("runtime")["download"]["aws_first"]):
        try:
            found = aws_object(data_uri(url), file_name)
            if found is not None:
                aws_url, etag = found
                return _download(
                    product,
                    file_name,
                    aws_url,
                    None,
                    aws_url,
                    check=lambda b: _etag_ok(b, etag),
                    mirror_of=url,
                    patient=False,
                )
        except (EndpointError, ET.ParseError, ValueError) as error:
            _LOG.warning("AWS copy of %s failed (%s); using MAST", file_name, error)
    return _paced_mast(lambda: _download(product, file_name, url, None, url))


def fetch_url(product: str, url: str) -> FileProvenance:
    """Return a cached file, downloading it from a URL taken from an official listing."""
    return _download(product, url.rsplit("/", 1)[-1], url, None, url)
