"""Per-sector indexes of QLP and TESS-SPOC light curves, from the official bulk scripts.

Each product's MAST page links one bulk download script per sector
(``configs/endpoints.toml``, ``[qlp_bulk]`` and ``[tess_spoc_bulk]``). A script
holds one ``curl`` line per light curve, with the file's archive URL. Instead
of three MAST queries per star, a sector's script is downloaded once and
turned into a local index: TIC, file name and URL of every light curve of the
sector. A star's files, and so its sectors, are the index rows that name its
TIC.

Nothing is constructed: the script URLs are the links of the product page,
and each light-curve URL is the one written on its ``curl`` line. The TIC is
read from the file name on that line.
"""

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from golge.config import load_config
from golge.data.tglc_lists import RangeReader, content_length, http_range_reader
from golge.net import get, network_backoff
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)

# Product name -> its table in configs/endpoints.toml.
TABLES = {"QLP": "qlp_bulk", "TESS-SPOC": "tess_spoc_bulk"}

_HREF = re.compile(r'href="(?P<url>https://[^"]+)"')
_CURL = re.compile(r"--output '(?P<path>[^']+)' '(?P<url>https://[^']+)'\s*$")

INDEX_SCHEMA = pa.schema([("tic_id", pa.int64()), ("file_name", pa.string()), ("url", pa.string())])


class BulkScriptError(RuntimeError):
    """A bulk script or its page does not have the documented form."""


def script_links(html: str, name_pattern: str) -> dict[int, str]:
    """Return sector -> script URL for the links of a product page that match a name.

    ``name_pattern`` is matched against the end of each linked URL and names
    the sector in its ``sector`` group. The URLs are returned as written in
    the page.

    Raises
    ------
    BulkScriptError
        If two different links name the same sector.
    """
    name = re.compile(name_pattern)
    links: dict[int, str] = {}
    for found in _HREF.finditer(html):
        url = found.group("url")
        match = name.search(url)
        if match is None:
            continue
        sector = int(match.group("sector"))
        if links.setdefault(sector, url) != url:
            msg = f"two scripts for sector {sector}: {links[sector]} and {url}"
            raise BulkScriptError(msg)
    return links


def parse_script(lines: Iterable[str], file_pattern: str) -> Iterator[tuple[int, str, str]]:
    """Yield (TIC, file name, URL) for every ``curl`` line of a bulk script.

    ``file_pattern`` is matched against the file name of the line's output
    path and names the TIC in its ``tic`` group. Lines that are not ``curl``
    lines (the shebang, blank lines) are skipped.

    Raises
    ------
    BulkScriptError
        If a ``curl`` line has another form, or its URL does not end in the
        file name of its output path.
    """
    file_name = re.compile(file_pattern)
    for line in lines:
        text = line.strip()
        if not text.startswith("curl "):
            continue
        match = _CURL.search(text)
        name = None if match is None else match.group("path").rsplit("/", 1)[-1]
        tic = None if name is None else file_name.search(name)
        if match is None or name is None or tic is None or not match.group("url").endswith(name):
            msg = f"unexpected line in a bulk script: {text[:200]}"
            raise BulkScriptError(msg)
        yield int(tic.group("tic")), name, match.group("url")


def data_uri(url: str) -> str:
    """Return the MAST data URI carried in a script URL's ``uri`` parameter.

    Raises
    ------
    BulkScriptError
        If the URL has no single ``uri`` parameter.
    """
    values = parse_qs(urlsplit(url).query).get("uri", [])
    if len(values) != 1:
        msg = f"no MAST data URI in {url}"
        raise BulkScriptError(msg)
    return values[0]


def index_dir() -> Path:
    """Return the directory of the local indexes."""
    return data_dir() / "catalogs" / "bulk_index"


def index_path(product: str, sector: int) -> Path:
    """Return the index file of one product and sector."""
    return index_dir() / TABLES[product] / f"s{sector:04d}.parquet"


def page_links(product: str) -> dict[int, str]:
    """Return sector -> script URL from the product's page, fetched now."""
    table = load_config("endpoints")[TABLES[product]]
    http = load_config("runtime")["http"]
    html = get(
        str(table["doc"]), timeout_s=float(http["timeout_s"]), backoff=network_backoff()
    ).decode("utf-8", errors="replace")
    links = script_links(html, str(table["script_name"]))
    if not links:
        msg = f"no bulk script linked on {table['doc']}"
        raise BulkScriptError(msg)
    return links


def download_ranges(url: str, target: Path, *, read: RangeReader, size: int, parts: int) -> None:
    """Download a file in ``parts`` parallel byte ranges into ``target``."""
    step = max(1, -(-size // max(1, parts)))
    spans = [(start, min(start + step, size)) for start in range(0, size, step)]
    target.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1, parts)) as pool, target.open("wb") as out:
        for (start, end), body in zip(
            spans, pool.map(lambda span: read(url, span[0], span[1]), spans), strict=True
        ):
            if len(body) != end - start:
                msg = f"{url}: bytes {start}-{end} came back as {len(body)} bytes"
                raise BulkScriptError(msg)
            out.write(body)


def build_index(product: str, sector: int, url: str) -> dict[str, object]:
    """Download one sector's script and write its index; return the index's record.

    A sector whose index exists is left as it is (its record is returned).
    The script itself is not kept: the record holds its URL, size and sha256.
    The size request and every byte range retry transient failures with the
    configured backoff (``golge.net.network_backoff``), logged.
    """
    path = index_path(product, sector)
    sidecar = path.with_suffix(".json")
    if path.is_file() and sidecar.is_file():
        return dict(json.loads(sidecar.read_text(encoding="utf-8")))
    table = load_config("endpoints")[TABLES[product]]
    http = load_config("runtime")["http"]
    timeout = float(http["timeout_s"])
    size = content_length(url, timeout)
    script = path.with_suffix(".sh.partial")
    download_ranges(
        url,
        script,
        read=http_range_reader(timeout, network_backoff()),
        size=size,
        parts=int(load_config("runtime")["download"]["script_connections"]),
    )
    digest = hashlib.sha256()
    with script.open("rb") as raw:
        for block in iter(lambda: raw.read(1 << 20), b""):
            digest.update(block)
    with script.open(encoding="utf-8") as text:
        rows = list(parse_script(text, str(table["file_tic"])))
    frame = pd.DataFrame(rows, columns=["tic_id", "file_name", "url"]).sort_values(
        ["tic_id", "file_name"], kind="stable"
    )
    partial = path.with_suffix(".parquet.partial")
    pq.write_table(
        pa.Table.from_pandas(frame, schema=INDEX_SCHEMA, preserve_index=False),
        partial,
        compression="zstd",
    )
    partial.replace(path)
    record: dict[str, object] = {
        "product": product,
        "sector": sector,
        "script_url": url,
        "script_bytes": size,
        "script_sha256": digest.hexdigest(),
        "light_curves": len(frame),
        "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    sidecar.write_text(json.dumps(record, indent=2), encoding="utf-8")
    script.unlink()
    _LOG.info("%s sector %d: %d light curves indexed", product, sector, len(frame))
    return record


def indexed_sectors(product: str) -> list[int]:
    """Return the sectors that have a local index of a product."""
    folder = index_dir() / TABLES[product]
    return sorted(int(p.stem[1:]) for p in folder.glob("s*.parquet")) if folder.is_dir() else []


def lookup(product: str, sectors: Iterable[int], tic_ids: Iterable[int]) -> pd.DataFrame:
    """Return the index rows of some stars in some sectors: their light-curve files.

    Columns: ``tic_id``, ``sector``, ``product``, ``file_name``, ``url``.

    Raises
    ------
    FileNotFoundError
        If a sector has no index: a missing index must not read as "no file".
    """
    wanted = sorted({int(t) for t in tic_ids})
    frames = []
    for sector in sorted({int(s) for s in sectors}):
        path = index_path(product, sector)
        if not path.is_file():
            msg = f"no {product} index of sector {sector} ({path})"
            raise FileNotFoundError(msg)
        rows = pq.read_table(path, filters=[("tic_id", "in", wanted)]).to_pandas()
        frames.append(rows.assign(sector=sector, product=product))
    columns = ["tic_id", "sector", "product", "file_name", "url"]
    if not frames:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(pd.concat(frames, ignore_index=True)[columns])


def files_of(found: pd.DataFrame) -> Mapping[int, list[tuple[str, str]]]:
    """Group looked-up rows into (product, URL) lists by TIC, in sector order."""
    out: dict[int, list[tuple[str, str]]] = {}
    ordered = found.sort_values(["tic_id", "sector", "product"])
    for tic, product, url in zip(
        ordered["tic_id"].tolist(),
        ordered["product"].tolist(),
        ordered["url"].tolist(),
        strict=True,
    ):
        out.setdefault(int(tic), []).append((str(product), str(url)))
    return out
