"""Command-line interface."""

import contextlib
import importlib
import io
import os
import platform
import shutil
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from itertools import repeat
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer

from golge import __version__
from golge.campaign.coverage import (
    add_tglc_target_lists,
    coverage_by_bin,
    coverage_by_sector,
    default_columns,
    multi_year_pairs,
)
from golge.campaign.fetch import fetch_star
from golge.campaign.select import (
    SectorDates,
    attach_dr3_matches,
    candidate_pool,
    select,
    tag_novelty,
)
from golge.campaign.store import campaign_dir, record_run
from golge.catalog.gaia import gaia_from_config, match_dr2_to_dr3
from golge.catalog.known import known_dir, read_table, sync_all
from golge.catalog.tic import tic_from_config
from golge.config import config_files, config_hash, load_config, load_toml
from golge.data.tglc_lists import (
    check_sorted,
    contains,
    content_length,
    http_range_reader,
    target_list_url,
)
from golge.log import configure
from golge.net import RetryPolicy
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
    digest = record_run(known_dir(), "sync-known")
    typer.echo(f"config hash {digest}")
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
    root = campaign_dir(selection["sample"]["name"])
    evaluated["config_hash"] = record_run(root, "select")
    out = root / "selection.parquet"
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
    record_run(path.parent, f"match-gaia --endpoint {endpoint_key or 'configured'}")
    matches = match_dr2_to_dr3(gaia, dr2_ids).to_pandas()
    evaluated = attach_dr3_matches(evaluated, matches)
    evaluated["gaia_endpoint"] = gaia.provenance_url
    evaluated.to_parquet(path, index=False)
    typer.echo(
        f"{len(dr2_ids)} selected stars with a DR2 ID, "
        f"{int(evaluated['gaia_dr3_id'].notna().sum())} matched in DR3 via {gaia.provenance_url}"
    )


@app.command("fetch")
def fetch(
    tic_id: Annotated[int | None, typer.Argument(help="TIC ID; omit with --campaign.")] = None,
    *,
    campaign: Annotated[
        bool, typer.Option(help="Fetch every selected star of the configured campaign.")
    ] = False,
) -> None:
    """Download and normalise the QLP, TESS-SPOC and TGLC light curves of stars."""
    name = load_config("selection")["sample"]["name"]
    root = campaign_dir(name)
    if campaign:
        chosen = pd.read_parquet(root / "selection.parquet")
        tic_ids = [int(t) for t in chosen.loc[chosen["selected"], "tic_id"]]
    elif tic_id is not None:
        tic_ids = [tic_id]
    else:
        typer.echo("give a TIC ID or --campaign")
        raise typer.Exit(code=2)
    record_run(root, "fetch --campaign" if campaign else f"fetch {tic_id}")
    results = []
    for tic in tic_ids:
        result = fetch_star(tic, root / "lightcurves")
        results.append(result)
        typer.echo(
            f"TIC {tic}: {result.segments} segments, {result.points} points, "
            f"products {','.join(result.products) or 'none'}, fetch {result.fetch_s:.1f} s, "
            f"normalise {result.normalise_s:.1f} s, failures {len(result.failures)}"
        )
    log = pd.DataFrame(
        [
            {
                "tic_id": r.tic_id,
                "segments": r.segments,
                "points": r.points,
                "products": ",".join(r.products),
                "failures": "; ".join(r.failures),
                "fetch_s": r.fetch_s,
                "normalise_s": r.normalise_s,
            }
            for r in results
        ]
    )
    if campaign:
        log.to_parquet(root / "fetch_log.parquet", index=False)


@app.command("tglc-lists")
def tglc_lists() -> None:
    """Check the official TGLC target lists for selected stars in Sectors 12-55."""
    selection = load_config("selection")
    root = campaign_dir(selection["sample"]["name"])
    evaluated = pd.read_parquet(root / "selection.parquet")
    chosen = evaluated[evaluated["selected"] & evaluated["gaia_dr3_id"].notna()]
    record_run(root, "tglc-lists")
    first, last = load_config("endpoints")["tglc"]["target_list_sectors"]
    http = load_config("runtime")["http"]
    read = http_range_reader(float(http["timeout_s"]), RetryPolicy.from_config(http))
    workers = int(load_config("runtime")["tglc_lists"]["workers"])
    by_sector: dict[int, list[tuple[int, int]]] = {}
    for tic, gaia_id, sectors in zip(
        chosen["tic_id"], chosen["gaia_dr3_id"], chosen["observed_sectors"], strict=True
    ):
        for sector in sectors:
            if first <= int(sector) <= last:
                by_sector.setdefault(int(sector), []).append((int(tic), int(gaia_id)))
    records: list[dict[str, object]] = []
    for sector in sorted(by_sector):
        url = target_list_url(sector)
        size = content_length(url, float(http["timeout_s"]))
        check_sorted(url, size, read)
        checked = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
        stars = by_sector[sector]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            ids = [gaia_id for _, gaia_id in stars]
            flags = list(pool.map(contains, repeat(url), repeat(size), ids, repeat(read)))
        found = sum(flags)
        records.extend(
            {
                "tic_id": tic,
                "gaia_dr3_id": gaia_id,
                "sector": sector,
                "listed": listed,
                "source_url": url,
                "checked_utc": checked,
            }
            for (tic, gaia_id), listed in zip(stars, flags, strict=True)
        )
        typer.echo(
            f"sector {sector}: {found} of {len(by_sector[sector])} stars listed ({size} bytes)"
        )
    pd.DataFrame.from_records(records).to_parquet(root / "tglc_target_lists.parquet", index=False)
    typer.echo(f"checked {len(records)} star-sector pairs in {len(by_sector)} sectors")


@app.command("novelty")
def novelty() -> None:
    """Tag selected stars with the ADR 0001 novelty axes, after golge tglc-lists."""
    selection = load_config("selection")
    root = campaign_dir(selection["sample"]["name"])
    record_run(root, "novelty")
    axes = ["faint", "km_dwarf", "new_baseline", "outside_prior_samples"]
    evaluated = pd.read_parquet(root / "selection.parquet")
    stale = [c for c in [*axes, "sectors_tglc_all"] if c in evaluated.columns]
    evaluated = evaluated.drop(columns=stale)
    chosen = add_tglc_target_lists(
        evaluated[evaluated["selected"]], pd.read_parquet(root / "tglc_target_lists.parquet")
    )
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    tagged = tag_novelty(chosen, dates, selection)
    columns = ["tic_id", "sectors_tglc_all", *axes]
    evaluated = evaluated.merge(tagged[columns], on="tic_id", how="left")
    evaluated.to_parquet(root / "selection.parquet", index=False)
    counts = {axis: int(tagged[axis].sum()) for axis in axes}
    on_any = int(tagged[axes].any(axis=1).sum())
    typer.echo(f"novelty axes over {len(tagged)} selected stars: {counts}; on any: {on_any}")
    typer.echo(tagged.groupby("tmag_bin")[axes].sum().to_string())


@app.command("coverage")
def coverage() -> None:
    """Write the light-curve coverage tables of the configured campaign."""
    selection = load_config("selection")
    root = campaign_dir(selection["sample"]["name"])
    evaluated = pd.read_parquet(root / "selection.parquet")
    chosen = evaluated[evaluated["selected"]]
    record_run(root, "coverage")
    columns = default_columns()
    lists_path = root / "tglc_target_lists.parquet"
    if lists_path.is_file():
        chosen = add_tglc_target_lists(chosen, pd.read_parquet(lists_path))
        columns["TGLC incl. target lists"] = "sectors_tglc_all"
    edges = [float(e) for e in selection["sample"]["tmag_bins"]]
    by_bin = coverage_by_bin(chosen, edges, columns)
    by_sector = coverage_by_sector(chosen, edges, columns)
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    pairs = multi_year_pairs(
        chosen, edges, columns, dates, float(selection["baseline"]["min_days"])
    )
    by_bin.to_parquet(root / "coverage_by_bin.parquet", index=False)
    by_sector.to_parquet(root / "coverage_by_sector.parquet", index=False)
    pairs.to_parquet(root / "coverage_multi_year_pairs.parquet", index=False)
    typer.echo(by_bin.to_string(index=False))
    typer.echo(pairs.to_string(index=False))
    typer.echo(
        f"wrote {root / 'coverage_by_bin.parquet'} and {root / 'coverage_by_sector.parquet'}"
    )
