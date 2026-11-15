"""Compare Gaia DR3 as served by the ESA archive and by ARI Heidelberg.

Usage: ``uv run python scripts/compare_gaia_archives.py``. Needs network access
and an existing pilot selection (``golge select``). For the selected stars it
queries both services for the DR2-to-DR3 neighbourhood rows, the matched
``gaia_source`` rows and the TAP_SCHEMA column metadata, compares them, prints
a JSON summary, and writes every response as an ECSV fixture under
``tests/fixtures/gaia/`` with a manifest.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy.table import Table, join

from golge.campaign.store import campaign_dir
from golge.catalog.gaia import NEIGHBOUR_COLUMNS, best_dr3_match, gaia_from_config
from golge.catalog.tap import run_query
from golge.config import load_config

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "gaia"
ENDPOINTS = ("gaia_esa", "gaia_ari")
TABLES = ("gaiadr3.gaia_source", "gaiadr3.dr2_neighbourhood")
METADATA_ADQL = (
    "SELECT table_name, column_name, datatype, unit, ucd FROM TAP_SCHEMA.columns "
    "WHERE table_name IN ('gaiadr3.gaia_source', 'gaiadr3.dr2_neighbourhood')"
)


def _metadata(url: str) -> pd.DataFrame:
    frame = run_query(url, METADATA_ADQL).to_pandas()
    for column in frame.columns:
        frame[column] = frame[column].astype("string").str.strip().str.lower()
    filled: pd.DataFrame = frame.fillna("")
    return filled


def _write(table: Table, name: str) -> str:
    path = FIXTURES / f"{name}.ecsv"
    table.write(path, format="ascii.ecsv", overwrite=True)
    return path.name


def _numeric_differences(
    esa: Table, ari: Table, key: str, columns: tuple[str, ...]
) -> dict[str, object]:
    merged = join(esa, ari, keys=key, table_names=["esa", "ari"], join_type="outer")
    out: dict[str, object] = {
        "rows_esa": len(esa),
        "rows_ari": len(ari),
        "rows_joined": len(merged),
    }
    worst: dict[str, float | str] = {}
    for column in columns:
        if column == key:
            continue
        a = np.asarray(merged[f"{column}_esa"])
        b = np.asarray(merged[f"{column}_ari"])
        if a.dtype.kind in "fiu" and b.dtype.kind in "fiu":
            both = np.isfinite(a.astype(float)) & np.isfinite(b.astype(float))
            nan_mismatch = int(np.sum(np.isfinite(a.astype(float)) != np.isfinite(b.astype(float))))
            diff = (
                float(np.max(np.abs(a[both].astype(float) - b[both].astype(float))))
                if both.any()
                else 0.0
            )
            worst[column] = (
                diff if nan_mismatch == 0 else f"{diff} (null mismatch in {nan_mismatch} rows)"
            )
        else:
            worst[column] = "equal" if np.array_equal(a.astype(str), b.astype(str)) else "differs"
    out["max_abs_difference"] = worst
    return out


def main() -> None:
    """Run both archives and print the comparison."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    selection = load_config("selection")
    chosen = pd.read_parquet(campaign_dir(selection["sample"]["name"]) / "selection.parquet")
    chosen = chosen[chosen["selected"]]
    dr2_ids = sorted(int(i) for i in chosen["gaia_dr2_id"].dropna())

    manifest: dict[str, dict[str, Any]] = {}
    results: dict[str, dict[str, Any]] = {}
    for key in ENDPOINTS:
        gaia = gaia_from_config(key)
        retrieved = datetime.now(UTC).isoformat(timespec="seconds")
        neighbours = gaia.dr2_neighbours(dr2_ids)
        best = best_dr3_match(neighbours)
        sources = gaia.fetch_by_ids([int(i) for i in best["dr3_source_id"]])
        metadata = _metadata(gaia.tap_url)
        files = [
            _write(neighbours, f"{key}_dr2_neighbourhood"),
            _write(sources, f"{key}_gaia_source"),
            _write(Table.from_pandas(metadata), f"{key}_tap_columns"),
        ]
        manifest[key] = {
            "tap_url": gaia.tap_url,
            "retrieved_utc": retrieved,
            "dr2_ids_queried": len(dr2_ids),
            "files": files,
        }
        results[key] = {
            "neighbours": neighbours,
            "best": best,
            "sources": sources,
            "metadata": metadata,
        }

    esa, ari = results["gaia_esa"], results["gaia_ari"]
    meta_esa = esa["metadata"].set_index(["table_name", "column_name"])
    meta_ari = ari["metadata"].set_index(["table_name", "column_name"])
    wanted = {
        ("gaiadr3.gaia_source", c.lower())
        for c in load_config("catalogs")["gaia"]["source_columns"]
    }
    wanted |= {("gaiadr3.dr2_neighbourhood", c) for c in NEIGHBOUR_COLUMNS}
    metadata_rows = []
    for table, column in sorted(wanted):
        row: dict[str, object] = {"table": table, "column": column}
        for label, meta in (("esa", meta_esa), ("ari", meta_ari)):
            present = (table, column) in meta.index
            row[f"{label}_present"] = present
            for field in ("datatype", "unit", "ucd"):
                row[f"{label}_{field}"] = str(meta.loc[(table, column), field]) if present else ""
        metadata_rows.append(row)
    metadata_frame = pd.DataFrame(metadata_rows)
    disagreements = metadata_frame[
        (metadata_frame["esa_unit"] != metadata_frame["ari_unit"])
        | (metadata_frame["esa_ucd"] != metadata_frame["ari_ucd"])
        | (metadata_frame["esa_datatype"] != metadata_frame["ari_datatype"])
        | ~metadata_frame["esa_present"]
        | ~metadata_frame["ari_present"]
    ]
    all_esa = {c for t, c in meta_esa.index if t in TABLES}
    all_ari = {c for t, c in meta_ari.index if t in TABLES}

    summary = {
        "dr2_ids_queried": len(dr2_ids),
        "neighbour_rows": _numeric_differences(
            esa["neighbours"], ari["neighbours"], "dr3_source_id", NEIGHBOUR_COLUMNS
        ),
        "best_match_identical": bool(
            np.array_equal(
                np.asarray(esa["best"]["dr3_source_id"]), np.asarray(ari["best"]["dr3_source_id"])
            )
        ),
        "gaia_source": _numeric_differences(
            esa["sources"],
            ari["sources"],
            "source_id",
            tuple(load_config("catalogs")["gaia"]["source_columns"]),
        ),
        "used_columns_compared": len(metadata_frame),
        "used_column_metadata_disagreements": disagreements.to_dict("records"),
        "all_columns_only_esa": sorted(all_esa - all_ari),
        "all_columns_only_ari": sorted(all_ari - all_esa),
    }
    lines = [
        "# Gaia archive fixtures. Written by scripts/compare_gaia_archives.py;",
        "# do not edit by hand.",
        "",
    ]
    for key, entry in manifest.items():
        lines.append(f"[{key}]")
        lines.append(f'tap_url = "{entry["tap_url"]}"')
        lines.append(f'retrieved_utc = "{entry["retrieved_utc"]}"')
        lines.append(f"dr2_ids_queried = {entry['dr2_ids_queried']}")
        lines.append("files = [" + ", ".join(f'"{f}"' for f in entry["files"]) + "]")
        lines.append("")
    (FIXTURES / "MANIFEST.toml").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
