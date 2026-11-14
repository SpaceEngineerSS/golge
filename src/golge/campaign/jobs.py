"""Inputs shared by the campaign commands: stellar parameters, TGLC bulk URLs, search jobs."""

import hashlib
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from golge.catalog.tic import tic_from_config
from golge.config import load_config, search_config_hash
from golge.data.tglc_bulk import check_script_order, find_url, script_url
from golge.data.tglc_lists import content_length, http_range_reader
from golge.net import RetryPolicy
from golge.search.veto import intervals_for

_LOG = logging.getLogger(__name__)

STELLAR_COLUMNS = (
    "ID",
    "rad",
    "e_rad",
    "mass",
    "e_mass",
    "Teff",
    "lumclass",
    "logg",
    "e_logg",
    "MH",
    "e_MH",
)


def stellar_table(root: Path, tic_ids: Sequence[int]) -> pd.DataFrame:
    """Return TIC radius and mass for the stars, cached as ``tic_params.parquet``."""
    path = root / "tic_params.parquet"
    if path.is_file():
        cached = pd.read_parquet(path)
        # A cache from before a column was added is refetched.
        if set(tic_ids) <= set(cached["ID"].astype(int)) and set(STELLAR_COLUMNS) <= set(
            cached.columns
        ):
            return cached
    rows = tic_from_config().fetch_by_ids(list(tic_ids)).to_pandas()
    keep = [c for c in STELLAR_COLUMNS if c in rows.columns]
    table: pd.DataFrame = rows[keep].copy()
    table["ID"] = table["ID"].astype(int)
    table["retrieved_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    table.to_parquet(path, index=False)
    return table


def tglc_bulk_urls(selected: pd.DataFrame, lists: pd.DataFrame) -> dict[int, list[tuple[str, str]]]:
    """Return, per star, the TGLC Sector 12-55 URLs found in the official download scripts.

    Only (star, sector) pairs listed in the TGLC target lists are looked up,
    with the camera and CCD that TESScut reports for that sector.
    """
    http = load_config("runtime")["http"]
    read = http_range_reader(float(http["timeout_s"]), RetryPolicy.from_config(http))
    listed = lists[lists["listed"]]
    ccds = {
        int(tic): [tuple(int(v) for v in entry) for entry in entries]
        for tic, entries in zip(selected["tic_id"], selected["observed_ccds"], strict=True)
    }
    gaia = dict(zip(selected["tic_id"].astype(int), selected["gaia_dr3_id"], strict=True))
    sizes: dict[int, int] = {}
    out: dict[int, list[tuple[str, str]]] = {}
    for tic, sector in zip(listed["tic_id"].astype(int), listed["sector"].astype(int), strict=True):
        if sector not in sizes:
            url = script_url(sector)
            sizes[sector] = content_length(url, float(http["timeout_s"]))
            check_script_order(url, sizes[sector], read)
        for s, camera, ccd in ccds.get(tic, []):
            if s != sector:
                continue
            hit = find_url((sector, camera, ccd), int(gaia[tic]), size=sizes[sector], read=read)
            if hit is None:
                _LOG.warning("TIC %d sector %d: listed but not found in the script", tic, sector)
                continue
            out.setdefault(tic, []).append(("TGLC", hit.url))
    return out


def search_jobs(
    root: Path, selected: pd.DataFrame, variants: Sequence[str], step: str = "search"
) -> list[dict[str, Any]]:
    """Build one search job per selected star and variant."""
    # runtime.toml holds operational settings only (workers, pacing, timeouts);
    # leaving it out lets a resumed run use another worker count. The veto
    # intervals, when present, are part of the search input and of the hash.
    digest = search_config_hash()
    veto_path = root / "veto_intervals.parquet"
    veto = pd.read_parquet(veto_path) if veto_path.is_file() else pd.DataFrame()
    if veto_path.is_file():
        veto_sha = hashlib.sha256(veto_path.read_bytes()).hexdigest()
        digest = hashlib.sha256(f"{digest}|veto:{veto_sha}".encode()).hexdigest()
    apply_cfg = load_config("cotrend")["apply"]
    if apply_cfg["enabled"]:
        from golge.campaign.store import campaign_dir  # noqa: PLC0415
        from golge.cotrend.apply import bases_digest  # noqa: PLC0415

        bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
        digest = hashlib.sha256(f"{digest}|bases:{bases_digest(bases)}".encode()).hexdigest()
    stellar = stellar_table(root, [int(t) for t in selected["tic_id"]]).set_index("ID")
    seed = int(load_config("search")["far"]["seed"])
    jobs: list[dict[str, Any]] = []
    for row in selected.to_dict("records"):
        tic = int(row["tic_id"])
        if not (root / "lightcurves" / f"tic{tic}_segments.parquet").is_file():
            continue
        segments = pd.read_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
        if segments.empty:
            continue
        params = (
            {str(k): v for k, v in stellar.loc[tic].to_dict().items()}
            if tic in stellar.index
            else {}
        )
        jobs.extend(
            {
                "tic_id": tic,
                "step": step,
                "variant": variant,
                "config_hash": digest,
                "lightcurve_dir": str(root / "lightcurves"),
                "out_dir": str(root / "search" / variant),
                "log_dir": str(root / "logs"),
                "stellar": {k: (None if pd.isna(v) else v) for k, v in params.items()},
                "observed_sectors": [int(s) for s in row["observed_sectors"]],
                "veto": intervals_for(
                    veto, [tuple(int(v) for v in c) for c in row.get("observed_ccds", [])]
                ),
                "placements": {
                    int(c[0]): (int(c[1]), int(c[2])) for c in row.get("observed_ccds", [])
                },
                "seed": seed + tic,
            }
            for variant in variants
        )
    return jobs
