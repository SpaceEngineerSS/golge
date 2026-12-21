"""Preflight of the ADR 0005 chain: every configuration key its steps read must exist.

``scripts/p3_confirm_chain.sh`` runs this before any step, so a missing key
stops the chain at once with its name instead of hours into a step (a key
removed by mistake stopped c01 after 10 s on 2026-11-14). The list names the
keys read directly by the confirmatory test, the adoption on a pass, the
runner, the network layer and the P3.0d recalibration scripts; whole sections
are listed where a step passes the section on.
"""

from typing import Any

from golge.config import load_config

REQUIRED: dict[str, dict[str, tuple[str, ...]]] = {
    "runtime": {
        "campaign": ("workers", "mast_min_interval_s"),
        "campaign.night_mode": (
            "enabled",
            "workers",
            "max_workers",
            "start_min_free_gb",
            "floor_free_gb",
        ),
        "cotrend": ("lookup_threads", "aws_threads", "cone_tile_deg", "tile_threads"),
        "http": ("timeout_s", "attempts", "retry_pause_s"),
        "network": ("transient_budget_s", "first_pause_s", "max_pause_s"),
        "mast": (
            "max_concurrent",
            "slot_poll_s",
            "connect_timeout_s",
            "read_timeout_s",
            "tic_box_budget_s",
            "tic_cone_tile_deg",
        ),
        "download": ("aws_first",),
        "process": ("priority", "io_priority", "blas_threads"),
    },
    "cotrend": {
        "sample": ("exclude_campaigns",),
        "study": ("retention_hours", "injected_depth", "retention_stars", "seed"),
        "stage1b": ("directory",),
        "stage2": ("cone_radius_deg",),
        "apply": ("enabled", "products", "bases_campaign", "bases_dir"),
        "confirm": (
            "directory",
            "seed",
            "method",
            "k",
            "basis_cap",
            "basis_min",
            "cone_radius_deg",
            "lookup_factor",
            "retention_stars",
            "max_retention_loss",
            "max_failed_fraction",
            "max_not_measurable_fraction",
            "test_tmag_bins",
            "min_seasons",
            "test_stars_cvz",
            "test_stars_field",
            "cvz_camera",
            "cvz_ccd",
            "cvz_per_year",
            "n_fields",
            "ecliptic_lat_min_deg",
            "ecliptic_lat_max_deg",
            "min_separation_deg",
            "era_sector",
            "min_qlp_stars",
            "max_field_draws",
        ),
        "confirm.gate": ("single_snr", "excluded_group", "duo_snr", "report_snr"),
        "acceptance": ("far_compare_snr", "far_report_snr"),
    },
    "search": {
        "stitch": ("priority",),
        "single": ("snr_threshold", "unpromoted_products", "unpromoted_far"),
        "duo": ("snr_threshold", "cross_product_depth_frac", "product_depth_scale_interval"),
        "uncotrended": ("duo_snr_threshold", "unpromoted_far"),
        "aliases": ("product_depth_scale", "timing_z", "depth_tolerance"),
        "periodic": ("sde_threshold",),
        "veto": ("bin_days", "event_variants", "event_min_snr", "seed"),
        "cross_star": ("products", "bin_hours", "min_common_bins", "correlation"),
        "far": (
            "target_per_star",
            "families",
            "realizations",
            "periodic_realizations",
            "bootstrap",
            "seed",
        ),
        "benchmark": ("tc_tolerance_days",),
        "t0_calibration": ("inflation", "duration_bins_hours", "cadence_bins_s"),
        "background_flag": ("k", "margin_hours"),
    },
    "detrend": {
        "masks": ("bad_bits", "orbit_gap_days", "background_mask"),
        "masked": ("width_factor",),
        "window": ("k", "floor_days", "cap_days"),
    },
    "selection": {"sample": ("name",)},
    "tess_sectors": {"sector": ()},
    "validation": {
        "bases": ("min_stars",),
        "gate": ("match_duration_fraction", "alias_period_rel_tolerance"),
        "expected_snr": (
            "epoch_min_coverage",
            "noise_window_days",
            "use_uncotrended_threshold",
            "snr_calibration",
        ),
    },
}


def _section(cfg: dict[str, Any], dotted: str) -> dict[str, Any] | None:
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def missing() -> list[str]:
    """Return every required ``file [section] key`` that the configuration lacks."""
    absent = []
    for name, sections in REQUIRED.items():
        cfg = load_config(name)
        for dotted, keys in sections.items():
            section = _section(cfg, dotted)
            if section is None:
                absent.append(f"configs/{name}.toml [{dotted}]")
                continue
            absent += [f"configs/{name}.toml [{dotted}] {k}" for k in keys if k not in section]
    return absent
