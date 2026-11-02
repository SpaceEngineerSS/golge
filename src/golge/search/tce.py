"""The threshold-crossing-event table: one versioned Parquet schema for every kind."""

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

TCE_SCHEMA_VERSION = 1

ALIAS_TYPE = pa.struct(
    [
        ("n", pa.int32()),
        ("period_days", pa.float64()),
        ("pruned", pa.bool_()),
        ("n_constrained_epochs", pa.int32()),
        ("n_unconstrained_epochs", pa.int32()),
        ("duration_likelihood", pa.float64()),
        ("geometric_prior", pa.float64()),
        ("weight", pa.float64()),
    ]
)

TCE_SCHEMA = pa.schema(
    [
        ("tce_schema_version", pa.int16()),
        ("tce_id", pa.string()),
        ("tic_id", pa.int64()),
        ("kind", pa.string()),
        ("variant", pa.string()),
        ("synthetic", pa.bool_()),
        ("t0_btjd", pa.float64()),
        ("t0_err_days", pa.float64()),
        ("t0_2_btjd", pa.float64()),
        ("period_days", pa.float64()),
        ("period_err_days", pa.float64()),
        ("duration_days", pa.float64()),
        ("duration_err_days", pa.float64()),
        ("depth", pa.float64()),
        ("depth_err", pa.float64()),
        ("snr", pa.float64()),
        ("sde", pa.float64()),
        ("statistic_definitions", pa.string()),
        ("depth_z", pa.float64()),
        ("duration_z", pa.float64()),
        ("cross_product", pa.bool_()),
        ("transit_count", pa.int32()),
        ("aliases", pa.list_(ALIAS_TYPE)),
        ("n_aliases_surviving", pa.int32()),
        ("products", pa.list_(pa.string())),
        ("sectors", pa.list_(pa.int16())),
        ("photometry_methods", pa.list_(pa.string())),
        ("flux_err_p2p_fraction", pa.float64()),
        ("config_hash", pa.string()),
        ("golge_version", pa.string()),
    ]
)

# Where each detection statistic is defined.
STATISTIC_DEFINITIONS = {
    "single": (
        "snr: box depth / sqrt(sigma_w^2/n + sigma_r^2), golge.search.single; "
        "configs/search.toml [single]"
    ),
    "duo": (
        "snr: per event as for single; depth_z, duration_z: golge.search.duo; "
        "aliases: golge.search.aliases"
    ),
    "periodic": "sde, snr: TLS (Hippke & Heller 2019); configs/search.toml [periodic]",
}


def tce_id(tic_id: int, kind: str, variant: str, t0: float, extra: float) -> str:
    """Return a deterministic identifier from the TCE's defining quantities."""
    text = f"{tic_id}|{kind}|{variant}|{t0:.5f}|{extra:.5f}"
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


def table(rows: Sequence[Mapping[str, Any]]) -> pa.Table:
    """Build a TCE table; missing optional fields become nulls.

    Raises
    ------
    ValueError
        If a row has no ``synthetic`` value: every TCE must state it.
    """
    for row in rows:
        if "synthetic" not in row:
            msg = f"TCE {row.get('tce_id')} does not state whether it is synthetic"
            raise ValueError(msg)
    columns = {name: [row.get(name) for row in rows] for name in TCE_SCHEMA.names}
    columns["tce_schema_version"] = [TCE_SCHEMA_VERSION] * len(rows)
    return pa.Table.from_pydict(columns, schema=TCE_SCHEMA)
