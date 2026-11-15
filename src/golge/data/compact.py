"""Compact arrays of QLP light-curve files (ADR 0006, streaming).

A CCD-sector's raw QLP FITS files are reduced to the columns the pipeline
reads, kept in their file dtypes (TIME float64, fluxes float32, integers
int32), so nothing is rounded: a segment built from the compact arrays equals
the one built from the FITS file, value for value
(``tests/unit/test_compact.py``). The raw files can then be evicted; their
manifest entries say where to fetch them again.

One CCD-sector is two parquet files under ``<data>/compact/qlp/``:
``s<sector>_c<camera>_<ccd>_cadences.parquet`` (one row per cadence, with the
file name) and ``..._files.parquet`` (one row per file: header keys, the flux
error column used, provenance).
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from astropy.io import fits

from golge.config import load_config
from golge.data.readers import FileProvenance, qlp_segment
from golge.data.schema import Segment

HEADER_KEYS = ("TICID", "SECTOR", "CAMERA", "CCD")


def qlp_columns() -> list[str]:
    """Return the QLP table columns the pipeline reads (configs/products.toml [qlp])."""
    cfg = load_config("products")["qlp"]
    names = ["TIME", "CADENCENO", cfg["flux_column"], *cfg["flux_err_columns"], "QUALITY"]
    names += [cfg[k] for k in ("orbit_column", "background_column") if cfg.get(k)]
    return list(dict.fromkeys(names))


class _Names:
    def __init__(self, names: Sequence[str]) -> None:
        self.names = list(names)


class Columns:
    """One file's table columns, read like a FITS table.

    Supports ``data[name]`` and ``data.columns.names``, which is all the
    readers use.
    """

    def __init__(self, arrays: Mapping[str, np.ndarray]) -> None:
        self._arrays = dict(arrays)
        self.columns = _Names(list(self._arrays))

    def __getitem__(self, name: str) -> np.ndarray:
        """Return one column."""
        return self._arrays[name]


def extract(provenance: FileProvenance) -> tuple[pa.Table, dict[str, Any]]:
    """Return one QLP file's cadence table and its file row."""
    cfg = load_config("products")["qlp"]
    wanted = qlp_columns()
    with fits.open(provenance.path, memmap=False) as hdul:
        data = hdul[1].data
        present = [c for c in wanted if c in data.columns.names]
        arrays = {c: np.asarray(data[c]).astype(data[c].dtype.newbyteorder("=")) for c in present}
        row: dict[str, Any] = {k: int(hdul[0].header[k]) for k in HEADER_KEYS}
        row["cadence_key_value"] = float(hdul[1].header[cfg["cadence_key"]])
    n = len(arrays["TIME"])
    table = pa.table(
        {"file_name": pa.array([provenance.path.name] * n, type=pa.string()), **arrays}
    )
    row.update(
        {
            "file_name": provenance.path.name,
            "columns": ",".join(present),
            "n_cadences": n,
            "source_url": provenance.source_url,
            "sha256": provenance.sha256,
            "retrieved_utc": provenance.retrieved_utc.isoformat(),
        }
    )
    return table, row


def write_ccd_sector(
    key: tuple[int, int, int], provenances: Iterable[FileProvenance], directory: Path
) -> tuple[Path, Path]:
    """Extract every file of one CCD-sector and write its two compact tables."""
    tables, rows = [], []
    for provenance in provenances:
        table, row = extract(provenance)
        tables.append(table)
        rows.append(row)
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"s{key[0]:04d}_c{key[1]}_{key[2]}"
    cadences = directory / f"{stem}_cadences.parquet"
    files = directory / f"{stem}_files.parquet"
    merged = pa.concat_tables(tables, promote_options="default") if tables else pa.table({})
    partial = cadences.with_name(cadences.name + ".partial")
    pq.write_table(merged, partial, compression="zstd")
    partial.replace(cadences)
    pd.DataFrame(rows).to_parquet(files, index=False)
    return cadences, files


@dataclass(frozen=True)
class CompactFile:
    """One file's columns and headers, as read back from a compact CCD-sector."""

    provenance: FileProvenance
    header: dict[str, int]
    table_header: dict[str, float]
    data: Columns

    def segment(self) -> Segment:
        """Return the segment ``golge.data.readers.read_qlp`` gives for the original file."""
        return qlp_segment(self.provenance, self.header, self.data, self.table_header)


def read_ccd_sector(cadences: Path, files: Path) -> Iterator[CompactFile]:
    """Yield the files of one compact CCD-sector in their stored order."""
    cfg = load_config("products")["qlp"]
    rows = pd.read_parquet(files)
    table = pq.read_table(cadences)
    names = table.column("file_name").to_numpy().astype(str)
    for row in rows.itertuples(index=False):
        take = np.flatnonzero(names == row.file_name)
        columns = str(row.columns).split(",")
        arrays = {c: table.column(c).take(pa.array(take)).to_numpy() for c in columns}
        yield CompactFile(
            provenance=FileProvenance(
                Path(str(row.file_name)),
                str(row.source_url),
                str(row.sha256),
                datetime.fromisoformat(str(row.retrieved_utc)),
            ),
            header={k: int(getattr(row, k)) for k in HEADER_KEYS},
            table_header={cfg["cadence_key"]: float(str(row.cadence_key_value))},
            data=Columns(arrays),
        )
