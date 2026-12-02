"""Short-cadence targets per sector, from the official TESS target lists.

The TESS Science Office publishes, per sector, the list of two-minute targets
and the list of 20-second targets (``configs/endpoints.toml``,
``[tess_target_lists]``; the page says: "The two-minute and 20-second target
lists for all sectors observed or planned are given below"). A star is
FFI-only when it is in none of them, observed or planned (the definition of
``configs/selection.toml [ffi_only]`` since 2026-12-02). The lists are a few
hundred kilobytes each, so all of them are downloaded once and searched
locally, instead of one MAST query per star.

The list URLs are the links of the page, resolved against the page's own
address; none is constructed. Each list is a CSV with comment lines and the
header ``TICID,Camera,CCD,Tmag,RA,Dec``.
"""

import io
import json
import logging
import re
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd

from golge.config import load_config
from golge.net import RetryPolicy, get
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)

_HREF = re.compile(r'href="(?P<url>[^"]+)"')
# Exposure time in seconds of each list kind, as in the FFI-only rule
# (configs/selection.toml [ffi_only] short_cadence_exptimes_s).
KINDS = {"two_min": 120.0, "twenty_s": 20.0}


class TargetListError(RuntimeError):
    """A target list or its page does not have the documented form."""


def list_links(html: str, page_url: str, name_pattern: str) -> dict[int, str]:
    """Return sector -> list URL for the page links that match a name.

    ``name_pattern`` is matched against the end of each link and names the
    sector in its ``sector`` group. Relative links are resolved against
    ``page_url``.

    Raises
    ------
    TargetListError
        If two different links name the same sector.
    """
    name = re.compile(name_pattern)
    links: dict[int, str] = {}
    for found in _HREF.finditer(html):
        match = name.search(found.group("url"))
        if match is None:
            continue
        sector, url = int(match.group("sector")), urljoin(page_url, found.group("url"))
        if links.setdefault(sector, url) != url:
            msg = f"two lists for sector {sector}: {links[sector]} and {url}"
            raise TargetListError(msg)
    return links


def parse_list(text: str) -> list[int]:
    """Return the TIC IDs of one target list.

    Raises
    ------
    TargetListError
        If the first column of the table is not ``TICID``.
    """
    frame = pd.read_csv(io.StringIO(text), comment="#", skipinitialspace=True)
    if frame.columns[0].strip() != "TICID":
        msg = f"target list header is {list(frame.columns)}, not TICID first"
        raise TargetListError(msg)
    return [int(t) for t in frame.iloc[:, 0]]


def table_path() -> Path:
    """Return the local table of every short-cadence target by sector."""
    return data_dir() / "catalogs" / "tess_target_lists" / "short_cadence_targets.parquet"


def sync(workers: int = 4) -> dict[str, object]:
    """Download every list linked on the page and write the local table.

    The table has one row per (TIC, sector, exposure time). Its record (the
    page, the sectors of each kind, the date) is written beside it and
    returned.
    """
    table = load_config("endpoints")["tess_target_lists"]
    http = load_config("runtime")["http"]
    timeout, retry = float(http["timeout_s"]), RetryPolicy.from_config(http)
    page_url = str(table["page"])
    html = get(page_url, timeout_s=timeout, retry=retry).decode("utf-8", errors="replace")
    rows: list[pd.DataFrame] = []
    record: dict[str, object] = {
        "page": page_url,
        "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    for kind, exptime in KINDS.items():
        links = list_links(html, page_url, str(table[f"{kind}_name"]))
        if not links:
            msg = f"no {kind} target list linked on {page_url}"
            raise TargetListError(msg)
        sectors = sorted(links)
        urls = [links[s] for s in sectors]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            bodies = list(pool.map(lambda u: get(u, timeout_s=timeout, retry=retry), urls))
        for sector, body in zip(sectors, bodies, strict=True):
            tics = parse_list(body.decode("utf-8", errors="replace"))
            rows.append(pd.DataFrame({"tic_id": tics, "sector": sector, "exptime_s": exptime}))
        record[f"{kind}_sectors"] = sectors
        record[f"{kind}_urls"] = {str(s): links[s] for s in sectors}
        _LOG.info("%s target lists: %d sectors", kind, len(sectors))
    frame = pd.concat(rows, ignore_index=True).astype(
        {"tic_id": "int64", "sector": "int16", "exptime_s": "float32"}
    )
    path = table_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    record["rows"] = len(frame)
    path.with_suffix(".json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def listed_sectors() -> dict[float, list[int]]:
    """Return, per exposure time, the sectors whose list is in the local table."""
    record = json.loads(table_path().with_suffix(".json").read_text(encoding="utf-8"))
    return {exptime: [int(s) for s in record[f"{kind}_sectors"]] for kind, exptime in KINDS.items()}


def short_cadence_sectors(
    tic_ids: Iterable[int], exptimes_s: Iterable[float]
) -> dict[int, list[int]]:
    """Return, per star, the sorted sectors in which it is a short-cadence target.

    A star in no list maps to an empty list: FFI-only as far as the lists go.
    """
    wanted = sorted({int(t) for t in tic_ids})
    if not table_path().is_file():
        msg = f"no target-list table at {table_path()}: run golge target-lists-sync"
        raise TargetListError(msg)
    frame = pd.read_parquet(table_path(), filters=[("tic_id", "in", wanted)])
    times = {round(float(x)) for x in exptimes_s}
    frame = frame[frame["exptime_s"].round().astype(int).isin(times)]
    out: dict[int, list[int]] = {tic: [] for tic in wanted}
    for tic, sector in zip(frame["tic_id"].tolist(), frame["sector"].tolist(), strict=True):
        out[int(tic)].append(int(sector))
    return {tic: sorted(set(sectors)) for tic, sectors in out.items()}
