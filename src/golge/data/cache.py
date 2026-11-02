"""On-disk cache of downloaded light-curve files with provenance sidecars."""

import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from golge.config import load_config
from golge.data.readers import FileProvenance
from golge.endpoints import endpoint
from golge.net import RetryPolicy, get
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)


def cache_path(product: str, file_name: str) -> Path:
    """Return the cache location of one file."""
    return data_dir() / "cache" / "mast" / product.lower() / file_name


def _cached(path: Path) -> FileProvenance | None:
    sidecar = path.with_name(path.name + ".provenance.json")
    if not (path.is_file() and sidecar.is_file()):
        return None
    record = json.loads(sidecar.read_text(encoding="utf-8"))
    return FileProvenance(
        path=path,
        source_url=record["source_url"],
        sha256=record["sha256"],
        retrieved_utc=datetime.fromisoformat(record["retrieved_utc"]),
    )


def _download(
    product: str,
    file_name: str,
    url: str,
    params: Mapping[str, str] | None,
    source_url: str,
) -> FileProvenance:
    path = cache_path(product, file_name)
    cached = _cached(path)
    if cached is not None:
        return cached
    http = load_config("runtime")["http"]
    retrieved = datetime.now(UTC).replace(microsecond=0)
    body = get(
        url, params=params, timeout_s=float(http["timeout_s"]), retry=RetryPolicy.from_config(http)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    provenance = FileProvenance(
        path=path,
        source_url=source_url,
        sha256=hashlib.sha256(body).hexdigest(),
        retrieved_utc=retrieved,
    )
    record = {
        "source_url": source_url,
        "sha256": provenance.sha256,
        "retrieved_utc": retrieved.isoformat(),
        "size_bytes": len(body),
    }
    path.with_name(path.name + ".provenance.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )
    _LOG.debug("Cached %s (%d bytes)", path, len(body))
    return provenance


def fetch_mast_file(product: str, data_uri: str, file_name: str) -> FileProvenance:
    """Return a cached MAST file, downloading it by data URI if needed."""
    base = endpoint("mast", "download")
    return _download(product, file_name, base, {"uri": data_uri}, f"{base}?uri={data_uri}")


def fetch_url(product: str, url: str) -> FileProvenance:
    """Return a cached file, downloading it from a URL taken from an official listing."""
    return _download(product, url.rsplit("/", 1)[-1], url, None, url)
