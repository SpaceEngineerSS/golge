"""On-disk cache of downloaded MAST files with provenance sidecars."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from golge.config import load_config
from golge.data.readers import FileProvenance
from golge.endpoints import endpoint
from golge.net import RetryPolicy, get
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)


def cache_path(product: str, file_name: str) -> Path:
    """Return the cache location of one MAST file."""
    return data_dir() / "cache" / "mast" / product.lower() / file_name


def fetch_mast_file(product: str, data_uri: str, file_name: str) -> FileProvenance:
    """Return a cached MAST file, downloading it first if it is not cached.

    Parameters
    ----------
    product
        Product name, used for the cache subdirectory.
    data_uri
        MAST data URI, for example ``mast:HLSP/qlp/...``.
    file_name
        File name to store under.

    Returns
    -------
    FileProvenance
        Path, source URL, content hash and the time of the original download.
    """
    path = cache_path(product, file_name)
    sidecar = path.with_name(path.name + ".provenance.json")
    if path.is_file() and sidecar.is_file():
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        return FileProvenance(
            path=path,
            source_url=record["source_url"],
            sha256=record["sha256"],
            retrieved_utc=datetime.fromisoformat(record["retrieved_utc"]),
        )
    http = load_config("runtime")["http"]
    base = endpoint("mast", "download")
    retrieved = datetime.now(UTC).replace(microsecond=0)
    body = get(
        base,
        params={"uri": data_uri},
        timeout_s=float(http["timeout_s"]),
        retry=RetryPolicy.from_config(http),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    provenance = FileProvenance(
        path=path,
        source_url=f"{base}?uri={data_uri}",
        sha256=hashlib.sha256(body).hexdigest(),
        retrieved_utc=retrieved,
    )
    sidecar.write_text(
        json.dumps(
            {
                "source_url": provenance.source_url,
                "sha256": provenance.sha256,
                "retrieved_utc": retrieved.isoformat(),
                "size_bytes": len(body),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    _LOG.debug("Cached %s (%d bytes)", path, len(body))
    return provenance
