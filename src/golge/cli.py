"""Command-line interface."""

import contextlib
import importlib
import io
import os
import platform
import shutil
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer

from golge import __version__
from golge.campaign.select import SectorDates, candidate_pool, select
from golge.campaign.store import campaign_dir
from golge.catalog.gaia import gaia_from_config, match_dr2_to_dr3
from golge.catalog.known import read_table, sync_all
from golge.catalog.tic import tic_from_config
from golge.config import config_files, config_hash, load_config, load_toml
from golge.log import configure
from golge.paths import (
    DataDirError,
    data_dir,
    default_desktop_dirs,
    find_repo_roots,
    sync_risk_reasons,
)
from golge.vetting.triceratops_bridge import BridgeError, ping, worker_command

app = typer.Typer(no_args_is_help=True, add_completion=False)

# Import names of the main-stack libraries checked by `golge info`.
MAIN_STACK = (
    "numpy",
    "scipy",
    "astropy",
    "astroquery",
    "pyvo",
    "lightkurve",
    "pandas",
    "pyarrow",
    "duckdb",
    "wotan",
    "transitleastsquares",
    "batman",
    "juliet",
    "dynesty",
    "leo_vetter",
    "matplotlib",
)


@app.callback()
def main(
    log_level: Annotated[str, typer.Option(help="Logging level.")] = "WARNING",
) -> None:
    """Search TESS full-frame-image light curves for long-period transits."""
    configure(log_level.upper())


def _import_status(module: str) -> str:
    # Some libraries print banners on import; keep them out of the report.
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001
            return f"FAIL {type(exc).__name__}: {exc}"
    return "ok"


@app.command()
def info(
    *,
    bridge: Annotated[bool, typer.Option(help="Ping the isolated TRICERATOPS environment.")] = True,
) -> None:
    """Print versions, the data directory, the configuration hash and an environment check."""
    failures = 0
    typer.echo(f"golge {__version__}")
    typer.echo(f"python {platform.python_version()}")
    typer.echo(f"numpy {version('numpy')}")

    try:
        path = data_dir()
    except DataDirError as exc:
        typer.echo(f"data dir: FAIL {exc}")
        failures += 1
    else:
        typer.echo(f"data dir: {path}")
        for reason in sync_risk_reasons(path, os.environ, desktop_dirs=default_desktop_dirs()):
            typer.echo(f"  warning: {reason}")

    roots = find_repo_roots([Path(__file__).parent, Path.cwd()])
    repo = roots[0] if roots else None
    if repo is None:
        typer.echo("config: no repository found; configuration hash unavailable")
    else:
        files = config_files(repo / "configs")
        names = ", ".join(p.name for p in files) or "none"
        typer.echo(f"config: {config_hash(files)} ({len(files)} files: {names})")

    typer.echo("environment:")
    for module in MAIN_STACK:
        status = _import_status(module)
        failures += status != "ok"
        typer.echo(f"  {module}: {status}")
    uv = shutil.which("uv")
    typer.echo(f"  uv: {uv or 'FAIL not found on PATH'}")
    failures += uv is None
    failures += _report_bridge(repo, enabled=bridge)

    if failures:
        raise typer.Exit(code=1)


def _report_bridge(repo: Path | None, *, enabled: bool) -> int:
    if not enabled:
        typer.echo("  triceratops bridge: skipped (--no-bridge)")
        return 0
    if repo is None:
        typer.echo("  triceratops bridge: skipped (no repository found)")
        return 0
    env_dir = repo / "envs" / "triceratops"
    if not (env_dir / ".venv").is_dir():
        typer.echo("  triceratops bridge: skipped (run `uv sync --project envs/triceratops`)")
        return 0
    timeout_s = float(
        load_toml(repo / "configs" / "runtime.toml")["triceratops_bridge"]["ping_timeout_s"]
    )
    try:
        result = ping(
            command=worker_command(env_dir), work_dir=data_dir() / "bridge", timeout_s=timeout_s
        )
    except (BridgeError, DataDirError) as exc:
        typer.echo(f"  triceratops bridge: FAIL {exc}")
        return 1
    typer.echo(
        f"  triceratops bridge: ok (triceratops {result.triceratops_version}, "
        f"numpy {result.numpy_version}, python {result.python_version})"
    )
    return 0


@app.command("sync-known")
def sync_known() -> None:
    """Download the known-object tables into the data directory."""
    for result in sync_all():
        retrieved = result.retrieved_utc.isoformat(timespec="seconds")
        typer.echo(
            f"{result.name}: {result.rows} rows, retrieved {retrieved} from {result.source_url}"
        )


@app.command("select")
def select_targets() -> None:
    """Build the campaign sample defined in configs/selection.toml."""
    selection = load_config("selection")
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    hawthorn_tics = {int(t) for t in read_table("hawthorn2024")["tic_id"]}
    pool = candidate_pool(tic_from_config(), selection)
    typer.echo(f"TIC pool: {len(pool)} stars in {len(selection['sample']['fields'])} fields")
    evaluated = select(pool, selection=selection, dates=dates, hawthorn_tics=hawthorn_tics)
    out = campaign_dir(selection["sample"]["name"]) / "selection.parquet"
    evaluated.to_parquet(out, index=False)
    typer.echo(
        f"tested {len(evaluated)}, FFI-only {int(evaluated['ffi_only'].sum())}, "
        f"multi-year {int(evaluated['multi_year'].sum())}, "
        f"selected {int(evaluated['selected'].sum())}; wrote {out}"
    )


@app.command("match-gaia")
def match_gaia(
    endpoint_key: Annotated[
        str | None,
        typer.Option(
            "--endpoint", help="Key in configs/endpoints.toml; default from catalogs.toml."
        ),
    ] = None,
) -> None:
    """Add the Gaia DR3 counterpart of every selected star to the campaign selection."""
    selection = load_config("selection")
    path = campaign_dir(selection["sample"]["name"]) / "selection.parquet"
    evaluated = pd.read_parquet(path)
    stale = [
        c for c in evaluated.columns if c.startswith(("gaia_dr3", "gaia_match", "gaia_endpoint"))
    ]
    evaluated = evaluated.drop(columns=stale)
    chosen = evaluated[evaluated["selected"]]
    dr2_ids = [int(i) for i in chosen["gaia_dr2_id"].dropna()]
    gaia = gaia_from_config(endpoint_key)
    matches = match_dr2_to_dr3(gaia, dr2_ids).to_pandas()
    matches = matches.rename(
        columns={
            "dr2_source_id": "gaia_dr2_id",
            "dr3_source_id": "gaia_dr3_id",
            "angular_distance": "gaia_match_distance_mas",
            "magnitude_difference": "gaia_match_dmag",
            "n_candidates": "gaia_match_candidates",
        }
    )
    evaluated = evaluated.merge(matches, on="gaia_dr2_id", how="left")
    evaluated["gaia_endpoint"] = gaia.provenance_url
    evaluated.to_parquet(path, index=False)
    typer.echo(
        f"{len(dr2_ids)} selected stars with a DR2 ID, "
        f"{int(evaluated['gaia_dr3_id'].notna().sum())} matched in DR3 via {gaia.provenance_url}"
    )
