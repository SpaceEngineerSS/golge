"""Duotransit candidate tables of Hawthorn et al. (2024, MNRAS 528, 1841).

The tables are parsed from the paper's arXiv LaTeX source (arXiv:2310.17268v2),
because the journal supplementary material was not reachable (ADR 0001,
configs/endpoints.toml). Only the three appendix tables that the paper's
``appendix.tex`` includes are read: host properties (``table_1.tex``), transit
events (``table_4.tex``) and candidate properties (``table_5.tex``).
"""

import io
import re
import tarfile
from dataclasses import dataclass

import pandas as pd

TABLE_FILES = {
    "hosts": "3.Results/table_1.tex",
    "events": "3.Results/table_4.tex",
    "properties": "3.Results/table_5.tex",
}

_ROW = re.compile(r"^\s*(\d+)\s*&(.*)$")
_HREF = re.compile(r"\\href\{[^}]*\}\{(\d+)\}")
_PM = re.compile(r"^\$?\s*([-+]?[\d.]+)\s*\\pm\s*([\d.]+)\s*\$?$")
_ASYM = re.compile(r"^\$?\s*([-+]?[\d.]+)\s*\^\{\+([\d.]+)\}\s*_\{-([\d.]+)\}\s*\$?$")
_VALUE_SECTOR = re.compile(r"^([-+]?[\d.]+)\s*\[(\d+)\]$")


@dataclass(frozen=True, slots=True)
class Measurement:
    """A tabulated value with its upper and lower uncertainty (equal if symmetric)."""

    value: float
    err_plus: float | None
    err_minus: float | None


def parse_measurement(text: str) -> Measurement | None:
    r"""Parse ``v``, ``$ v \pm e $`` or ``$ v^{+a}_{-b} $``; ``--`` gives None.

    Raises
    ------
    ValueError
        If the text matches none of the formats.
    """
    cleaned = " ".join(text.split())
    if cleaned in {"--", "---", ""}:
        return None
    if (match := _PM.match(cleaned)) is not None:
        err = float(match.group(2))
        return Measurement(float(match.group(1)), err, err)
    if (match := _ASYM.match(cleaned)) is not None:
        return Measurement(float(match.group(1)), float(match.group(2)), float(match.group(3)))
    try:
        return Measurement(float(cleaned.strip("$ ")), None, None)
    except ValueError as exc:
        msg = f"unrecognised table value: {text!r}"
        raise ValueError(msg) from exc


def _value_sector(text: str) -> tuple[float, int]:
    match = _VALUE_SECTOR.match(" ".join(text.split()))
    if match is None:
        msg = f"expected 'value [sector]', got {text!r}"
        raise ValueError(msg)
    return float(match.group(1)), int(match.group(2))


def table_rows(tex: str) -> list[list[str]]:
    """Return the data rows of a LaTeX longtable as lists of cell strings."""
    rows = []
    for line in tex.splitlines():
        match = _ROW.match(line)
        if match is None:
            continue
        body = match.group(2).split(r"\\")[0]
        rows.append([match.group(1), *(cell.strip() for cell in body.split("&"))])
    return rows


def _tic(cell: str) -> int:
    match = _HREF.search(cell)
    return int(match.group(1)) if match else int(cell)


def _measured(prefix: str, measurement: Measurement | None) -> dict[str, float | None]:
    if measurement is None:
        return {prefix: None, f"{prefix}_err_plus": None, f"{prefix}_err_minus": None}
    return {
        prefix: measurement.value,
        f"{prefix}_err_plus": measurement.err_plus,
        f"{prefix}_err_minus": measurement.err_minus,
    }


def parse_hosts(tex: str) -> pd.DataFrame:
    """Parse ``table_1.tex``: host star properties."""
    records = []
    for cells in table_rows(tex):
        label = cells[2].strip()
        records.append(
            {
                "hawthorn_id": int(cells[0]),
                "tic_id": _tic(cells[1]),
                "paper_toi_ctoi": None if label in {"--", ""} else label,
                "ra_deg": float(cells[3]),
                "dec_deg": float(cells[4]),
                "tmag": float(cells[5]),
                "radius_rsun": float(cells[6]),
                "teff_k": float(cells[7]),
                **_measured("distance_pc", parse_measurement(cells[8])),
                "n_sectors": int(cells[9]),
            }
        )
    return pd.DataFrame.from_records(records)


def parse_events(tex: str) -> pd.DataFrame:
    """Parse ``table_4.tex``: the two transit events of each candidate."""
    records = []
    for cells in table_rows(tex):
        tc1, sector1 = _value_sector(cells[2])
        tc2, sector2 = _value_sector(cells[3])
        depths = [_value_sector(part) for part in cells[4].split(",")]
        records.append(
            {
                "hawthorn_id": int(cells[0]),
                "tic_id": _tic(cells[1]),
                "tc1_btjd": tc1,
                "sector1": sector1,
                "tc2_btjd": tc2,
                "sector2": sector2,
                "depth1_ppt": depths[0][0],
                "depth2_ppt": depths[1][0],
                "duration_hours": float(cells[5]),
            }
        )
    return pd.DataFrame.from_records(records)


def parse_properties(tex: str) -> pd.DataFrame:
    """Parse ``table_5.tex``: radius, period range and most probable alias."""
    records = []
    for cells in table_rows(tex):
        p_min, p_max = (float(part) for part in cells[3].split(","))
        records.append(
            {
                "hawthorn_id": int(cells[0]),
                "tic_id": _tic(cells[1]),
                **_measured("radius_rearth", parse_measurement(cells[2])),
                "period_min_days": p_min,
                "period_max_days": p_max,
                "n_alias": int(cells[4]),
                **_measured("period_marg_days", parse_measurement(cells[5])),
                **_measured("impact_parameter", parse_measurement(cells[6])),
            }
        )
    return pd.DataFrame.from_records(records)


def read_source_tables(archive: bytes) -> dict[str, str]:
    """Return the LaTeX text of the three appendix tables from the source archive.

    Only the named members are read, into memory; nothing is extracted to disk.

    Raises
    ------
    KeyError
        If a table file is missing from the archive.
    """
    texts = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for key, member_name in TABLE_FILES.items():
            member = tar.getmember(member_name)
            handle = tar.extractfile(member)
            if handle is None:
                msg = f"{member_name} is not a regular file in the archive"
                raise KeyError(msg)
            texts[key] = handle.read().decode("utf-8")
    return texts


def candidate_table(texts: dict[str, str]) -> pd.DataFrame:
    """Join the three tables into one row per candidate.

    Raises
    ------
    ValueError
        If the tables disagree on candidate IDs or TIC IDs.
    """
    hosts = parse_hosts(texts["hosts"])
    events = parse_events(texts["events"])
    props = parse_properties(texts["properties"])
    merged = hosts.merge(events, on="hawthorn_id", suffixes=("", "_events")).merge(
        props, on="hawthorn_id", suffixes=("", "_props")
    )
    if not (len(merged) == len(hosts) == len(events) == len(props)):
        msg = f"table row counts differ: {len(hosts)}, {len(events)}, {len(props)}"
        raise ValueError(msg)
    mismatched = merged[
        (merged["tic_id"] != merged["tic_id_events"]) | (merged["tic_id"] != merged["tic_id_props"])
    ]
    if len(mismatched):
        msg = f"TIC IDs differ between tables for candidates {list(mismatched['hawthorn_id'])}"
        raise ValueError(msg)
    return merged.drop(columns=["tic_id_events", "tic_id_props"])
