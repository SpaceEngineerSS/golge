"""Synchronisation of known-object tables to local Parquet files.

Each table is written to ``<data dir>/known/<name>.parquet`` with a sidecar
``<name>.provenance.json`` recording the source URL, retrieval time and row
count.
"""

import io
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from golge.catalog.hawthorn import candidate_table, read_source_tables
from golge.config import load_config
from golge.endpoints import endpoint
from golge.net import get
from golge.paths import data_dir

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SyncResult:
    """One synchronised table."""

    name: str
    path: Path
    rows: int
    retrieved_utc: datetime
    source_url: str


def known_dir() -> Path:
    """Return the directory holding the synchronised tables."""
    return data_dir() / "known"


def _fetch(url: str, params: dict[str, str] | None = None) -> bytes:
    http = load_config("runtime")["http"]
    return get(
        url,
        timeout_s=float(http["timeout_s"]),
        params=params,
        attempts=int(http["attempts"]),
        retry_pause_s=float(http["retry_pause_s"]),
    )


def _as_strings(frame: pd.DataFrame) -> pd.DataFrame:
    # Mixed-type text columns from CSV cannot be written to Parquet as is.
    out = frame.copy()
    for column in out.columns:
        if out[column].dtype == object:
            out[column] = out[column].astype("string")
    return out


def write_table(frame: pd.DataFrame, name: str, source_url: str, retrieved: datetime) -> SyncResult:
    """Write one table and its provenance sidecar into the known-object directory."""
    directory = known_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.parquet"
    _as_strings(frame).to_parquet(path, index=False)
    sidecar = {
        "name": name,
        "rows": len(frame),
        "source_url": source_url,
        "retrieved_utc": retrieved.isoformat(timespec="seconds"),
    }
    (directory / f"{name}.provenance.json").write_text(
        json.dumps(sidecar, indent=2), encoding="utf-8"
    )
    _LOG.info("Wrote %s: %d rows from %s", path, len(frame), source_url)
    return SyncResult(name, path, len(frame), retrieved, source_url)


def read_table(name: str) -> pd.DataFrame:
    """Read a synchronised table.

    Raises
    ------
    FileNotFoundError
        If the table has not been synchronised; run ``golge sync-known``.
    """
    path = known_dir() / f"{name}.parquet"
    if not path.is_file():
        msg = f"{path} does not exist; run `golge sync-known`"
        raise FileNotFoundError(msg)
    return pd.read_parquet(path)


def _csv(service: str, key: str, name: str) -> SyncResult:
    url = endpoint(service, key)
    retrieved = datetime.now(UTC)
    frame = pd.read_csv(io.BytesIO(_fetch(url)), low_memory=False)
    return write_table(frame, name, url, retrieved)


def sync_exofop_toi() -> SyncResult:
    """Synchronise the ExoFOP-TESS TOI table."""
    return _csv("exofop", "toi_csv", "exofop_toi")


def sync_exofop_ctoi() -> SyncResult:
    """Synchronise the ExoFOP-TESS CTOI table."""
    return _csv("exofop", "ctoi_csv", "exofop_ctoi")


def sync_tess_ebs() -> SyncResult:
    """Synchronise the TESS eclipsing binary catalog (Prša et al. 2022)."""
    return _csv("tess_ebs", "catalog_csv", "tess_ebs")


def _sync_exoplanet_archive(table: str) -> SyncResult:
    base = endpoint("nasa_exoplanet_archive", "tap_sync")
    # The table name is one of the module's own constants, never user input.
    params = {"query": f"select * from {table}", "format": "csv"}  # noqa: S608
    retrieved = datetime.now(UTC)
    body = _fetch(base, params)
    frame = pd.read_csv(io.BytesIO(body), low_memory=False)
    source = f"{base}?query=select+*+from+{table}&format=csv"
    return write_table(frame, f"nea_{table}", source, retrieved)


def sync_pscomppars() -> SyncResult:
    """Synchronise the NASA Exoplanet Archive ``pscomppars`` table."""
    return _sync_exoplanet_archive("pscomppars")


def sync_nea_toi() -> SyncResult:
    """Synchronise the NASA Exoplanet Archive ``toi`` table."""
    return _sync_exoplanet_archive("toi")


def sync_hawthorn() -> SyncResult:
    """Synchronise the Hawthorn et al. (2024) duotransit candidate table."""
    url = endpoint("hawthorn2024", "arxiv_source")
    retrieved = datetime.now(UTC)
    frame = candidate_table(read_source_tables(_fetch(url)))
    frame["source"] = "arXiv:2310.17268v2 LaTeX source, tables 1, 4 and 5"
    return write_table(frame, "hawthorn2024", url, retrieved)


def crosscheck_hawthorn(
    hawthorn: pd.DataFrame, toi: pd.DataFrame, ctoi: pd.DataFrame
) -> pd.DataFrame:
    """Compare each Hawthorn candidate's TOI/CTOI label with the current ExoFOP tables.

    Parameters
    ----------
    hawthorn
        Output of :func:`sync_hawthorn`.
    toi, ctoi
        ExoFOP TOI and CTOI tables.

    Returns
    -------
    pandas.DataFrame
        One row per candidate with the paper's label, the TOIs and CTOIs now
        listed for the TIC, and ``status``: ``"match"``, ``"mismatch"`` (the
        paper's label is not supported by the current tables) or
        ``"listed_since_paper"`` (no label in the paper, listed now).
    """
    tois: dict[int, list[str]] = {}
    for tic, number in zip(toi["TIC ID"], toi["TOI"], strict=True):
        tois.setdefault(int(tic), []).append(str(number))
    ctois: dict[int, list[str]] = {}
    for tic, number in zip(ctoi["TIC ID"], ctoi["CTOI"], strict=True):
        ctois.setdefault(int(tic), []).append(str(number))

    records = []
    rows = zip(
        hawthorn["hawthorn_id"].astype(int).tolist(),
        hawthorn["tic_id"].astype(int).tolist(),
        hawthorn["paper_toi_ctoi"].tolist(),
        strict=True,
    )
    for hawthorn_id, tic, paper_label in rows:
        label = paper_label if isinstance(paper_label, str) else None
        now_toi = tois.get(tic, [])
        now_ctoi = ctois.get(tic, [])
        if label is None:
            status = "listed_since_paper" if (now_toi or now_ctoi) else "match"
        elif label.upper().startswith("TOI-"):
            prefix = label[4:]
            status = "match" if any(t.split(".")[0] == prefix for t in now_toi) else "mismatch"
        elif label.upper() == "CTOI":
            status = "match" if now_ctoi else "mismatch"
        else:
            status = "mismatch"
        records.append(
            {
                "hawthorn_id": hawthorn_id,
                "tic_id": tic,
                "paper_label": label,
                "exofop_tois": ";".join(now_toi),
                "exofop_ctois": ";".join(now_ctoi),
                "status": status,
            }
        )
    return pd.DataFrame.from_records(records)


SYNCS: dict[str, Callable[[], SyncResult]] = {
    "exofop_toi": sync_exofop_toi,
    "exofop_ctoi": sync_exofop_ctoi,
    "nea_pscomppars": sync_pscomppars,
    "nea_toi": sync_nea_toi,
    "tess_ebs": sync_tess_ebs,
    "hawthorn2024": sync_hawthorn,
}


def sync_all() -> list[SyncResult]:
    """Synchronise every known-object table, then the Hawthorn cross-check."""
    results = [sync() for sync in SYNCS.values()]
    check = crosscheck_hawthorn(
        read_table("hawthorn2024"), read_table("exofop_toi"), read_table("exofop_ctoi")
    )
    retrieved = datetime.now(UTC)
    results.append(
        write_table(
            check, "hawthorn2024_crosscheck", "derived: hawthorn2024 x exofop_toi/ctoi", retrieved
        )
    )
    return results
