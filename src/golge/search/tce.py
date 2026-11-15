"""The threshold-crossing-event table: one versioned Parquet schema for every kind."""

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

TCE_SCHEMA_VERSION = 6

ALIAS_TYPE = pa.struct(
    [
        ("n", pa.int32()),
        ("period_days", pa.float64()),
        ("pruned", pa.bool_()),
        ("n_constrained_epochs", pa.int32()),
        ("n_unconstrained_epochs", pa.int32()),
        ("n_partial_epochs", pa.int32()),
        ("duration_likelihood", pa.float64()),
        ("geometric_prior", pa.float64()),
        ("weight", pa.float64()),
    ]
)

# One event measured in one pass: "search" (per-duration detrend, the
# detection statistic) or "masked" (re-detrended with the event excluded from
# the trend fit, the measurement used downstream).
MEASUREMENT_TYPE = pa.struct(
    [
        ("event", pa.int32()),
        ("pass", pa.string()),
        ("t0_btjd", pa.float64()),
        ("duration_days", pa.float64()),
        ("depth", pa.float64()),
        ("depth_err", pa.float64()),
        ("snr", pa.float64()),
        ("window_days", pa.float64()),
        ("mask_width_days", pa.float64()),
        ("sector", pa.int16()),
        ("product", pa.string()),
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
        ("measurement_pass", pa.string()),
        ("search_t0_btjd", pa.float64()),
        ("search_duration_days", pa.float64()),
        ("search_depth", pa.float64()),
        ("search_depth_err", pa.float64()),
        ("search_snr", pa.float64()),
        ("search_window_days", pa.float64()),
        ("masked_t0_btjd", pa.float64()),
        ("masked_duration_days", pa.float64()),
        ("masked_depth", pa.float64()),
        ("masked_depth_err", pa.float64()),
        ("masked_snr", pa.float64()),
        ("masked_width_days", pa.float64()),
        ("event_measurements", pa.list_(MEASUREMENT_TYPE)),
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
        # Vetting only (golge.vetting.background): events overlapping a
        # background excursion; null without a background column.
        ("background_flag", pa.bool_()),
        ("background_events", pa.int32()),
        # Two-tier rule (2026-11-15): "single, promoted", "duo, promoted",
        # "periodic, promoted" or, for a product whose single-event FAR never
        # meets the target, "single, <product>, FAR target not met" with the
        # measured false singles per star-equivalent at its SNR.
        ("promotion", pa.string()),
        ("far_rate_per_star", pa.float64()),
        ("config_hash", pa.string()),
        ("run_id", pa.string()),
        ("golge_version", pa.string()),
    ]
)

# Where each detection statistic is defined.
STATISTIC_DEFINITIONS = {
    "single": (
        "snr: search-pass box depth / sqrt(sigma_w^2/n + sigma_r^2), golge.search.single, "
        "configs/search.toml [single]; t0, duration, depth: masked pass "
        "(measurement_pass), configs/detrend.toml [masked]; search_* and masked_* "
        "hold both passes"
    ),
    "duo": (
        "snr: hypot of the search-pass event SNRs; t0, duration, depth and depth_z, "
        "duration_z: masked pass, golge.search.duo; alias pruning: search pass, "
        "golge.search.aliases; event_measurements hold both passes"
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
