"""Command-line interface."""

import contextlib
import dataclasses
import functools
import hashlib
import importlib
import io
import json
import os
import platform
import shutil
import sys
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from importlib.metadata import version
from itertools import repeat
from pathlib import Path
from typing import Annotated, Any, ParamSpec, TypeVar

import numpy as np
import pandas as pd
import requests
import typer

from golge import __version__
from golge.campaign.consistency import check_frame_hash, check_outputs, summary_records
from golge.campaign.coverage import (
    add_tglc_target_lists,
    coverage_by_bin,
    coverage_by_sector,
    default_columns,
    multi_year_pairs,
)
from golge.campaign.fetch import fetch_star
from golge.campaign.jobs import search_jobs, tglc_bulk_urls
from golge.campaign.lock import RunLock, RunLockError
from golge.campaign.runner import WorkerPlan, run_jobs, worker_plan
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
    lists_cover,
    needed_pairs,
    stored_urls,
    target_list_url,
)
from golge.log import configure
from golge.net import EndpointError
from golge.paths import (
    DataDirError,
    data_dir,
    default_desktop_dirs,
    find_repo_roots,
    sync_risk_reasons,
)
from golge.process import background
from golge.vetting.triceratops_bridge import BridgeError, ping, worker_command

app = typer.Typer(no_args_is_help=True, add_completion=False)

P = ParamSpec("P")
R = TypeVar("R")
# Run ID of the locked command being executed, for outputs that record it.
CURRENT_RUN_ID: ContextVar[str | None] = ContextVar("CURRENT_RUN_ID", default=None)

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
    # Every command, and every process it starts, runs at low priority with
    # few library threads (configs/runtime.toml [process]).
    background(load_config("runtime")["process"])


def _import_status(module: str) -> str:
    # Some libraries print banners on import; keep them out of the report.
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001
            return f"FAIL {type(exc).__name__}: {exc}"
    return "ok"


def _pilot_root() -> Path:
    return campaign_dir(load_config("selection")["sample"]["name"])


def _benchmark_root() -> Path:
    return campaign_dir("benchmark")


def locked(root_of: Callable[[], Path]) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Run a command under the exclusive lock of its campaign directory (golge.campaign.lock).

    The run ID is available to the command as ``CURRENT_RUN_ID``.
    """

    def wrap(command: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(command)
        def run(*args: P.args, **kwargs: P.kwargs) -> R:
            name = " ".join(sys.argv[1:]) or command.__name__
            try:
                with RunLock(root_of(), name) as lock:
                    token = CURRENT_RUN_ID.set(lock.run_id)
                    try:
                        return command(*args, **kwargs)
                    finally:
                        CURRENT_RUN_ID.reset(token)
            except RunLockError as error:
                typer.echo(f"refusing to start: {error}", err=True)
                raise typer.Exit(code=3) from None

        return run

    return wrap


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
@locked(_pilot_root)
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
@locked(_pilot_root)
def match_gaia(
    endpoint_key: Annotated[
        str | None,
        typer.Option(
            "--endpoint", help="Key in configs/endpoints.toml; default from catalogs.toml."
        ),
    ] = None,
) -> None:
    """Add the Gaia DR3 counterpart of every selected star to the campaign selection."""
    _match_gaia_at(campaign_dir(load_config("selection")["sample"]["name"]), endpoint_key)


def _match_gaia_at(root: Path, endpoint_key: str | None) -> None:
    """Add the Gaia DR3 counterpart of every selected star of a campaign (``match-gaia``)."""
    path = root / "selection.parquet"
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


@app.command("reingest")
@locked(_pilot_root)
def reingest(
    *,
    campaign: Annotated[
        str | None, typer.Option(help="Campaign name; default the pilot sample.")
    ] = None,
    out_dir: Annotated[
        Path | None,
        typer.Option(help="Write here instead of replacing <campaign>/lightcurves."),
    ] = None,
) -> None:
    """Rebuild every fetched star's tables from the cache with the current readers (P3.0d).

    No network; each file's sha256 is checked against its fetch record. Used
    to add the orbit identifier and background columns to tables fetched
    before P3.0d.
    """
    from golge.campaign.fetch import reingest_star  # noqa: PLC0415

    root = campaign_dir(campaign or load_config("selection")["sample"]["name"])
    src = root / "lightcurves"
    out = out_dir or src
    record_run(root, "reingest" + (f" --out-dir {out}" if out_dir else ""))
    tics = sorted(int(p.name[3:].split("_")[0]) for p in src.glob("tic*_segments.parquet"))
    total = sum(reingest_star(tic, src, out) for tic in tics)
    typer.echo(f"{len(tics)} stars, {total} segments rebuilt in {out}")


@app.command("fetch")
@locked(_pilot_root)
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
    extra: dict[int, list[tuple[str, str]]] = {}
    lists_path = root / "tglc_target_lists.parquet"
    if campaign and lists_path.is_file():
        chosen_rows = chosen[chosen["selected"]]
        extra = tglc_bulk_urls(chosen_rows, pd.read_parquet(lists_path))
        typer.echo(f"TGLC Sectors 12-55: {sum(len(v) for v in extra.values())} files in scripts")
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    results = []
    for tic in tic_ids:
        started = time.monotonic()
        result = fetch_star(tic, root / "lightcurves", extra.get(tic, []))
        time.sleep(max(0.0, pause - (time.monotonic() - started)))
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
@locked(_pilot_root)
def tglc_lists() -> None:
    """Check the official TGLC target lists for selected stars in Sectors 12-55."""
    _tglc_lists_at(campaign_dir(load_config("selection")["sample"]["name"]))


def _tglc_lists_at(root: Path) -> None:
    """Check the official TGLC target lists for a campaign's selected stars (``tglc-lists``)."""
    evaluated = pd.read_parquet(root / "selection.parquet")
    chosen = evaluated[evaluated["selected"] & evaluated["gaia_dr3_id"].notna()]
    record_run(root, "tglc-lists")
    first, last = load_config("endpoints")["tglc"]["target_list_sectors"]
    http = load_config("runtime")["http"]
    read = http_range_reader(float(http["timeout_s"]))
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


@app.command("bulk-index")
def bulk_index_command(
    sectors: Annotated[str, typer.Argument(help="Sectors, comma-separated, for example 74,75,80.")],
    *,
    products: Annotated[str, typer.Option(help="Products, comma-separated.")] = "QLP,TESS-SPOC",
) -> None:
    """Build the local per-sector light-curve indexes from the official bulk scripts.

    One index per product and sector (``golge.data.bulk_index``); a sector
    whose index exists is skipped. A product without a script for a sector on
    its page has no light curves of that sector: this is printed, not an error.
    """
    from golge.data import bulk_index  # noqa: PLC0415

    wanted = sorted({int(x) for x in sectors.split(",") if x.strip()})
    for product in [x.strip() for x in products.split(",") if x.strip()]:
        links = bulk_index.page_links(product)
        for sector in wanted:
            if sector not in links:
                typer.echo(f"{product} sector {sector}: no script on the page")
                continue
            record = bulk_index.build_index(product, sector, links[sector])
            typer.echo(
                f"{product} sector {sector}: {record['light_curves']} light curves "
                f"({record['script_bytes']} bytes, sha256 {str(record['script_sha256'])[:12]})"
            )


@app.command("target-lists-sync")
def target_lists_sync_command() -> None:
    """Download the official two-minute and 20-second target lists of every sector."""
    from golge.data import target_lists  # noqa: PLC0415

    record = target_lists.sync()
    typer.echo(
        f"{record['rows']} target rows; two-minute lists of "
        f"{len(record['two_min_sectors'])} sectors, 20-second lists of "  # type: ignore[arg-type]
        f"{len(record['twenty_s_sectors'])} sectors; {target_lists.table_path()}"  # type: ignore[arg-type]
    )


@app.command("novelty")
@locked(_pilot_root)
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
@locked(_pilot_root)
def coverage() -> None:
    """Write the light-curve coverage tables of the configured campaign."""
    selection = load_config("selection")
    root = campaign_dir(selection["sample"]["name"])
    evaluated = pd.read_parquet(root / "selection.parquet")
    chosen = evaluated[evaluated["selected"]]
    check_frame_hash(chosen, "config_hash", root / "selection.parquet")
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


FETCH_FAILED = "fetch_failed.parquet"


def _fetch_failed(root: Path) -> set[int]:
    """Return the stars whose files stayed short or unreadable (``explore-fetch``)."""
    path = root / FETCH_FAILED
    return {int(t) for t in pd.read_parquet(path)["tic_id"]} if path.is_file() else set()


def _selected(root: Path) -> pd.DataFrame:
    """Return the selected stars, without those recorded as failed at the fetch."""
    evaluated = pd.read_parquet(root / "selection.parquet")
    failed = _fetch_failed(root)
    return evaluated[evaluated["selected"] & ~evaluated["tic_id"].astype(int).isin(failed)]


@app.command("detrend")
@locked(_pilot_root)
def detrend_command(
    *,
    benchmark: Annotated[bool, typer.Option(help="Run the window benchmark per product.")] = False,
    passes: Annotated[
        bool, typer.Option(help="Benchmark the search and masked passes at the configured k.")
    ] = False,
) -> None:
    """Run the detrending window benchmark on the pilot light curves."""
    if not benchmark:
        typer.echo("detrending runs inside golge search; use --benchmark for the window benchmark")
        raise typer.Exit(code=2)
    from golge.detrend.benchmark import (  # noqa: PLC0415
        pass_retention,
        retained_depths,
        summarise,
    )

    root = campaign_dir(load_config("selection")["sample"]["name"])
    record_run(root, "detrend --benchmark" + (" --passes" if passes else ""))
    cfg = load_config("detrend")
    bench = cfg["benchmark"]
    rng = np.random.default_rng(int(bench["seed"]))
    segments: list[pd.DataFrame] = []
    for tic in _selected(root)["tic_id"]:
        path = root / "lightcurves" / f"tic{int(tic)}_points.parquet"
        if path.is_file():
            points = pd.read_parquet(path)
            segments.extend(g for _, g in points.groupby(["source_product", "sector"]))
    rows: list[dict[str, object]] = []
    for product in ("TESS-SPOC", "QLP", "TGLC"):
        candidates = [s for s in segments if s["source_product"].iloc[0] == product]
        order = rng.permutation(len(candidates))[: int(bench["segments_per_product"])]
        for index in order:
            found = (
                pass_retention(
                    candidates[index], {**cfg, "grid": load_config("search")["single"]}, rng
                )
                if passes
                else retained_depths(candidates[index], bench, cfg["masks"], rng)
            )
            rows.extend({**row, "product": product} for row in found)
        typer.echo(f"{product}: {len(order)} segments")
    if passes:
        _write_pass_benchmark(root, rows)
        return
    frame = pd.DataFrame(rows)
    frame["synthetic"] = True
    summary, chosen = summarise(frame, float(bench["min_retained"]))
    frame.to_parquet(root / "window_benchmark_rows.parquet", index=False)
    summary.to_parquet(root / "window_benchmark.parquet", index=False)
    digest = hashlib.sha256((root / "window_benchmark.parquet").read_bytes()).hexdigest()
    typer.echo(summary.to_string(index=False))
    typer.echo(f"chosen k per product: {chosen}; window_benchmark.parquet sha256 {digest}")


def _write_pass_benchmark(root: Path, rows: list[dict[str, object]]) -> None:
    frame = pd.DataFrame(rows)
    frame["synthetic"] = True
    summary = (
        frame.groupby(["product", "pass", "duration_hours"])["retained"]
        .agg(
            median="median",
            q25=lambda s: s.quantile(0.25),
            q75=lambda s: s.quantile(0.75),
            n="size",
        )
        .reset_index()
    )
    frame.to_parquet(root / "pass_benchmark_rows.parquet", index=False)
    summary.to_parquet(root / "pass_benchmark.parquet", index=False)
    digest = hashlib.sha256((root / "pass_benchmark.parquet").read_bytes()).hexdigest()
    table = summary.pivot_table(
        index=["product", "pass"], columns="duration_hours", values="median"
    )
    typer.echo(table.round(3).to_string())
    typer.echo(f"pass_benchmark.parquet sha256 {digest}")


def _search_jobs(
    root: Path, variants: list[str], tic_id: int | None = None
) -> list[dict[str, object]]:
    chosen = _selected(root)
    if tic_id is not None:
        chosen = chosen[chosen["tic_id"] == tic_id]
    return search_jobs(root, chosen, variants)


@app.command("search")
@locked(_pilot_root)
def search_command(
    tic_id: Annotated[int, typer.Argument(help="TIC ID of a selected star.")],
    *,
    variant: Annotated[str, typer.Option(help="observed, inverted or orbit_shift.")] = "observed",
) -> None:
    """Search one star of the configured campaign."""
    from golge.search.pipeline import search_star  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    jobs = _search_jobs(root, [variant], tic_id)
    if not jobs:
        typer.echo(f"TIC {tic_id} has no fetched light curve in the campaign")
        raise typer.Exit(code=1)
    record_run(root, f"search {tic_id} --variant {variant}")
    typer.echo(json.dumps(search_star(jobs[0]), indent=2))


@app.command("search-campaign")
@locked(_pilot_root)
def search_campaign(
    *,
    variant: Annotated[list[str] | None, typer.Option(help="Variants; default observed.")] = None,
) -> None:
    """Search every selected star with fetched light curves, in parallel and resumably."""
    from golge.search.pipeline import search_star  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    variants = variant or ["observed"]
    record_run(root, f"search-campaign --variant {' '.join(variants)}")
    jobs = _search_jobs(root, variants)
    outcomes = run_jobs(
        search_star, jobs, root / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    typer.echo(f"{len(jobs)} jobs, {len(outcomes)} run now, {len(failed)} failed")
    for outcome in failed[:5]:
        typer.echo(
            f"  TIC {outcome['tic_id']} {outcome['variant']}: {outcome['error'].splitlines()[-1]}"
        )


def _workers() -> WorkerPlan:
    """Return the runtime worker plan, and print it."""
    plan = worker_plan(load_config("runtime")["campaign"])
    floor = f", {plan.floor[0]} below {plan.floor[1]} GiB free" if plan.floor else ""
    typer.echo(f"workers: {plan.workers}{floor}")
    return plan


def _gather(root: Path, variants: list[str], suffix: str, *, nested: bool = True) -> pd.DataFrame:
    """Collect per-star outputs of several variants from ``root/search`` (or ``root``)."""
    base = root / "search" if nested else root
    frames = []
    for variant in variants:
        for path in sorted((base / variant).glob(f"tic*_{suffix}.parquet")):
            frame = pd.read_parquet(path)
            frame["variant"] = variant
            frame["tic_id"] = int(path.name.split("_")[0][3:])
            frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["variant"])


@app.command("far")
@locked(_pilot_root)
def far_command(
    *,
    analyse_only: Annotated[
        bool, typer.Option(help="Recompute the curves from existing null searches.")
    ] = False,
    diagnostic: Annotated[
        str | None,
        typer.Option(help="ADR 0004 diagnostic arm, off or on (QLP stars, own outputs)."),
    ] = None,
) -> None:
    """Search null realizations of every pilot star and write the false-alarm curves."""
    from golge.search.null import far_star  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    out = root if diagnostic is None else _diagnostic_root(diagnostic)
    far_cfg = load_config("search")["far"]
    families = list(far_cfg["families"])
    command = "far" + (" --analyse-only" if analyse_only else "")
    record_run(out, command + (f" --diagnostic {diagnostic}" if diagnostic else ""))
    if not analyse_only:
        jobs = search_jobs(root, _selected(root), families, step="far")
        if diagnostic is not None:
            jobs = _diagnostic_jobs(_qlp_jobs(root, jobs), diagnostic)
        _run_far(jobs, out, far_cfg, far_star)
    _far_report(out, families, label="diagnostic" if diagnostic is not None else None)


def _run_far(
    jobs: list[dict[str, Any]],
    out: Path,
    far_cfg: dict[str, Any],
    far_star: Callable[[Any], dict[str, Any]],
) -> None:
    """Run null-search jobs (one per star and family) into ``out/far/<family>``."""
    families = list(far_cfg["families"])
    for job in jobs:
        family = str(job["variant"])
        job["out_dir"] = str(out / "far" / family)
        job["seed"] = int(job["seed"]) + 7919 * families.index(family)
        job["realizations"] = int(far_cfg["realizations"])
        job["periodic_realizations"] = int(far_cfg["periodic_realizations"])
    outcomes = run_jobs(
        far_star,
        jobs,
        out / "manifest.duckdb",
        _workers(),
        attempt_id=CURRENT_RUN_ID.get(),
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    typer.echo(f"{len(jobs)} jobs, {len(outcomes)} run now, {len(failed)} failed")


def _far_frames(root: Path, family: str, suffix: str) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "far" / family).glob(f"tic*_{suffix}.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["tic_id"])


def _write_far(root: Path, frames: dict[str, pd.DataFrame], *, label: str | None) -> None:
    for name, frame in frames.items():
        labelled = frame.assign(**{label: True}) if label else frame
        labelled.to_parquet(root / f"{name}.parquet", index=False)
        digest = hashlib.sha256((root / f"{name}.parquet").read_bytes()).hexdigest()
        typer.echo(f"{name}.parquet sha256 {digest}")
    if label == "diagnostic":
        typer.echo("DIAGNOSTIC (ADR 0004): no acceptance decision, no threshold from these curves")
    elif label == "confirm":
        typer.echo("ADR 0005 confirmatory arm: judged by scripts/p3_confirm_report.py only")


def _check_far(root: Path, families: list[str]) -> None:
    digest, run_id = check_outputs(
        summary_records(root / "far" / f for f in families), (root.name, "far")
    )
    typer.echo(f"consistency: {digest[:12]}, run {run_id} (overrides: configs/run_overrides.toml)")


def _far_report(root: Path, families: list[str], *, label: str | None = None) -> None:
    from golge.search.far import (  # noqa: PLC0415
        duo_pairs,
        product_targets,
        rate_curve,
    )

    search_cfg = load_config("search")
    far_cfg = search_cfg["far"]
    boot, seed = int(far_cfg["bootstrap"]), int(far_cfg["seed"])
    _check_far(root, families)
    summaries = {
        int(json.loads(p.read_text(encoding="utf-8"))["tic_id"]): json.loads(
            p.read_text(encoding="utf-8")
        )
        for p in (root / "far" / families[0]).glob("tic*_summary.json")
    }
    star_products = {t: s["products_searched"] for t, s in summaries.items()}
    target = product_targets(star_products, float(far_cfg["target_per_star"]))
    snr_grid = np.round(np.arange(5.0, 40.01, 0.1), 2)
    sde_grid = np.round(np.arange(5.0, 60.01, 0.1), 2)
    single_rows, periodic_rows, duo_rows = [], [], []
    chosen: dict[str, float] = {}
    for product in ("TESS-SPOC", "QLP", "TGLC"):
        curves = []
        for family in families:
            events = _far_frames(root, family, "events")
            reals = {
                t: json.loads((root / "far" / family / f"tic{t}_summary.json").read_text())[
                    "realizations"
                ]
                for t, p in star_products.items()
                if product in p
            }
            exposure = pd.Series(reals, dtype=float)
            values = events[events["product"] == product].rename(columns={"snr": "value"})
            curve = rate_curve(values, exposure, snr_grid, boot, seed)
            curve["family"], curve["product"] = family, product
            curves.append(curve)
        both = pd.concat(curves, ignore_index=True)
        adopted = both.groupby("threshold")["rate"].max()
        passing = adopted[adopted <= target]
        chosen[product] = float(passing.index.min()) if len(passing) else float("nan")
        single_rows.append(both)
    for family in families:
        periodic = _far_frames(root, family, "periodic").rename(columns={"sde": "value"})
        exposure = pd.Series(
            {t: s["periodic_realizations"] for t, s in summaries.items()}, dtype=float
        )
        curve = rate_curve(periodic, exposure, sde_grid, boot, seed)
        curve["family"] = family
        periodic_rows.append(curve)
        detections = _far_frames(root, family, "detections")
        season_of = {
            t: {int(k): int(v) for k, v in s["season_of"].items()} for t, s in summaries.items()
        }
        pairs = duo_pairs(
            detections,
            season_of,
            search_cfg["single"],
            search_cfg["duo"],
            int(load_config("products")["qlp"]["tglc_photometry_from_sector"]),
        )
        pairs.to_parquet(root / f"far_duo_pairs_{family}.parquet", index=False)
        exposure = pd.Series({t: s["realizations"] for t, s in summaries.items()}, dtype=float)
        curve = rate_curve(pairs, exposure, snr_grid, boot, seed)
        curve["family"] = family
        at_chosen = pairs[
            (pairs["snr_1"] >= pairs["product_1"].map(chosen))
            & (pairs["snr_2"] >= pairs["product_2"].map(chosen))
        ]
        curve["rate_at_chosen_single_thresholds"] = len(at_chosen) / float(exposure.sum())
        duo_rows.append(curve)
    single = pd.concat(single_rows, ignore_index=True)
    periodic = pd.concat(periodic_rows, ignore_index=True)
    duo = pd.concat(duo_rows, ignore_index=True)
    adopted_sde = periodic.groupby("threshold")["rate"].max()
    passing_sde = adopted_sde[adopted_sde <= float(far_cfg["target_per_star"])]
    sde_threshold = float(passing_sde.index.min()) if len(passing_sde) else float("nan")
    _write_far(
        root,
        {"far_single": single, "far_periodic": periodic, "far_duo": duo},
        label=label,
    )
    typer.echo(f"per-product single-event target {target:.5f} per star-equivalent")
    for product, threshold in chosen.items():
        typer.echo(f"  {product}: SNR threshold {threshold}")
    typer.echo(f"periodic SDE threshold {sde_threshold} at {far_cfg['target_per_star']} per star")


@app.command("t0-calibration")
@locked(_pilot_root)
def t0_calibration_command() -> None:
    """Measure the calibration of the masked-pass t0_err on injected transits (synthetic)."""
    from golge.search.t0_calibration import measure_star  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    record_run(root, "t0-calibration")
    jobs = search_jobs(root, _selected(root), ["injected"], step="t0cal")
    for job in jobs:
        job["out_dir"] = str(root / "t0_calibration")
    outcomes = run_jobs(
        measure_star, jobs, root / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    typer.echo(f"{len(jobs)} stars, {len(outcomes)} run now, {len(failed)} failed (synthetic)")
    for outcome in failed[:5]:
        typer.echo(f"  TIC {outcome['tic_id']}: {outcome['error'].splitlines()[-1]}")
    if failed:
        raise typer.Exit(code=1)


@app.command("veto")
@locked(_pilot_root)
def veto_command(
    *,
    bin_days: Annotated[
        float | None, typer.Option(help="Bin width in days instead of [veto] bin_days.")
    ] = None,
    events_dir: Annotated[
        Path | None,
        typer.Option(help="Directory with the pre-veto searches; default the campaign's."),
    ] = None,
) -> None:
    """Calibrate and write the time-clustering veto from the pilot's recorded events."""
    from golge.search.pipeline import sector_spans_btjd  # noqa: PLC0415
    from golge.search.veto import calibrate, flag_bins  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    cfg = dict(load_config("search")["veto"])
    if bin_days is not None:
        cfg["bin_days"] = bin_days
    record_run(root, f"veto --bin-days {cfg['bin_days']} --events-dir {events_dir or ''}")
    placement = {
        (int(tic), int(c[0])): (int(c[1]), int(c[2]))
        for tic, ccds in zip(
            _selected(root)["tic_id"], _selected(root)["observed_ccds"], strict=True
        )
        for c in ccds
    }
    base = events_dir or root / "search"
    check_outputs(summary_records(base / v for v in cfg["event_variants"]), (root.name, "search"))
    events = _gather(base, list(cfg["event_variants"]), "events", nested=False)
    events = events[events["snr"] >= float(cfg["event_min_snr"])].copy()
    keys = list(zip(events["tic_id"].astype(int), events["sector"].astype(int), strict=True))
    events["camera"] = [placement.get(k, (-1, -1))[0] for k in keys]
    events["ccd"] = [placement.get(k, (-1, -1))[1] for k in keys]
    events = events[events["camera"] >= 0]
    spans = sector_spans_btjd(load_config("tess_sectors"))
    chosen, table = calibrate(events, spans, cfg, int(cfg["seed"]))
    table.to_parquet(root / "veto_calibration.parquet", index=False)
    typer.echo(table.to_string(index=False))
    if not np.isfinite(chosen):
        typer.echo("no N in the grid meets the null target; no veto written")
        raise typer.Exit(code=1)
    bins = flag_bins(events, spans, cfg, chosen)
    bins["n_sigma"] = chosen
    bins.to_parquet(root / "veto_intervals.parquet", index=False)
    digest = hashlib.sha256((root / "veto_intervals.parquet").read_bytes()).hexdigest()
    flagged = bins[bins["flagged"]]
    typer.echo(
        f"N = {chosen}; {len(flagged)} of {len(bins)} bins flagged in "
        f"{flagged.groupby(['sector', 'camera', 'ccd']).ngroups} CCD-sectors; "
        f"{len(events)} events from {events['tic_id'].nunique()} stars; "
        f"veto_intervals.parquet sha256 {digest}"
    )


@app.command("star-flags")
@locked(_pilot_root)
def star_flags_command(
    *,
    diagnostic: Annotated[
        str | None, typer.Option(help="ADR 0004 diagnostic arm, off or on (own outputs).")
    ] = None,
) -> None:
    """Flag pilot stars whose residuals correlate with other stars on the same CCD."""
    root = campaign_dir(load_config("selection")["sample"]["name"])
    out = root if diagnostic is None else _diagnostic_root(diagnostic)
    record_run(out, "star-flags" + (f" --diagnostic {diagnostic}" if diagnostic else ""))
    jobs = search_jobs(root, _selected(root), ["observed"], step="flags")
    if diagnostic is not None:
        jobs = _diagnostic_jobs(jobs, diagnostic)
    _star_flags(root, out, jobs, "diagnostic" if diagnostic is not None else None)


def _star_flags(root: Path, out: Path, jobs: list[dict[str, Any]], label: str | None) -> None:
    """Compute the cross-star correlations and flags of a campaign's stars into ``out``."""
    from golge.detrend.biweight import detrend  # noqa: PLC0415
    from golge.search.flags import binned, sector_correlations, star_flags  # noqa: PLC0415
    from golge.search.pipeline import (  # noqa: PLC0415
        _t14_max,
        prepare_light_curve,
        star_windows,
        stellar_parameters,
    )
    from golge.search.stitch import load_star  # noqa: PLC0415

    cfg = load_config("search")["cross_star"]
    detrend_cfg = load_config("detrend")
    priority = load_config("search")["stitch"]["priority"]
    selected = _selected(root)
    series: dict[tuple[int, int], pd.Series] = {}
    placement: dict[tuple[int, int], tuple[int, int]] = {}
    for job in jobs:
        tic = int(job["tic_id"])
        # The same cleaning and (when enabled) cotrending as the search.
        lc, masks, _ = prepare_light_curve(
            load_star(root / "lightcurves", tic, priority), job, detrend_cfg
        )
        good = masks.good
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        windows = star_windows(lc, _t14_max(stellar, detrend_cfg["window"]), detrend_cfg["window"])
        resid = detrend(lc.time, lc.flux, good, lc.sector, windows) - 1.0
        ccds = selected.loc[selected["tic_id"] == tic, "observed_ccds"].iloc[0]
        cam_ccd = {int(c[0]): (int(c[1]), int(c[2])) for c in ccds}
        for sector in np.unique(lc.sector):
            m = lc.sector == sector
            if str(lc.product[m][0]) not in cfg["products"] or int(sector) not in cam_ccd:
                continue
            series[(tic, int(sector))] = binned(lc.time[m], resid[m], float(cfg["bin_hours"]))
            placement[(tic, int(sector))] = cam_ccd[int(sector)]
    correlations = sector_correlations(
        series, placement, int(cfg["min_common_bins"]), str(cfg["correlation"])
    )
    tested = {int(t) for t in correlations["tic_id"]}
    flags = star_flags(correlations, sorted(tested), cfg)
    if label is not None:
        typer.echo(f"{label}: not a recalibration of the cross-star flag")
        correlations = correlations.assign(**{label: True})
        flags = flags.assign(**{label: True})
    correlations.to_parquet(out / "cross_star_correlations.parquet", index=False)
    flags.to_parquet(out / "star_flags.parquet", index=False)
    stars_with_product = len({t for t, _ in series})
    typer.echo(
        f"{stars_with_product} stars with {cfg['products']} data; {len(tested)} share a CCD "
        f"with another star of the campaign; {int(flags['cross_star_flag'].sum())} flagged"
    )
    typer.echo(flags.sort_values("max_abs_r", ascending=False).round(3).to_string(index=False))


def _cotrend_root() -> Path:
    return campaign_dir("cotrend")


DIAGNOSTIC_ARMS = ("off", "on")


def _diagnostic_root(arm: str) -> Path:
    """Return the output directory of one ADR 0004 diagnostic arm."""
    if arm not in DIAGNOSTIC_ARMS:
        msg = f"diagnostic arm must be one of {DIAGNOSTIC_ARMS}, not {arm!r}"
        raise typer.BadParameter(msg)
    path = _cotrend_root() / "diagnostic" / arm
    path.mkdir(parents=True, exist_ok=True)
    return path


def _qlp_sectors(root: Path, tic: int, priority: list[str]) -> list[int]:
    """Return the sectors of a star whose stitched product is QLP ([] without data)."""
    from golge.search.stitch import load_star  # noqa: PLC0415

    if not (root / "lightcurves" / f"tic{tic}_points.parquet").is_file():
        return []
    try:
        products = load_star(root / "lightcurves", tic, priority).product_by_sector()
    except ValueError:  # no usable sector (empty tables)
        return []
    return [int(s) for s, p in products.items() if p == "QLP"]


def _qlp_jobs(root: Path, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the jobs of stars with at least one QLP sector."""
    priority = load_config("search")["stitch"]["priority"]
    qlp = {t for t in {int(j["tic_id"]) for j in jobs} if _qlp_sectors(root, t, priority)}
    return [j for j in jobs if int(j["tic_id"]) in qlp]


def _diagnostic_jobs(jobs: list[dict[str, Any]], arm: str) -> list[dict[str, Any]]:
    """Mark jobs as one ADR 0004 diagnostic arm.

    The cotrending switch travels with the job (``cotrend_apply``), so
    ``configs/cotrend.toml [apply] enabled`` stays false. The bases are the
    diagnostic ones (``golge cotrend-bases --diagnostic``), and the arm and
    the bases digest enter the job hash, so diagnostic outputs never pass as
    search outputs.
    """
    from golge.cotrend.apply import bases_digest  # noqa: PLC0415

    _diagnostic_root(arm)
    apply_cfg = load_config("cotrend")["apply"]
    bases = _cotrend_root() / "diagnostic" / apply_cfg["bases_dir"]
    digest = bases_digest(bases)
    if arm == "on" and not digest:
        msg = f"no diagnostic bases in {bases}; run golge cotrend-bases --diagnostic"
        raise typer.BadParameter(msg)
    switch = {
        "enabled": arm == "on",
        "products": list(apply_cfg["products"]),
        "bases_path": str(bases),
    }
    tag = f"diagnostic:{arm}" + (f"|bases:{digest}" if arm == "on" else "")
    for job in jobs:
        job["cotrend_apply"] = switch
        job["config_hash"] = hashlib.sha256(f"{job['config_hash']}|{tag}".encode()).hexdigest()
    return jobs


@app.command("cotrend-sample")
@locked(_cotrend_root)
def cotrend_sample_command() -> None:
    """Build and fetch the QLP cotrending sample of configs/cotrend.toml (ADR 0004)."""
    from golge.cotrend.sample import (  # noqa: PLC0415
        campaign_tics,
        choose,
        fetch_sample,
        field_candidates,
        lookup_ccds,
        thin,
    )

    root = _cotrend_root()
    cfg = load_config("cotrend")
    sample_cfg = cfg["sample"]
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    record_run(root, "cotrend-sample")
    exclude = campaign_tics([campaign_dir(name) for name in sample_cfg["exclude_campaigns"]])
    chosen = []
    for index, field in enumerate(cfg["field"]):
        path = root / f"candidates_{field['name']}.parquet"
        if not path.is_file():
            field_candidates(field, float(sample_cfg["cone_radius_deg"])).to_parquet(
                path, index=False
            )
        candidates = pd.read_parquet(path)
        thinned = thin(
            candidates,
            int(field.get("candidates", sample_cfg["candidates_per_field"])),
            exclude,
            int(sample_cfg["seed"]) + index,
        )
        ccds = lookup_ccds(
            thinned,
            root / "ccd_lookup.parquet",
            pause,
            int(load_config("runtime")["cotrend"]["lookup_threads"]),
        )
        picked = choose(
            thinned,
            ccds,
            field,
            int(sample_cfg["cap_per_ccd_sector"]),
            int(sample_cfg["seed"]) + index,
        )
        typer.echo(
            f"{field['name']}: {candidates['tic_id'].nunique()} QLP stars in the cone, "
            f"{thinned['tic_id'].nunique()} thinned, {len(picked)} star-sectors chosen in "
            f"{picked.groupby(['sector', 'camera', 'ccd']).ngroups} CCD-sectors"
        )
        chosen.append(picked)
    sample = pd.concat(chosen, ignore_index=True)
    sample.to_parquet(root / "sample_plan.parquet", index=False)
    fetched = fetch_sample(sample, pause, int(load_config("runtime")["cotrend"]["aws_threads"]))
    fetched.to_parquet(root / "sample.parquet", index=False)
    missing = int(fetched["path"].isna().sum())
    typer.echo(f"sample: {len(fetched)} star-sectors, {missing} without a file")


def _stage_root(stage: str) -> Path:
    """Return the output directory of stage 1 ("1") or the extended study ("b")."""
    if stage == "1":
        return _cotrend_root()
    if stage == "b":
        return _cotrend_root() / str(load_config("cotrend")["stage1b"]["directory"])
    msg = f"stage must be 1 or b, not {stage!r}"
    raise typer.BadParameter(msg)


@app.command("cotrend-stage1b-sample")
@locked(_cotrend_root)
def cotrend_stage1b_sample_command() -> None:
    """Extend the stage 1 sample for the extended minimum-N study (ADR 0004, B).

    Per field, the candidates are thinned to ``[stage1b] candidates_per_field``
    with the stage 1 seed (a superset of the stage 1 thinning, checked); new
    stars get their CCD from the light-curve header. Each studied stage 1
    CCD-sector keeps its stars and gains random placed stars up to
    ``[stage1b] cap_per_ccd_sector``.
    """
    from golge.cotrend.sample import (  # noqa: PLC0415
        campaign_tics,
        extend_sample,
        fetch_sample,
        header_ccds,
        placed_candidates,
        thin,
    )

    root, out = _cotrend_root(), _stage_root("b")
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config("cotrend")
    sample_cfg, b_cfg = cfg["sample"], cfg["stage1b"]
    runtime = load_config("runtime")
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    threads = int(runtime["cotrend"]["aws_threads"])
    record_run(out, "cotrend-stage1b-sample")
    studied = json.loads((root / "stage1_report.json").read_text(encoding="utf-8"))[
        "minimum_stars_per_ccd_sector"
    ]
    exclude = campaign_tics([campaign_dir(name) for name in sample_cfg["exclude_campaigns"]])
    tesscut = pd.read_parquet(root / "ccd_lookup.parquet")
    known = {int(t) for t in tesscut["tic_id"]}
    placed = []
    for index, field in enumerate(cfg["field"]):
        candidates = pd.read_parquet(root / f"candidates_{field['name']}.parquet")
        seed = int(sample_cfg["seed"]) + index
        n_stage1 = int(field.get("candidates", sample_cfg["candidates_per_field"]))
        n_b = max(n_stage1, int(b_cfg["candidates_per_field"]))
        before, after = (thin(candidates, n, exclude, seed) for n in (n_stage1, n_b))
        if not set(before["tic_id"]) <= set(after["tic_id"]):
            msg = f"{field['name']}: the extended thinning is not a superset of stage 1"
            raise RuntimeError(msg)
        new = after[~after["tic_id"].astype(int).isin(known)]
        found = header_ccds(new, out / "ccd_header_lookup.parquet", pause, threads)
        both = pd.concat([tesscut, found], ignore_index=True)
        placed.append(placed_candidates(after, both))
        typer.echo(
            f"{field['name']}: {after['tic_id'].nunique()} thinned "
            f"({new['tic_id'].nunique()} new, CCD from the header)"
        )
    current = pd.read_parquet(root / "sample.parquet")
    keys = current[["sector", "camera", "ccd"]].astype(int).astype(str).agg("-".join, axis=1)
    current = current[keys.isin(set(studied))]
    plan = extend_sample(
        current,
        pd.concat(placed, ignore_index=True),
        int(b_cfg["cap_per_ccd_sector"]),
        int(b_cfg["seed"]),
    )
    plan.to_parquet(out / "sample_plan.parquet", index=False)
    fetched = fetch_sample(plan, pause, threads)
    fetched.to_parquet(out / "sample.parquet", index=False)
    sizes = fetched.dropna(subset=["path"]).groupby(["sector", "camera", "ccd"]).size()
    typer.echo(
        f"stage1b sample: {len(fetched)} star-sectors in {len(sizes)} CCD-sectors "
        f"({int(sizes.min())}-{int(sizes.max())} stars), "
        f"{int(fetched['path'].isna().sum())} without a file"
    )


@app.command("cotrend-study")
@locked(_cotrend_root)
def cotrend_study_command(
    *,
    part: Annotated[
        str,
        typer.Option(
            help="all, retention (components, method and retention test) or ladder "
            "(minimum-N subsampling)."
        ),
    ] = "all",
    stage: Annotated[
        str, typer.Option(help='"1" (stage 1) or "b" (extended minimum-N study, ADR 0004 B).')
    ] = "1",
) -> None:
    """Measure components, minimum stars and retention per CCD-sector (ADR 0004, stage 1).

    CCD-sectors whose full study is already complete (ccd<id>_summary.json)
    are skipped by every part; "retention" also skips those with a
    retention summary, so the parts can run in either order.
    """
    if part not in ("all", "retention", "ladder"):
        typer.echo(f"unknown part {part}")
        raise typer.Exit(code=2)
    from golge.config import search_config_hash  # noqa: PLC0415
    from golge.cotrend.study import sample_paths, study_config, study_job  # noqa: PLC0415

    root = _stage_root(stage)
    cfg = study_config(stage)
    record_run(root, f"cotrend-study --part {part} --stage {stage}")
    study = root / "study"
    sample = pd.read_parquet(root / "sample.parquet")
    minimum = int(cfg["held_out"]) + max(int(n) for n in cfg["ladder"])
    digest = search_config_hash()
    jobs = []
    for (sector, camera, ccd), paths in sorted(sample_paths(sample).items()):
        if len(paths) < minimum // 2:
            typer.echo(f"sector {sector} camera {camera} ccd {ccd}: {len(paths)} stars, skipped")
            continue
        ident = sector * 100 + camera * 10 + ccd
        done = [study / f"ccd{ident}_summary.json"]
        if part == "retention":
            done.append(study / f"ccd{ident}_retention_summary.json")
        if any(path.is_file() for path in done):
            continue
        jobs.append(
            {
                "tic_id": ident,
                "sector": sector,
                "camera": camera,
                "ccd": ccd,
                "step": "cotrend-study",
                "variant": f"stage{stage}" if part == "all" else f"stage{stage}-{part}",
                "part": part,
                "stage": stage,
                "config_hash": digest,
                "paths": paths,
                "out_dir": str(study),
                "log_dir": str(root / "logs"),
            }
        )
    outcomes = run_jobs(
        study_job,
        jobs,
        root / "manifest.duckdb",
        _workers(),
        attempt_id=CURRENT_RUN_ID.get(),
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    typer.echo(f"{len(jobs)} CCD-sectors, {len(outcomes)} run now, {len(failed)} failed")


@app.command("cotrend-stage1-report")
@locked(_cotrend_root)
def cotrend_stage1_report_command(
    *,
    retention_only: Annotated[
        bool,
        typer.Option(help="Apply only the pooled retention rule (before the subsampling)."),
    ] = False,
    stage: Annotated[
        str, typer.Option(help='"1" (stage 1) or "b" (extended minimum-N study, ADR 0004 B).')
    ] = "1",
) -> None:
    """Aggregate the stage 1 study and apply the ADR 0004 stage 1 criteria (exit 3 if unmet).

    With ``--stage b`` the report also gives the pre-registered outcome of the
    extended study (``extended_outcome.json``; ADR 0004, B).
    """
    from golge.cotrend.stage2 import (  # noqa: PLC0415
        extended_outcome,
        retention_verdict,
        stage1_report,
    )
    from golge.cotrend.study import study_config  # noqa: PLC0415

    root = _stage_root(stage)
    cfg = {**load_config("cotrend"), "study": study_config(stage)}
    record_run(
        root,
        f"cotrend-stage1-report --stage {stage}" + (" --retention-only" if retention_only else ""),
    )
    if retention_only:
        verdict = retention_verdict(root / "study", cfg["study"])
        (root / "stage1_retention_report.json").write_text(
            json.dumps(verdict, indent=2), encoding="utf-8"
        )
        typer.echo(json.dumps(verdict, indent=2))
        if not verdict["retention_ok"]:
            typer.echo("ADR 0004 stage 1 retention criterion NOT met")
            raise typer.Exit(code=3)
        typer.echo("ADR 0004 stage 1 retention criterion met")
        return
    report = stage1_report(root / "study", cfg["study"], cfg)
    (root / "stage1_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    typer.echo(json.dumps(report, indent=2))
    if stage == "b":
        outcome = extended_outcome(report, root / "study", cfg["study"], cfg["stage1b"])
        (root / "extended_outcome.json").write_text(json.dumps(outcome, indent=2), encoding="utf-8")
        typer.echo(json.dumps(outcome, indent=2))
        typer.echo(f"ADR 0004 B: pre-registered outcome {outcome['outcome']} ({outcome['reason']})")
    if not report["accepted"]:
        typer.echo("ADR 0004 stage 1 criteria NOT met")
        raise typer.Exit(code=3)
    typer.echo("ADR 0004 stage 1 criteria met")


@app.command("cotrend-bases")
@locked(_cotrend_root)
def cotrend_bases_command(
    *,
    diagnostic: Annotated[
        bool, typer.Option(help="Build diagnostic bases although stage 1 was not accepted.")
    ] = False,
) -> None:
    """Build stage 2 bases for every pilot QLP CCD-sector (ADR 0004)."""
    from golge.cotrend.sample import (  # noqa: PLC0415
        campaign_tics,
        fetch_sample,
        field_candidates,
        header_ccds,
    )
    from golge.cotrend.stage2 import build_bases, find_stars, pilot_ccd_sectors  # noqa: PLC0415

    root = _cotrend_root()
    cfg = load_config("cotrend")
    stage2 = cfg["stage2"]
    report = json.loads((root / "stage1_report.json").read_text(encoding="utf-8"))
    if not report["accepted"] and not diagnostic:
        typer.echo("stage 1 not accepted (stage1_report.json); no bases built")
        raise typer.Exit(code=3)
    # Diagnostic bases: the stage 2 rules applied to a stage 1 that was not
    # accepted; kept apart from the search bases and never used by the search.
    home = root / "diagnostic" if diagnostic else root
    record_run(home, "cotrend-bases" + (" --diagnostic" if diagnostic else ""))
    work = home / "stage2"
    work.mkdir(parents=True, exist_ok=True)
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    threads = int(load_config("runtime")["cotrend"]["aws_threads"])
    pilot = campaign_dir(load_config("selection")["sample"]["name"])
    stars = _selected(pilot)
    priority = load_config("search")["stitch"]["priority"]
    qlp = {int(t): _qlp_sectors(pilot, int(t), priority) for t in stars["tic_id"]}
    places = pilot_ccd_sectors(stars, qlp)
    places.to_parquet(work / "pilot_ccd_sectors.parquet", index=False)
    n_stars = int(report["n_stars_stage2"])
    targets: dict[tuple[int, int, int], int] = {
        (int(a), int(b), int(c)): n_stars
        for a, b, c in places[["sector", "camera", "ccd"]].drop_duplicates().to_numpy()
    }
    typer.echo(
        f"{len(targets)} pilot QLP CCD-sectors; {n_stars} stars each; "
        f"method {report['method']}, k {report['k']}"
    )
    exclude = campaign_tics([campaign_dir(n) for n in cfg["sample"]["exclude_campaigns"]])
    frames = []
    for tic, group in places.groupby("tic_id"):
        path = work / f"candidates_tic{int(str(tic))}.parquet"
        if not path.is_file():
            field = {
                "name": f"tic{int(str(tic))}",
                "ra_deg": float(group["ra_deg"].iloc[0]),
                "dec_deg": float(group["dec_deg"].iloc[0]),
                "sectors": sorted({int(s) for s in group["sector"]}),
            }
            field_candidates(field, float(stage2["cone_radius_deg"])).to_parquet(path, index=False)
        frames.append(pd.read_parquet(path))
    candidates = pd.concat(frames, ignore_index=True).drop_duplicates(["tic_id", "sector"])
    candidates = candidates[~candidates["tic_id"].astype(int).isin(exclude)]
    typer.echo(f"{candidates['tic_id'].nunique()} candidate stars outside every campaign")
    chosen = find_stars(
        candidates,
        targets,
        # The CCD from each candidate's light-curve header (golge.cotrend.sample
        # header_ccds); it replaced the TESScut lookup on 2026-11-04 after
        # agreeing on all 9,056 stage 1 sample files.
        lambda batch: header_ccds(batch, work / "ccd_header_lookup.parquet", pause, threads),
        float(stage2["lookup_factor"]),
        int(stage2["seed"]),
    )
    chosen.to_parquet(work / "sample_plan.parquet", index=False)
    typer.echo(f"{len(chosen)} star-sectors chosen; fetching")
    sample = fetch_sample(chosen, pause, threads)
    sample.to_parquet(work / "sample.parquet", index=False)
    bases = home / cfg["apply"]["bases_dir"]
    table = build_bases(sample, targets, (str(report["method"]), int(report["k"])), bases)
    table.to_parquet(work / "bases_report.parquet", index=False)
    typer.echo(table.to_string(index=False))
    typer.echo(
        f"{int(table['basis'].sum())} of {len(table)} CCD-sectors have a basis; "
        f"{int((~table['basis']).sum())} without (too few stars), not cotrended"
    )


def _confirm_root() -> Path:
    """Return the ADR 0005 directory (``<cotrend>/<[confirm] directory>``)."""
    path = _cotrend_root() / str(load_config("cotrend")["confirm"]["directory"])
    path.mkdir(parents=True, exist_ok=True)
    return path


def _confirm_fields() -> list[dict[str, Any]]:
    """Return the pre-registered fields (``fields.json``) with their index and test stars."""
    cfg = load_config("cotrend")["confirm"]
    report = json.loads((_confirm_root() / "fields.json").read_text(encoding="utf-8"))
    fields = []
    for index, field in enumerate(report["fields"]):
        cvz = str(field["name"]).endswith("_cvz")
        fields.append(
            {
                **field,
                "index": index,
                "ccd_sectors": [tuple(int(v) for v in k) for k in field["ccd_sectors"]],
                "n": int(cfg["test_stars_cvz"] if cvz else cfg["test_stars_field"]),
            }
        )
    return fields


def _ingest_test_stars(rows: pd.DataFrame, out_dir: Path, pause: float) -> None:
    """Write each test star's tables from the QLP files of its listed CCD-sectors only."""
    from golge.campaign.fetch import write_tables  # noqa: PLC0415
    from golge.cotrend.sample import _products, _with_retries  # noqa: PLC0415
    from golge.data.cache import fetch_mast_file  # noqa: PLC0415

    obsids = list(dict.fromkeys(str(o) for o in rows["obsid"]))
    files: dict[str, Any] = {}
    for start in range(0, len(obsids), 200):
        part = obsids[start : start + 200]
        products = _with_retries(functools.partial(_products, part))
        for row in products:
            files[str(row["obsID"])] = fetch_mast_file(
                "qlp", str(row["dataURI"]), str(row["productFilename"])
            )
        time.sleep(pause)
    for tic, group in rows.groupby("tic_id"):
        downloaded = [("QLP", files[str(o)]) for o in group["obsid"] if str(o) in files]
        write_tables(int(str(tic)), downloaded, out_dir)


def _confirm_candidates(fields: list[dict[str, Any]], out: Path) -> tuple[pd.DataFrame, set[int]]:
    """Return the cone candidates of the ADR 0005 fields and the stars to exclude.

    Excluded: every campaign star and every star of the stage 1 and B samples.
    """
    from golge.cotrend.confirm import cone_rows, tile_query  # noqa: PLC0415
    from golge.cotrend.sample import campaign_tics  # noqa: PLC0415

    cotrend = load_config("cotrend")
    runtime = load_config("runtime")
    exclude = campaign_tics([campaign_dir(name) for name in cotrend["sample"]["exclude_campaigns"]])
    for path in (_cotrend_root() / "sample.parquet", _stage_root("b") / "sample.parquet"):
        exclude |= {int(t) for t in pd.read_parquet(path, columns=["tic_id"])["tic_id"]}
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    frames = []
    for field in fields:
        path = out / f"candidates_{field['name']}.parquet"
        if not path.is_file():
            # Read as small cached tiles (runtime.toml [cotrend] cone_tile_deg):
            # the same observations as one cone query, which MAST timed out on.
            sectors = sorted({k[0] for k in field["ccd_sectors"]})
            rows = cone_rows(
                (float(field["ra_deg"]), float(field["dec_deg"])),
                float(cotrend["confirm"]["cone_radius_deg"]),
                float(runtime["cotrend"]["cone_tile_deg"]),
                tile_query(sectors, out / "tiles", pause),
                threads=int(runtime["cotrend"]["tile_threads"]),
            )
            rows.assign(field=str(field["name"])).to_parquet(path, index=False)
        frames.append(pd.read_parquet(path))
    return pd.concat(frames, ignore_index=True), exclude


@app.command("cotrend-confirm-sample")
@locked(_cotrend_root)
def cotrend_confirm_sample_command() -> None:
    """Draw and fetch the ADR 0005 test, retention and basis stars.

    Test stars first (per field, seeded, Tmag bins from the light-curve
    headers, at least ``min_seasons`` years on the listed CCD-sectors); then,
    from the other cone stars, ``basis_cap`` + ``retention_stars`` confirmed
    stars per listed CCD-sector, split into retention and basis stars. Stars
    of every campaign and of the stage 1 and B samples are excluded. The test
    stars' tables (their QLP sectors on the listed CCD-sectors only) go to
    ``<confirm>/stars``, a campaign directory of its own.
    """
    from golge.campaign.jobs import stellar_table  # noqa: PLC0415
    from golge.cotrend.confirm import (  # noqa: PLC0415
        draw_test_stars,
        eligible_test_rows,
        selection_table,
        split_roles,
    )
    from golge.cotrend.sample import fetch_sample, header_ccds  # noqa: PLC0415
    from golge.cotrend.stage2 import find_stars  # noqa: PLC0415

    out = _confirm_root()
    cfg = load_config("cotrend")["confirm"]
    runtime = load_config("runtime")
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    threads = int(runtime["cotrend"]["aws_threads"])
    record_run(out, "cotrend-confirm-sample")
    fields = _confirm_fields()
    year_of = {
        int(s): int(str(v["start"])[:4]) for s, v in load_config("tess_sectors")["sector"].items()
    }
    candidates, exclude = _confirm_candidates(fields, out)
    lookup_path = out / "ccd_header_lookup.parquet"

    def lookup(rows: pd.DataFrame) -> pd.DataFrame:
        header_ccds(rows, lookup_path, pause, threads)
        table = pd.read_parquet(lookup_path)
        return table[table["obsid"].astype(str).isin(set(rows["obsid"].astype(str)))]

    listed = {str(f["name"]): f["ccd_sectors"] for f in fields}
    eligible = eligible_test_rows(candidates, listed, year_of, exclude, int(cfg["min_seasons"]))
    tests = []
    for field in fields:
        drawn = draw_test_stars(eligible, field, lookup, year_of, cfg)
        n = drawn["tic_id"].nunique()
        tests.append(drawn)
        typer.echo(f"{field['name']}: {n} of {field['n']} test stars")
    test_rows = pd.concat(tests, ignore_index=True)
    test_rows.to_parquet(out / "test_stars.parquet", index=False)
    test_tics = {int(t) for t in test_rows["tic_id"]}
    pool = candidates[~candidates["tic_id"].astype(int).isin(exclude | test_tics)]
    pool = pool.drop_duplicates(["tic_id", "sector"])
    need = int(cfg["basis_cap"]) + int(cfg["retention_stars"])
    targets = {k: need for f in fields for k in f["ccd_sectors"]}
    chosen = find_stars(
        pool[["tic_id", "ra_deg", "dec_deg", "sector", "obsid"]],
        targets,
        lambda rows: lookup(rows)[["tic_id", "sector", "camera", "ccd"]],
        float(cfg["lookup_factor"]),
        int(cfg["seed"]),
    )
    plan = split_roles(chosen, int(cfg["retention_stars"]), int(cfg["seed"]) + 1)
    plan.to_parquet(out / "sample_plan.parquet", index=False)
    sample = fetch_sample(plan, pause, threads)
    sample.to_parquet(out / "sample.parquet", index=False)
    stars = out / "stars"
    stars.mkdir(parents=True, exist_ok=True)
    _ingest_test_stars(test_rows, stars / "lightcurves", pause)
    selection_table(test_rows, candidates).to_parquet(stars / "selection.parquet", index=False)
    stellar_table(stars, sorted(test_tics))
    sizes = plan.pivot_table(
        index=["sector", "camera", "ccd"], columns="role", values="tic_id", aggfunc="count"
    )
    typer.echo(sizes.to_string())
    typer.echo(
        f"{len(test_tics)} test stars, {len(test_rows)} test star-sectors; "
        f"{int(sample['path'].isna().sum())} basis or retention files missing"
    )


@app.command("cotrend-confirm-bases")
@locked(_cotrend_root)
def cotrend_confirm_bases_command() -> None:
    """Run the per-CCD-sector retention test and write the passing bases (ADR 0005, gate a).

    Exit code 4: retention not measurable in more than half of the
    CCD-sectors (the test stops there, inconclusive on retention).
    """
    from golge.cotrend.confirm import retention_gate  # noqa: PLC0415

    out = _confirm_root()
    record_run(out, "cotrend-confirm-bases")
    cotrend = load_config("cotrend")
    cfg = {**cotrend["study"], **cotrend["confirm"]}
    report = _bases_with_retention(out, out / "bases", "confirm-bases")
    gate = retention_gate(report, cfg)
    typer.echo(
        f"retention: {len(gate['failed'])} of {gate['tested']} measured CCD-sectors over the "
        f"limit; {len(gate['not_measurable'])} of {gate['ccd_sectors']} not measurable"
    )
    if gate["inconclusive"]:
        typer.echo("ADR 0005: inconclusive on retention (more than half not measurable)")
        raise typer.Exit(code=4)


def _bases_with_retention(work: Path, bases_dir: Path, step: str) -> pd.DataFrame:
    """Run the ADR 0005 per-CCD-sector retention test and write the passing bases.

    ``work/sample.parquet`` holds the basis and retention stars (role) with
    their file paths; tables go to ``work/retention``, the report to
    ``work/bases_report.parquet`` and the bases to ``bases_dir``.
    """
    from golge.config import search_config_hash  # noqa: PLC0415
    from golge.cotrend.confirm import basis_job  # noqa: PLC0415

    out = work
    cotrend = load_config("cotrend")
    cfg = {**cotrend["study"], **cotrend["confirm"]}
    sample = pd.read_parquet(out / "sample.parquet").dropna(subset=["path"])
    digest = search_config_hash()
    jobs = []
    for (sector, camera, ccd), group in sample.groupby(["sector", "camera", "ccd"], sort=True):
        ordered = group.sort_values("tic_id")
        jobs.append(
            {
                "tic_id": int(str(sector)) * 100 + int(str(camera)) * 10 + int(str(ccd)),
                "sector": int(str(sector)),
                "camera": int(str(camera)),
                "ccd": int(str(ccd)),
                "step": step,
                "variant": step,
                "config_hash": digest,
                "basis_paths": [str(p) for p in ordered[ordered["role"] == "basis"]["path"]],
                "retention_paths": [
                    str(p) for p in ordered[ordered["role"] == "retention"]["path"]
                ],
                "cfg": cfg,
                "out_dir": str(out / "retention"),
                "bases_dir": str(bases_dir),
                "log_dir": str(out / "logs"),
            }
        )
    outcomes = run_jobs(
        basis_job, jobs, out / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    typer.echo(f"{len(jobs)} CCD-sectors, {len(outcomes)} run now, {len(failed)} failed")
    if failed:
        raise typer.Exit(code=1)
    summaries = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((out / "retention").glob("s*_summary.json"))
    ]
    report = pd.DataFrame(
        [
            {
                **{k: s[k] for k in ("sector", "camera", "ccd", "n_basis", "n_retention")},
                "enough_stars": s["enough_stars"],
                "retention_measurable": s["retention"]["measurable"],
                "retention_passed": s["retention"]["passed"],
                "basis": s["basis"],
                **{f"loss_{h}h": v for h, v in s["retention"]["median_loss"].items()},
            }
            for s in summaries
        ]
    )
    report.to_parquet(out / "bases_report.parquet", index=False)
    typer.echo(report.round(4).to_string(index=False))
    return report


def _adopt_root() -> Path:
    path = _cotrend_root() / "adopt"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _require_pass() -> None:
    """Refuse unless the ADR 0005 report holds the verdict "pass"."""
    path = _confirm_root() / "confirm_report.json"
    verdict = json.loads(path.read_text(encoding="utf-8"))["verdict"] if path.is_file() else None
    if verdict != "pass":
        typer.echo(f"ADR 0005 verdict is {verdict!r}, not 'pass': cotrending is not adopted")
        raise typer.Exit(code=3)


@app.command("cotrend-adopt-sample")
@locked(_cotrend_root)
def cotrend_adopt_sample_command() -> None:
    """Draw and fetch basis and retention stars for every pilot QLP CCD-sector (ADR 0005).

    Only after ADR 0005 passed. The configuration it confirmed: up to
    ``basis_cap`` random confirmed stars of the CCD-sector (no magnitude cut,
    campaign stars excluded) plus ``retention_stars`` retention stars. The
    candidates are QLP cones around each pilot star (``[stage2]
    cone_radius_deg``, those of the ADR 0004 diagnostic reused when present);
    the CCD comes from the light-curve header.
    """
    from golge.cotrend.confirm import cone_rows, split_roles, tile_query  # noqa: PLC0415
    from golge.cotrend.sample import campaign_tics, fetch_sample, header_ccds  # noqa: PLC0415
    from golge.cotrend.stage2 import find_stars, pilot_ccd_sectors  # noqa: PLC0415

    _require_pass()
    work = _adopt_root()
    record_run(work, "cotrend-adopt-sample")
    cotrend, runtime = load_config("cotrend"), load_config("runtime")
    cfg = cotrend["confirm"]
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    threads = int(runtime["cotrend"]["aws_threads"])
    pilot = campaign_dir(load_config("selection")["sample"]["name"])
    stars = _selected(pilot)
    priority = load_config("search")["stitch"]["priority"]
    qlp = {int(t): _qlp_sectors(pilot, int(t), priority) for t in stars["tic_id"]}
    places = pilot_ccd_sectors(stars, qlp)
    if places.empty:
        # _qlp_sectors reads the pilot's tables; tables from before P3.0d lack
        # the orbit and background columns and give no sectors.
        typer.echo("no pilot QLP CCD-sector found: rebuild the pilot tables first (golge reingest)")
        raise typer.Exit(code=1)
    places.to_parquet(work / "pilot_ccd_sectors.parquet", index=False)
    diagnostic = _cotrend_root() / "diagnostic" / "stage2"
    frames = []
    for tic, group in places.groupby("tic_id"):
        name = f"candidates_tic{int(str(tic))}.parquet"
        path = work / name
        if not path.is_file() and (diagnostic / name).is_file():
            shutil.copy2(diagnostic / name, path)
        if not path.is_file():
            rows = cone_rows(
                (float(group["ra_deg"].iloc[0]), float(group["dec_deg"].iloc[0])),
                float(cotrend["stage2"]["cone_radius_deg"]),
                float(runtime["cotrend"]["cone_tile_deg"]),
                tile_query(sorted({int(s) for s in group["sector"]}), work / "tiles", pause),
                threads=int(runtime["cotrend"]["tile_threads"]),
            )
            rows.assign(field=f"tic{int(str(tic))}").to_parquet(path, index=False)
        frames.append(pd.read_parquet(path))
    lookup_path = work / "ccd_header_lookup.parquet"
    if not lookup_path.is_file() and (diagnostic / "ccd_header_lookup.parquet").is_file():
        shutil.copy2(diagnostic / "ccd_header_lookup.parquet", lookup_path)
    exclude = campaign_tics([campaign_dir(n) for n in cotrend["sample"]["exclude_campaigns"]])
    candidates = pd.concat(frames, ignore_index=True).drop_duplicates(["tic_id", "sector"])
    candidates = candidates[~candidates["tic_id"].astype(int).isin(exclude)]
    need = int(cfg["basis_cap"]) + int(cfg["retention_stars"])
    targets = {
        (int(a), int(b), int(c)): need
        for a, b, c in places[["sector", "camera", "ccd"]].drop_duplicates().to_numpy()
    }
    chosen = find_stars(
        candidates[["tic_id", "ra_deg", "dec_deg", "sector", "obsid"]],
        targets,
        lambda batch: header_ccds(batch, lookup_path, pause, threads),
        float(cfg["lookup_factor"]),
        int(cfg["seed"]),
    )
    plan = split_roles(chosen, int(cfg["retention_stars"]), int(cfg["seed"]) + 1)
    plan.to_parquet(work / "sample_plan.parquet", index=False)
    sample = fetch_sample(plan, pause, threads)
    sample.to_parquet(work / "sample.parquet", index=False)
    sizes = plan.pivot_table(
        index=["sector", "camera", "ccd"], columns="role", values="tic_id", aggfunc="count"
    )
    typer.echo(sizes.to_string())
    typer.echo(f"{len(targets)} pilot QLP CCD-sectors; {int(sample['path'].isna().sum())} missing")


@app.command("cotrend-adopt-bases")
@locked(_cotrend_root)
def cotrend_adopt_bases_command() -> None:
    """Run the per-CCD-sector retention test and write the search bases (ADR 0005 adopted).

    Bases go to the directory the search reads (``[apply] bases_dir``); a
    CCD-sector with too few stars, unmeasurable retention or a retention loss
    over the limit gets none and is searched uncotrended (flagged in the report).
    """
    _require_pass()
    work = _adopt_root()
    record_run(work, "cotrend-adopt-bases")
    apply_cfg = load_config("cotrend")["apply"]
    bases = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    if bases.is_dir() and any(bases.iterdir()) and not (work / "bases_report.parquet").is_file():
        typer.echo(f"{bases} already holds files from another run; moved aside, not used")
        shutil.move(
            str(bases), str(_cotrend_root() / "stages" / f"bases_before_adopt_{time.time():.0f}")
        )
    report = _bases_with_retention(work, bases, "adopt-bases")
    measurable = report["retention_measurable"].astype(bool)
    over = int((measurable & ~report["retention_passed"].astype(bool)).sum())
    typer.echo(
        f"{int(report['basis'].sum())} of {len(report)} pilot QLP CCD-sectors cotrended; "
        f"{int((~measurable).sum())} not measurable, {over} over the limit"
    )


def _confirm_jobs(arm: str, step: str, variants: list[str]) -> tuple[Path, list[dict[str, Any]]]:
    """Return the test-star campaign and its jobs for one ADR 0005 arm.

    As the ADR 0004 diagnostic arms: the cotrending switch travels with the
    job, and the arm and the bases digest enter the job hash.
    """
    from golge.cotrend.apply import bases_digest  # noqa: PLC0415

    if arm not in DIAGNOSTIC_ARMS:
        msg = f"arm must be one of {DIAGNOSTIC_ARMS}, not {arm!r}"
        raise typer.BadParameter(msg)
    stars = _confirm_root() / "stars"
    jobs = search_jobs(stars, _selected(stars), variants, step=step)
    bases = _confirm_root() / "bases"
    digest = bases_digest(bases)
    switch = {
        "enabled": arm == "on",
        "products": list(load_config("cotrend")["apply"]["products"]),
        "bases_path": str(bases),
    }
    tag = f"confirm:{arm}" + (f"|bases:{digest}" if arm == "on" else "")
    for job in jobs:
        job["cotrend_apply"] = switch
        job["config_hash"] = hashlib.sha256(f"{job['config_hash']}|{tag}".encode()).hexdigest()
    return stars, jobs


@app.command("cotrend-confirm-far")
@locked(_cotrend_root)
def cotrend_confirm_far_command(
    *, arm: Annotated[str, typer.Option(help="off or on (ADR 0005 arm).")]
) -> None:
    """Search null realizations of the ADR 0005 test stars in one arm."""
    from golge.search.null import far_star  # noqa: PLC0415

    out = _confirm_root() / arm
    out.mkdir(parents=True, exist_ok=True)
    far_cfg = load_config("search")["far"]
    record_run(out, f"cotrend-confirm-far --arm {arm}")
    _, jobs = _confirm_jobs(arm, "far", list(far_cfg["families"]))
    _run_far(jobs, out, far_cfg, far_star)
    _far_report(out, list(far_cfg["families"]), label="confirm")


@app.command("cotrend-confirm-flags")
@locked(_cotrend_root)
def cotrend_confirm_flags_command(
    *, arm: Annotated[str, typer.Option(help="off or on (ADR 0005 arm).")]
) -> None:
    """Flag ADR 0005 test stars whose residuals correlate on a CCD (reported, not gated)."""
    out = _confirm_root() / arm
    out.mkdir(parents=True, exist_ok=True)
    record_run(out, f"cotrend-confirm-flags --arm {arm}")
    stars, jobs = _confirm_jobs(arm, "flags", ["observed"])
    _star_flags(stars, out, jobs, "confirm")


def _validation_root() -> Path:
    return campaign_dir("validation")


@app.command("export-candidates")
def export_candidates_command() -> None:
    """Export candidates, only with a passing validation gate for the current state (ADR 0001).

    Refuses (exit 3) while the gate sample is not frozen, without a gate
    record and after a failed gate. Two checks follow, and the output says
    which one held: the record matches this exact state (``require_gate``:
    configuration, code under ``src/`` and ``configs/``, fold), or it carries
    over under the rule of 2026-12-28 (``golge.validation.carryover``), which
    lists every difference from the state the gate tested. The export itself
    is Phase 4 work; this command is the enforcement point.
    """
    from golge.validation import carryover  # noqa: PLC0415
    from golge.validation.gate import GateError, require_gate, state  # noqa: PLC0415

    cfg = load_config("validation")
    if bool(cfg.get("provisional", True)):
        typer.echo("refusing to export: the gate sample is not frozen (configs/validation.toml)")
        raise typer.Exit(code=3)
    # Where gate-report writes the record, and the hash it writes into it.
    root = _gate_root()
    record_path = root / "gate_record.json"
    digest = fold_sha = ""
    if record_path.is_file():
        fold = int(json.loads(record_path.read_text(encoding="utf-8"))["fold"])
        fold_sha = str(cfg["folds"]["fold_sha256"][fold])
        digest = _validation_digest(root, "observed")
    repo = Path(__file__).resolve().parents[2]
    try:
        require_gate(record_path, state(repo, digest, fold_sha))
    except GateError as error:
        typer.echo(f"exact state: no, {error}")
    else:
        typer.echo("validation gate passed for this exact state; candidate export is Phase 4 work")
        return
    findings = carryover.carry_over(record_path, repo)
    for finding in findings:
        typer.echo(f"  {finding}")
    if not carryover.holds(findings):
        typer.echo("refusing to export: the gate record does not carry over (ADR 0001, 2026-12-28)")
        raise typer.Exit(code=3)
    typer.echo(
        "the gate record carries over to this state (ADR 0001, 2026-12-28), with the limits of "
        "its report; candidate export is Phase 4 work"
    )
    typer.echo(
        "not checked here: each machine that searched a new campaign must have passed "
        "scripts/p3_platform_equivalence.py"
    )


def _gate_root() -> Path:
    return campaign_dir("gate")


def _known_sha256(name: str) -> str:
    from golge.catalog.known import known_dir  # noqa: PLC0415

    return hashlib.sha256((known_dir() / f"{name}.parquet").read_bytes()).hexdigest()


@app.command("gate-pool")
@locked(_gate_root)
def gate_pool_command() -> None:
    """Build the gate pool (P3.1) from the cached catalogues and per-object MAST checks.

    Checks are cached in ``<gate>/pool_checks.parquet`` (resumable); the pool
    goes to ``<gate>/pool.parquet`` with ``pool.json`` (counts, inputs).
    """
    from golge.cotrend.sample import campaign_tics  # noqa: PLC0415
    from golge.search.pipeline import sector_spans_btjd  # noqa: PLC0415
    from golge.validation.pool import build_pool, prefilter, run_checks  # noqa: PLC0415
    from golge.validation.sample import (  # noqa: PLC0415
        confirmed_from_archive,
        tois_from_exofop,
    )

    root = _gate_root()
    cfg = load_config("validation")
    record_run(root, "gate-pool")
    confirmed = confirmed_from_archive(read_table("nea_pscomppars"), {})
    tois = tois_from_exofop(read_table("exofop_toi"), {})
    stars = prefilter(confirmed, tois, cfg["pool"])
    typer.echo(f"{len(stars)} niche stars before the FFI-only test")
    check_cfg = {
        "exptimes_s": load_config("selection")["ffi_only"]["short_cadence_exptimes_s"],
        "priority": load_config("search")["stitch"]["priority"],
    }
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    checks = run_checks(stars, root / "pool_checks.parquet", check_cfg, pause)
    exclude = campaign_tics([campaign_dir(n) for n in cfg["pool"]["exclude_campaigns"]])
    if bool(cfg["pool"]["exclude_hawthorn"]):
        exclude |= {int(t) for t in read_table("hawthorn2024")["tic_id"]}
    spans = sector_spans_btjd(load_config("tess_sectors"))
    pool = build_pool((confirmed, tois), checks, exclude, cfg, spans)
    pool.to_parquet(root / "pool.parquet", index=False)
    summary = {
        "n_checked": len(checks),
        "n_ffi_only": int(checks["ffi_only"].astype(bool).sum()),
        "n_pool": len(pool),
        "by_component": pool["component"].value_counts().to_dict(),
        "duo_cases": int(pool["duo_case"].sum()),
        "excluded_development_hosts": len(exclude),
        "inputs": {n: _known_sha256(n) for n in ("nea_pscomppars", "exofop_toi", "hawthorn2024")},
    }
    (root / "pool.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    typer.echo(json.dumps(summary, indent=2))


@app.command("gate-freeze")
@locked(_gate_root)
def gate_freeze_command() -> None:
    """Freeze the gate pool into folds with their sha256 (P3.1); refused while provisional.

    Writes ``<gate>/fold<i>.parquet`` and ``<gate>/folds.json``; the hashes
    are then recorded in configs/validation.toml (scripts/p3_gate_record_folds.py).
    An existing freeze is never redone.
    """
    from golge.validation.sample import NotFrozenError, freeze  # noqa: PLC0415

    root = _gate_root()
    if (root / "folds.json").is_file():
        typer.echo("the gate sample is already frozen (folds.json); not redone")
        return
    cfg = load_config("validation")
    record_run(root, "gate-freeze")
    pool = pd.read_parquet(root / "pool.parquet")
    try:
        frozen = freeze(pool, cfg)
    except NotFrozenError as error:
        typer.echo(f"refusing to freeze: {error}")
        raise typer.Exit(code=3) from None
    for index, fold in frozen["folds"].items():
        fold["rows"].to_parquet(root / f"fold{index}.parquet", index=False)
    summary = {
        "pool_sha256": frozen["pool_sha256"],
        "n_pool": frozen["n_pool"],
        "folds": {
            str(i): {
                "sha256": f["sha256"],
                "n": len(f["rows"]),
                "by_component": f["rows"]["component"].value_counts().to_dict(),
                "duo_cases": int(f["rows"]["duo_case"].sum()),
            }
            for i, f in frozen["folds"].items()
        },
        "frozen_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
    }
    (root / "folds.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    typer.echo(json.dumps(summary, indent=2))


def _gate_bases_root() -> Path:
    return campaign_dir("cotrend") / "gate_bases"


def _frozen_fold(fold: int) -> pd.DataFrame:
    """Return a frozen fold's rows after checking its hash against configs/validation.toml."""
    from golge.validation.sample import fold_hash  # noqa: PLC0415

    rows = pd.read_parquet(_gate_root() / f"fold{fold}.parquet")
    recorded = str(load_config("validation")["folds"]["fold_sha256"][fold])
    got = fold_hash(rows.drop(columns="fold", errors="ignore"))
    if got != recorded:
        msg = f"fold {fold}: sha256 {got} differs from the frozen {recorded}"
        raise typer.BadParameter(msg)
    return rows


@app.command("gate-prepare")
@locked(_gate_root)
def gate_prepare_command(
    *, fold: Annotated[int, typer.Option(help="Frozen fold index (0 is the first attempt).")] = 0
) -> None:
    """Write the gate campaign's star list for one frozen fold (P3.3), hash checked.

    ``<gate>/selection.parquet``: one row per star with its TESScut placements
    and product sectors from the frozen pool checks, in the columns the fetch,
    the bases and the search jobs read.
    """
    root = _gate_root()
    rows = _frozen_fold(fold)
    checks = pd.read_parquet(root / "pool_checks.parquet").set_index("tic_id")
    record_run(root, f"gate-prepare --fold {fold}")
    stars = []
    for tic, group in rows.groupby("tic_id", sort=True):
        check = checks.loc[int(str(tic))]
        ccds = [[int(v) for v in c] for c in check["observed_ccds"]]
        stars.append(
            {
                "tic_id": int(str(tic)),
                "ra_deg": float(group["ra_deg"].iloc[0]),
                "dec_deg": float(group["dec_deg"].iloc[0]),
                "tmag": float(group["tmag"].iloc[0]),
                "observed_ccds": ccds,
                "observed_sectors": sorted({c[0] for c in ccds}),
                "products": str(check["products"]),
                "fold": fold,
                "n_objects": len(group),
                "selected": True,
            }
        )
    pd.DataFrame(stars).to_parquet(root / "selection.parquet", index=False)
    typer.echo(f"fold {fold}: {len(stars)} stars, {len(rows)} objects")


def _provenance_of(path: str) -> Any:  # noqa: ANN401 - golge.data.readers.FileProvenance
    from datetime import datetime  # noqa: PLC0415

    from golge.data.readers import FileProvenance  # noqa: PLC0415

    file = Path(path)
    record = json.loads(file.with_name(file.name + ".provenance.json").read_text(encoding="utf-8"))
    return FileProvenance(
        file,
        str(record["source_url"]),
        str(record["sha256"]),
        datetime.fromisoformat(str(record["retrieved_utc"])),
    )


def _bases_needs(priority: list[str]) -> dict[tuple[int, int, int], list[int]]:
    """Return the QLP CCD-sectors the gate and injection stars need, with their stars."""
    from golge.cotrend.stream_bases import fetched_keys, predicted_keys  # noqa: PLC0415

    needs: dict[tuple[int, int, int], list[int]] = {}
    for name in ("gate", "injection"):
        root = campaign_dir(name)
        if not (root / "selection.parquet").is_file():
            continue
        selected = _selected(root)
        fetched = {
            int(p.name[3:].split("_")[0])
            for p in (root / "lightcurves").glob("tic*_segments.parquet")
        }
        parts = [fetched_keys(root / "lightcurves", priority)]
        waiting = selected[~selected["tic_id"].astype(int).isin(fetched)]
        if "products" in waiting:
            parts.append(predicted_keys(waiting, priority))
        for part in parts:
            for key, tics in part.items():
                needs.setdefault(key, []).extend(tics)
    return {k: sorted(set(v)) for k, v in needs.items()}


def _bases_exclusions(
    cotrend: dict[str, Any],
) -> tuple[set[int], dict[int, tuple[float, float]]]:
    """Return the stars no basis may use (campaigns, gate pool, injection) and star positions."""
    from golge.cotrend.sample import campaign_tics  # noqa: PLC0415

    exclude = campaign_tics([campaign_dir(n) for n in cotrend["sample"]["exclude_campaigns"]])
    exclude |= {int(t) for t in pd.read_parquet(_gate_root() / "pool.parquet")["tic_id"]}
    positions: dict[int, tuple[float, float]] = {}
    for name in ("gate", "injection"):
        path = campaign_dir(name) / "selection.parquet"
        if path.is_file():
            table = pd.read_parquet(path)
            exclude |= {int(t) for t in table["tic_id"]}
            positions.update(
                {
                    int(t): (float(r), float(d))
                    for t, r, d in zip(
                        table["tic_id"], table["ra_deg"], table["dec_deg"], strict=True
                    )
                }
            )
    return exclude, positions


def _bases_build(
    work: Path, needs: dict[tuple[int, int, int], list[int]]
) -> tuple[set[tuple[int, int, int]], int]:
    """Return the CCD-sectors that get a basis under option (b), and the star minimum.

    Option (b) (operator decision 2026-11-21, configs/validation.toml
    [bases]): only CCD-sectors with at least min_stars gate or injection
    stars get a basis. The policy is frozen once both star lists exist;
    until then the CCD-sectors over the limit are built (counts only grow).
    """
    from golge.cotrend.stream_bases import (  # noqa: PLC0415
        build_set,
        freeze_policy,
        key_name,
        load_policy,
    )

    min_stars = int(load_config("validation")["bases"]["min_stars"])
    if (campaign_dir("injection") / "selection.parquet").is_file():
        policy = freeze_policy(work, needs, min_stars)
        # With the addenda frozen for later star lists (policy_<name>.json).
        merged = load_policy(work) or policy
        build = {k for k in needs if key_name(k) in set(merged["build"])}
        typer.echo(
            f"basis policy frozen: {len(build)} to build, sha256 {policy['sha256']}, "
            f"addenda {merged.get('addenda', [])}"
        )
        return build, min_stars
    return build_set(needs, min_stars), min_stars


@app.command("gate-bases")
@locked(_gate_bases_root)
def gate_bases_command(
    *, limit: Annotated[int | None, typer.Option(help="Stop after this many CCD-sectors.")] = None
) -> None:
    """Build the cotrending bases the gate and injection stars need, by streaming (option a).

    Configuration as adopted (``golge.cotrend.stream_bases``); bases go to the
    directory the search reads. Resumable: a CCD-sector with a basis or a
    recorded decision is skipped. Raw files are deleted once compacted or
    looked up, and the cache is kept under ``[disk] raw_budget_gb``.
    """
    from golge.config import search_config_hash  # noqa: PLC0415
    from golge.cotrend.confirm import basis_job, cone_rows, split_roles, tile_query  # noqa: PLC0415
    from golge.cotrend.sample import fetch_sample, header_ccds  # noqa: PLC0415
    from golge.cotrend.stage2 import find_stars  # noqa: PLC0415
    from golge.cotrend.stream_bases import (  # noqa: PLC0415
        build_key,
        keep_under_budget,
        key_name,
        order,
        release_looked_up,
        status,
    )
    from golge.data.compact import write_ccd_sector  # noqa: PLC0415
    from golge.data.stream import budget_bytes, release  # noqa: PLC0415

    work = _gate_bases_root()
    record_run(work, "gate-bases")
    data = data_dir()
    cotrend, runtime = load_config("cotrend"), load_config("runtime")
    cfg = {**cotrend["study"], **cotrend["confirm"]}
    apply_cfg = cotrend["apply"]
    bases_dir = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    pause = float(runtime["campaign"]["mast_min_interval_s"])
    threads = int(runtime["cotrend"]["aws_threads"])
    needs = _bases_needs(list(load_config("search")["stitch"]["priority"]))
    pd.DataFrame(
        [
            {"sector": k[0], "camera": k[1], "ccd": k[2], "n_stars": len(v), "stars": v}
            for k, v in needs.items()
        ]
    ).to_parquet(work / "needs.parquet", index=False)
    # Decisions of the adoption run (ADR 0005 configuration) stand: a pilot
    # CCD-sector it left uncotrended is not drawn again.
    decided = [work, _adopt_root()]
    build, min_stars = _bases_build(work, needs)
    pending = [k for k in order(needs) if k in build and status(k, bases_dir, decided) == "pending"]
    typer.echo(f"{len(needs)} CCD-sectors needed, {len(pending)} pending")
    _, positions = _bases_exclusions(cotrend)
    lookup = work / "ccd_header_lookup.parquet"
    need = int(cfg["basis_cap"]) + int(cfg["retention_stars"])
    digest = search_config_hash()

    def draw(key: tuple[int, int, int]) -> pd.DataFrame:
        # Read again for every CCD-sector: injection stars selected while this
        # command runs are excluded from the bases drawn after their selection.
        exclude, _ = _bases_exclusions(cotrend)
        centre = positions[min(t for t in needs[key] if t in positions)]
        candidates = cone_rows(
            centre,
            float(cotrend["stage2"]["cone_radius_deg"]),
            float(runtime["cotrend"]["cone_tile_deg"]),
            tile_query([key[0]], work / "tiles", pause),
            threads=int(runtime["cotrend"]["tile_threads"]),
        )
        candidates = candidates[~candidates["tic_id"].astype(int).isin(exclude)]
        chosen = find_stars(
            candidates[["tic_id", "ra_deg", "dec_deg", "sector", "obsid"]],
            {key: need},
            lambda batch: header_ccds(batch, lookup, pause, threads),
            float(cfg["lookup_factor"]),
            int(cfg["seed"]),
        )
        return split_roles(chosen, int(cfg["retention_stars"]), int(cfg["seed"]) + 1)

    def run(key: tuple[int, int, int], sample: pd.DataFrame) -> dict[str, Any]:
        basis = sample[sample["role"] == "basis"].sort_values("tic_id")
        kept = sample[sample["role"] == "retention"].sort_values("tic_id")
        provenances = [_provenance_of(str(p)) for p in [*basis["path"], *kept["path"]]]
        cadences, files = write_ccd_sector(key, provenances, data / "compact" / "qlp")
        summary = basis_job(
            {
                "sector": key[0],
                "camera": key[1],
                "ccd": key[2],
                "basis_paths": [str(p) for p in basis["path"]],
                "retention_paths": [str(p) for p in kept["path"]],
                "compact": [str(cadences), str(files)],
                "cfg": cfg,
                "out_dir": str(work / "retention"),
                "bases_dir": str(bases_dir),
                "config_hash": digest,
                "run_id": CURRENT_RUN_ID.get(),
            }
        )
        release(provenances, files, data)
        # The basis, the retention table and the compact file list (names and
        # sha256) stay; the cadence table is re-derivable from the manifest
        # and is not kept (ADR 0006).
        cadences.unlink()
        return summary

    for count, key in enumerate(pending[:limit], start=1):
        started = time.monotonic()
        steps = (draw, lambda plan: fetch_sample(plan, pause, threads), run)
        summary = build_key(key, steps, cfg, work)
        freed = len(release_looked_up(data, lookup, [key[0]]))
        evicted = keep_under_budget(data, budget_bytes())
        typer.echo(
            f"{count}/{len(pending)} {key_name(key)} ({len(needs[key])} stars): "
            f"basis {summary['basis']}, n_basis {summary['n_basis']}, "
            f"retention measurable {summary['retention_measurable']}; "
            f"{freed} looked-up files released, {evicted} evicted, "
            f"{time.monotonic() - started:.0f} s"
        )
    statuses = {k: status(k, bases_dir, decided) for k in needs if k in build}
    typer.echo(
        f"status: {sum(s == 'basis' for s in statuses.values())} with a basis, "
        f"{sum(s == 'none' for s in statuses.values())} without, "
        f"{sum(s == 'pending' for s in statuses.values())} pending; "
        f"{len(needs) - len(build)} stay uncotrended (fewer than {min_stars} stars)"
    )


def _injection_root() -> Path:
    return campaign_dir("injection")


def _tglc_lookup(root: Path, chosen: pd.DataFrame) -> dict[int, list[tuple[str, str]]]:
    """Return the TGLC script addresses of the chosen stars, from a lookup made for them.

    The target-list check and the script lookup are reused only when they
    cover exactly these stars (gate fold 1 post-mortem, b3: fold 1 reused
    fold 0's files); otherwise they are made again.
    """
    lists_path = root / "tglc_target_lists.parquet"
    # A stored lookup is reused only when it was made for these stars (gate
    # fold 1 post-mortem, b3: fold 1 reused fold 0's files).
    first, last = load_config("endpoints")["tglc"]["target_list_sectors"]
    listable = chosen[chosen["gaia_dr3_id"].notna()]
    needed = needed_pairs(
        [int(t) for t in listable["tic_id"]],
        [[int(s) for s in v] for v in listable["observed_sectors"]],
        int(first),
        int(last),
    )

    def checked() -> set[tuple[int, int]]:
        if not lists_path.is_file():
            return set()
        lists = pd.read_parquet(lists_path, columns=["tic_id", "sector"])
        return set(zip(lists["tic_id"].astype(int), lists["sector"].astype(int), strict=True))

    if not lists_cover(checked(), needed):
        _tglc_lists_at(root)
        if not lists_cover(checked(), needed):
            msg = "the TGLC target-list check does not cover the selected stars"
            raise typer.BadParameter(msg)
    # The script lookup reads the large official TGLC download scripts and
    # takes hours; its result is kept with its star list, so a resumed fetch
    # of the same stars does not repeat it.
    urls_path = root / "tglc_bulk_urls.json"
    tics = {int(t) for t in chosen["tic_id"]}
    stored = json.loads(urls_path.read_text(encoding="utf-8")) if urls_path.is_file() else None
    found = stored_urls(stored, tics)
    if found is not None:
        extra = found
    else:
        extra = tglc_bulk_urls(chosen, pd.read_parquet(lists_path))
        partial = urls_path.with_name(urls_path.name + ".partial")
        partial.write_text(
            json.dumps({"stars": sorted(tics), "urls": {str(t): v for t, v in extra.items()}}),
            encoding="utf-8",
        )
        partial.replace(urls_path)
    return extra


def _validation_fetch(root: Path) -> None:
    """Fetch a validation campaign's stars as the campaign fetch does (P3.2, P3.3).

    The same steps as the pilot: Gaia DR2 from the TIC, the DR3 match, the
    official TGLC target lists for Sectors 12-55, then every selected star's
    QLP, TESS-SPOC and TGLC light curves (FFI products only). Resumable: a
    star whose tables exist is not fetched again.
    """
    from golge.campaign.select import id_column  # noqa: PLC0415

    path = root / "selection.parquet"
    selection = pd.read_parquet(path)
    if "gaia_dr2_id" not in selection:
        rows = tic_from_config().fetch_by_ids([int(t) for t in selection["tic_id"]]).to_pandas()
        gaia = dict(zip(rows["ID"].astype(int), rows["GAIA"], strict=True))
        selection["gaia_dr2_id"] = id_column([gaia.get(int(t)) for t in selection["tic_id"]])
        selection.to_parquet(path, index=False)
    if "gaia_dr3_id" not in pd.read_parquet(path):
        try:
            _match_gaia_at(root, None)
        except (OSError, requests.RequestException, EndpointError) as error:
            # configs/catalogs.toml [gaia]: ARI Heidelberg is the documented
            # fallback; Phase 1b found it identical to ESA on every column used
            # (docs/reports/p1b-gaia-archives.md). The endpoint is recorded.
            typer.echo(f"Gaia ESA archive failed ({type(error).__name__}); using gaia_ari")
            _match_gaia_at(root, "gaia_ari")
    chosen = _selected(root)
    extra = _tglc_lookup(root, chosen)
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    log_path = root / "fetch_log.parquet"
    done = pd.read_parquet(log_path) if log_path.is_file() else pd.DataFrame()
    todo = [
        int(t)
        for t in chosen["tic_id"]
        if not (root / "lightcurves" / f"tic{int(t)}_segments.parquet").is_file()
    ]
    typer.echo(f"{len(chosen)} stars, {len(todo)} to fetch")
    rows_out = []
    for count, tic in enumerate(todo, start=1):
        started = time.monotonic()
        result = fetch_star(tic, root / "lightcurves", extra.get(tic, []))
        time.sleep(max(0.0, pause - (time.monotonic() - started)))
        rows_out.append(
            {
                "tic_id": result.tic_id,
                "segments": result.segments,
                "points": result.points,
                "products": ",".join(result.products),
                "failures": "; ".join(result.failures),
                "fetch_s": result.fetch_s,
                "normalise_s": result.normalise_s,
            }
        )
        if count % 20 == 0 or count == len(todo):
            pd.concat([done, pd.DataFrame(rows_out)], ignore_index=True).to_parquet(
                log_path, index=False
            )
            typer.echo(f"fetched {count} of {len(todo)}")


@app.command("gate-fetch")
@locked(_gate_root)
def gate_fetch_command() -> None:
    """Fetch the gate stars' light curves (``gate-prepare`` first)."""
    root = _gate_root()
    record_run(root, "gate-fetch")
    _validation_fetch(root)


@app.command("injection-fetch")
@locked(_injection_root)
def injection_fetch_command() -> None:
    """Fetch the injection stars' light curves (``injection-select`` first)."""
    root = _injection_root()
    record_run(root, "injection-fetch")
    _validation_fetch(root)


def _basis_star_tics() -> set[int]:
    """Return every star drawn as a cotrending basis or retention star so far."""
    cotrend = campaign_dir("cotrend")
    tics: set[int] = set()
    tables = [*cotrend.rglob("sample.parquet"), *cotrend.rglob("*_plan.parquet")]
    for path in tables:
        columns = pd.read_parquet(path, columns=None).columns
        if "tic_id" in columns:
            tics |= {int(t) for t in pd.read_parquet(path, columns=["tic_id"])["tic_id"]}
    return tics


@app.command("injection-select")
@locked(_injection_root)
def injection_select_command() -> None:
    """Draw the P3.2 injection stars by the pilot selection rules (configs/validation.toml).

    Held out: pilot, benchmark and ADR 0005 test stars, the gate pool, and
    every cotrending basis or retention star recorded so far.
    """
    from golge.cotrend.sample import campaign_tics  # noqa: PLC0415

    root = _injection_root()
    if (root / "selection.parquet").is_file():
        typer.echo("the injection stars are already drawn (selection.parquet); not redone")
        return
    cfg = load_config("validation")["injection"]
    selection = load_config("selection")
    sample = {
        **selection["sample"],
        "name": "injection",
        "per_bin": int(cfg["stars_per_tmag_bin"]),
        "max_tested_per_bin": int(cfg["selection_max_tested_per_bin"]),
        "seed": int(cfg["selection_seed"]),
        "field_radius_deg": float(cfg["selection_radius_deg"]),
        "tile_deg": float(cfg["selection_tile_deg"]),
    }
    rules = {**selection, "sample": sample}
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    hawthorn_tics = {int(t) for t in read_table("hawthorn2024")["tic_id"]}
    held_out = campaign_tics(
        [
            campaign_dir(selection["sample"]["name"]),
            campaign_dir("benchmark"),
            campaign_dir("cotrend") / "confirm" / "stars",
        ]
    )
    held_out |= {int(t) for t in pd.read_parquet(_gate_root() / "pool.parquet")["tic_id"]}
    held_out |= _basis_star_tics()
    pool = candidate_pool(tic_from_config(), rules)
    pool = pool[~pool["ID"].astype(int).isin(held_out)].reset_index(drop=True)
    typer.echo(f"TIC pool: {len(pool)} stars after holding out {len(held_out)}")
    # Each star's evaluation is kept as it is made (one JSON line), so a run
    # stopped by a MAST outage resumes where it stopped.
    progress = root / "selection_progress.jsonl"
    done = (
        {
            int(r["tic_id"]): r
            for r in (json.loads(x) for x in progress.read_text(encoding="utf-8").splitlines())
        }
        if progress.is_file()
        else {}
    )

    def keep(record: dict[str, Any]) -> None:
        with progress.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, default=str) + "\n")

    typer.echo(f"{len(done)} stars evaluated earlier")
    evaluated = select(
        pool, selection=rules, dates=dates, hawthorn_tics=hawthorn_tics, resume=(done, keep)
    )
    product_columns = {
        "QLP": "sectors_qlp",
        "TESS-SPOC": "sectors_tess_spoc",
        "TGLC": "sectors_tglc",
    }
    evaluated["products"] = [
        json.dumps(
            {
                product: [int(s) for s in row.get(column, [])]
                if isinstance(row.get(column), (list, np.ndarray))
                else []
                for product, column in product_columns.items()
            }
        )
        for row in evaluated.to_dict("records")
    ]
    evaluated["config_hash"] = record_run(root, "injection-select")
    evaluated.to_parquet(root / "selection.parquet", index=False)
    chosen = evaluated[evaluated["selected"]]
    typer.echo(
        f"tested {len(evaluated)}, selected {len(chosen)}; per bin "
        f"{chosen['tmag_bin'].value_counts().sort_index().to_dict()}"
    )


def _validation_jobs(root: Path) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    """Return the search jobs of a validation campaign's ready stars and every star's status.

    Ready: fetched, and every QLP CCD-sector it is searched in decided
    (``golge.validation.run``). The pilot's veto intervals apply, as for the
    benchmark (they mark bad times per CCD, calibrated on the pilot). Each
    job reads the campaign's own copy of the bases, and its hash covers the
    search configuration, the veto intervals and its own bases.
    """
    from golge.cotrend.stream_bases import load_policy  # noqa: PLC0415
    from golge.validation.run import bases_tag, readiness, stage_bases, star_keys  # noqa: PLC0415

    priority = list(load_config("search")["stitch"]["priority"])
    apply_cfg = load_config("cotrend")["apply"]
    source = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    decided = [_gate_bases_root(), _adopt_root()]
    # The frozen option (b) basis policy; QLP stars wait for it.
    policy = load_policy(_gate_bases_root())
    pilot_veto = campaign_dir(load_config("selection")["sample"]["name"]) / "veto_intervals.parquet"
    veto = root / "veto_intervals.parquet"
    if pilot_veto.is_file() and not veto.is_file():
        shutil.copy2(pilot_veto, veto)
    selected = _selected(root)
    rows, keys_of = [], {}
    for tic in (int(t) for t in selected["tic_id"]):
        path = root / "lightcurves" / f"tic{tic}_segments.parquet"
        if not path.is_file():
            rows.append({"tic_id": tic, "state": "not fetched", "keys": "{}"})
            continue
        keys = star_keys(pd.read_parquet(path), priority)
        ready, states = readiness(keys, source, decided, policy)
        rows.append(
            {"tic_id": tic, "state": "ready" if ready else "waiting", "keys": json.dumps(states)}
        )
        if ready:
            keys_of[tic] = keys
    stage_bases([k for keys in keys_of.values() for k in keys], source, root / "bases")
    jobs = search_jobs(root, selected[selected["tic_id"].astype(int).isin(keys_of)], ["observed"])
    digest = _validation_digest(root, "observed")
    switch = {
        "enabled": bool(apply_cfg["enabled"]),
        "products": list(apply_cfg["products"]),
        "bases_path": str(root / "bases"),
    }
    for job in jobs:
        job["config_hash"] = digest
        job["bases_tag"] = bases_tag(keys_of[int(job["tic_id"])], root / "bases")
        job["cotrend_apply"] = switch
    return jobs, pd.DataFrame(rows)


def _validation_digest(root: Path, variant: str) -> str:
    """Return the run hash of a validation campaign's jobs of one variant.

    One hash per run (golge.campaign.runner): configuration, veto and the
    per-star bases rule; each star's own bases are fixed once it is ready (a
    basis is never rewritten) and travel as its bases_tag, which the search
    writes into the star's summary. The configuration part is the current
    search hash, or the one pinned for this campaign and variant in
    configs/run_overrides.toml ([[pin]], each with its reason).
    """
    from golge.campaign.consistency import pinned_search_hash  # noqa: PLC0415
    from golge.config import search_config_hash  # noqa: PLC0415

    base = pinned_search_hash(root.name, variant) or search_config_hash()
    veto = root / "veto_intervals.parquet"
    if veto.is_file():
        veto_sha = hashlib.sha256(veto.read_bytes()).hexdigest()
        base = hashlib.sha256(f"{base}|veto:{veto_sha}".encode()).hexdigest()
    return hashlib.sha256(f"{base}|bases:per-star (golge.validation.run)".encode()).hexdigest()


def _validation_search(root: Path) -> None:
    """Search every ready star of a validation campaign not yet searched (resumable)."""
    from golge.search.pipeline import search_star  # noqa: PLC0415

    jobs, states = _validation_jobs(root)
    states.to_parquet(root / "search_status.parquet", index=False)
    outcomes = run_jobs(
        search_star, jobs, root / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    failed = [o for o in outcomes if o["status"] != "done"]
    counts = states["state"].value_counts().to_dict()
    typer.echo(
        f"stars: {counts}; {len(jobs)} ready jobs, {len(outcomes)} run now, {len(failed)} failed"
    )
    if failed:
        raise typer.Exit(code=1)


@app.command("gate-search")
@locked(_gate_root)
def gate_search_command() -> None:
    """Search the gate stars whose QLP CCD-sectors are decided (P3.3); no statistic is computed."""
    root = _gate_root()
    record_run(root, "gate-search")
    _validation_search(root)


@app.command("injection-search")
@locked(_injection_root)
def injection_search_command() -> None:
    """Search the injection stars' observed light curves once their CCD-sectors are decided."""
    root = _injection_root()
    record_run(root, "injection-search")
    _validation_search(root)


def _own_basis_stars(root: Path) -> dict[tuple[int, int, int], set[int]]:
    """Return, per CCD-sector, the stars drawn as its basis or retention stars."""
    out: dict[tuple[int, int, int], set[int]] = {}
    tables = [
        *(_gate_bases_root() / "retention").glob("*_plan.parquet"),
        _adopt_root() / "sample.parquet",
    ]
    for path in tables:
        if not path.is_file():
            continue
        frame = pd.read_parquet(path, columns=["tic_id", "sector", "camera", "ccd"])
        for (s, c, d), group in frame.groupby(["sector", "camera", "ccd"]):
            key = (int(str(s)), int(str(c)), int(str(d)))
            out.setdefault(key, set()).update(int(t) for t in group["tic_id"])
    del root
    return out


def _injection_results(
    root: Path, jobs: list[dict[str, Any]], cfg: dict[str, Any], stars: Mapping[int, Any]
) -> pd.DataFrame:
    """Return one row per injection of ``jobs`` with its recovery and reporting bins (synthetic).

    Recovery by promoted TCEs only (``golge.validation.injection.recovery_detail``).
    ``n_covered`` counts the injected epochs covered by good cadences
    (``[injection] duo_epoch_coverage``) and ``covered_class`` bins it. A duo
    drawn on the data carries ``pair``: the threshold keys of its two events
    (product, and "uncotrended" where its sector was not cotrended).
    """
    from golge.search.pipeline import threshold_key  # noqa: PLC0415
    from golge.validation.injection import recovery  # noqa: PLC0415

    def read_tces(job: Mapping[str, Any]) -> pd.DataFrame:
        path = Path(str(job["out_dir"])) / f"tic{int(job['tic_id'])}_tces.parquet"
        return pd.read_parquet(path) if path.is_file() else pd.DataFrame()

    rules = {
        "fraction": float(cfg["match_duration_fraction"]),
        "alias_rel_tolerance": float(
            load_config("validation")["gate"]["alias_period_rel_tolerance"]
        ),
        "min_coverage": float(cfg["duo_epoch_coverage"]),
    }
    results = recovery(jobs, read_tces, rules, lambda tic: stars[tic].coverage)
    if not len(results):
        return results
    # Reporting bins only (no threshold): Tmag bin of the selection,
    # log period and radius-ratio bins over the injected ranges.
    tmag_bin = dict(
        zip(_selected(root)["tic_id"].astype(int), _selected(root)["tmag_bin"], strict=True)
    )
    results["tmag_bin"] = results["tic_id"].astype(int).map(tmag_bin)
    results["period_bin"] = pd.cut(
        results["period_days"], [20, 50, 100, 200, 500, 1000], include_lowest=True
    ).astype(str)
    results["k_bin"] = pd.cut(
        results["radius_ratio"], [0.02, 0.05, 0.1, 0.2], include_lowest=True
    ).astype(str)
    # Classes of covered epochs: 0, 1, 2 and "3+" (three is what a periodic search needs).
    results["covered_class"] = [
        "3+" if n >= PERIODIC_MIN_EPOCHS else str(int(n)) for n in results["n_covered"]
    ]
    products = [str(q) for q in load_config("cotrend")["apply"]["products"]]
    by_key = {(int(j["tic_id"]), str(j["variant"])): j for j in jobs}
    pairs = []
    for row in results.to_dict("records"):
        if "sector_1" not in row or not np.isfinite(row["sector_1"]):
            pairs.append("")
            continue
        job = by_key[int(row["tic_id"]), str(row["variant"])]
        summary = json.loads(
            (Path(str(job["out_dir"])) / f"tic{int(row['tic_id'])}_summary.json").read_text(
                encoding="utf-8"
            )
        )
        cotrend = {"products": products, "sectors": set(summary.get("cotrended_sectors", []))}
        product_of = stars[int(row["tic_id"])].product_by_sector
        keys = sorted(
            threshold_key(product_of[int(row[c])], int(row[c]), cotrend)
            for c in ("sector_1", "sector_2")
        )
        pairs.append(" + ".join(keys))
    results["pair"] = pairs
    return results


PERIODIC_MIN_EPOCHS = 3
COMPLETENESS_GROUPS = (
    ["mode"],
    ["mode", "tmag_bin"],
    ["mode", "period_bin", "k_bin"],
    ["mode", "covered_class"],
)
DUO_GROUPS = (["pair"], ["pair", "k_bin"])
DUO_OUTCOMES = ("recovered", "alias_contained", "any_event_found")


def _completeness_tables(results: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Return the completeness tables, against covered epochs (operator decision 2026-12-01).

    An injection with no covered epoch cannot be found and leaves every
    denominator (counted by the caller); a duo needs both its epochs covered.
    Duos drawn on the data are also tabulated by product pair, for each of
    "recovered" (a promoted duo TCE on both epochs), "alias_contained" and
    "any_event_found".
    """
    from golge.validation.injection import completeness  # noqa: PLC0415

    need = np.where(results["mode"] == "duo", 2, 1)
    testable = results[results["n_covered"] >= need]
    tables = {"_".join(by): completeness(testable, by) for by in COMPLETENESS_GROUPS}
    duos = testable[(testable["mode"] == "duo") & (testable["pair"] != "")]
    if len(duos):
        for by in DUO_GROUPS:
            parts = []
            for outcome in DUO_OUTCOMES:
                part = completeness(duos.assign(recovered=duos[outcome]), by)
                part.insert(len(by), "outcome", outcome)
                parts.append(part)
            tables["duo_" + "_".join(by)] = pd.concat(parts, ignore_index=True)
    return tables


def _injection_report(
    root: Path, jobs: list[dict[str, Any]], cfg: dict[str, Any], stars: Mapping[int, Any]
) -> None:
    """Write the injection recovery table and completeness maps (all labelled synthetic)."""
    results = _injection_results(root, jobs, cfg, stars)
    results.to_parquet(root / "injection_recovery.parquet", index=False)
    if len(results):
        for name, table in _completeness_tables(results).items():
            table.to_parquet(root / f"completeness_{name}.parquet", index=False)
            typer.echo(table.to_string())
        uncovered = results[results["n_covered"] == 0].groupby("mode").size().to_dict()
        typer.echo(f"injections with no covered epoch (outside every denominator): {uncovered}")


@dataclasses.dataclass(frozen=True, slots=True)
class InjectionStar:
    """What the injection report needs of a star: its good cadences and products."""

    coverage: Any
    product_by_sector: dict[int, str]


def _star_coverage(job: Mapping[str, Any], cfgs: tuple[Any, Any]) -> InjectionStar:
    """Return a star's good cadences (first-pass masks of the observed curve) with their seasons."""
    from golge.detrend.masks import build_masks  # noqa: PLC0415
    from golge.search.periodic import seasons  # noqa: PLC0415
    from golge.search.pipeline import sector_spans_btjd  # noqa: PLC0415
    from golge.search.stitch import load_star  # noqa: PLC0415
    from golge.validation.injection import Coverage  # noqa: PLC0415

    search_cfg, detrend_cfg = cfgs
    lc = load_star(
        Path(job["lightcurve_dir"]), int(job["tic_id"]), search_cfg["stitch"]["priority"]
    )
    veto = {int(k): [tuple(v) for v in values] for k, values in job.get("veto", {}).items()}
    good = build_masks(lc, detrend_cfg["masks"], detrend_cfg["outliers"], veto).good
    spans = sector_spans_btjd(load_config("tess_sectors"))
    groups = seasons(
        {s: spans[s][0] for s in lc.sectors() if s in spans},
        float(search_cfg["stitch"]["season_gap_days"]),
    )
    season_of = {s: i for i, group in enumerate(groups) for s in group}
    keep = good & np.isin(lc.sector, list(season_of))
    order = np.argsort(lc.time[keep])
    coverage = Coverage(
        time=lc.time[keep][order],
        cadence_days=lc.cadence_s[keep][order] / 86400.0,
        sector=lc.sector[keep][order],
        season=np.array([season_of[int(s)] for s in lc.sector[keep][order]]),
    )
    return InjectionStar(coverage, {int(k): str(v) for k, v in lc.product_by_sector().items()})


def _injection_jobs(
    root: Path,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, Any], dict[int, InjectionStar]]:
    """Return the injection-recovery jobs, the dropped counts, the config and the stars' coverage.

    Each job carries the run hash of its variant (``_validation_digest``):
    the periodic and single jobs keep the hash they ran under, pinned in
    configs/run_overrides.toml, and the duos drawn on the data their own.
    """
    from golge.catalog import claret  # noqa: PLC0415
    from golge.search.pipeline import _t14_max, stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import (  # noqa: PLC0415
        Star,
        build_jobs,
        min_gap_days,
        run_time_drops,
    )
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        star_parameters,
    )
    from golge.validation.run import star_keys  # noqa: PLC0415

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    cfg, ld_cfg = validation["injection"], validation["limb_darkening"]
    priority = list(load_config("search")["stitch"]["priority"])
    base_jobs, _ = _validation_jobs(root)
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    own = _own_basis_stars(root)
    # Stars left out for run time (operator decision; operational, counted and reported).
    slow = run_time_drops(load_config("runtime"))
    stars, kept_jobs = {}, []
    covered: dict[int, InjectionStar] = {}
    dropped = {
        "no limb darkening": 0,
        "in its own basis": 0,
        "dropped for run time": 0,
        "no duo injection: one season": 0,
    }
    cfgs = (load_config("search"), detrend_cfg)
    t14_max = 0.0
    for job in base_jobs:
        tic = int(job["tic_id"])
        if tic in slow:
            dropped["dropped for run time"] += 1
            continue
        segments = pd.read_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
        if any(tic in own.get(k, set()) for k in star_keys(segments, priority)):
            dropped["in its own basis"] += 1
            continue
        try:
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
        except LimbDarkeningError:
            dropped["no limb darkening"] += 1
            continue
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        t14_max = max(t14_max, _t14_max(stellar, detrend_cfg["window"]))
        radius_cm = float(stellar["radius_rsun"]) * 6.957e10
        density = float(stellar["mass_msun"]) * 1.98847e33 / (4.0 / 3.0 * np.pi * radius_cm**3)
        time_btjd = pd.read_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", columns=["time_btjd"]
        )["time_btjd"].to_numpy(dtype=float)
        covered[tic] = _star_coverage(job, cfgs)
        stars[tic] = Star(
            tic, time_btjd, density, (coefficients.u1, coefficients.u2), covered[tic].coverage
        )
        if np.unique(covered[tic].coverage.season).size < 2:  # noqa: PLR2004 - two seasons
            dropped["no duo injection: one season"] += 1
        kept_jobs.append(job)
    jobs = build_jobs(kept_jobs, stars, cfg, min_gap_days(cfg, detrend_cfg, t14_max))
    digests: dict[str, str] = {}
    for job in jobs:
        kind = str(job["variant"]).rsplit("-", 1)[0]
        if kind not in digests:
            digests[kind] = _validation_digest(root, str(job["variant"]))
        job["config_hash"] = digests[kind]
    typer.echo(f"{len(stars)} stars, {len(jobs)} injection jobs; dropped {dropped}")
    return jobs, dropped, dict(cfg), covered


@app.command("injection-run")
@locked(_injection_root)
def injection_run_command() -> None:
    """Run injection-recovery (P3.2) on the ready injection stars; labelled synthetic throughout.

    Per star: the grid of ``golge.validation.injection.build_jobs`` with the
    star's density (TIC radius and mass, the search's fallback) and its own
    Claret (2017) coefficients. Stars without Teff or log g get no
    coefficients and are skipped and counted; a star drawn into the basis of
    a CCD-sector it is searched in is dropped and counted
    (configs/validation.toml [injection]), as is a star listed in
    configs/runtime.toml [injection] drop_for_run_time. Writes the recovery table and the
    completeness maps; resumable.
    """
    from golge.search.pipeline import search_star  # noqa: PLC0415

    root = _injection_root()
    record_run(root, "injection-run")
    jobs, dropped, cfg, stars = _injection_jobs(root)
    plan = _workers()
    outcomes = []
    # One run per hash (golge.campaign.runner): the pinned periodic and
    # single jobs, then the duos drawn on the data.
    for digest in dict.fromkeys(str(j["config_hash"]) for j in jobs):
        group = [j for j in jobs if str(j["config_hash"]) == digest]
        outcomes += run_jobs(
            search_star, group, root / "manifest.duckdb", plan, attempt_id=CURRENT_RUN_ID.get()
        )
    failed = [o for o in outcomes if o["status"] != "done"]

    (root / "injection_dropped.json").write_text(json.dumps(dropped, indent=2), encoding="utf-8")
    _injection_report(root, jobs, cfg, stars)
    typer.echo(f"{len(outcomes)} jobs run now, {len(failed)} failed")
    if failed:
        raise typer.Exit(code=1)


PARTIAL = "partial, injection not complete"


@app.command("injection-interim")
def injection_interim_command(
    *,
    caption: Annotated[
        str, typer.Option(help="Caption of the preview figure (captions.json).")
    ] = f"Injection-recovery completeness: {PARTIAL} (synthetic)",
) -> None:
    """Write a partial completeness map from the finished injection jobs (labelled, synthetic).

    Reads the job manifest read-only, so it can run beside ``injection-run``.
    Writes to ``<injection>/interim/<utc>/``: the recovery table and the
    completeness tables of the jobs done so far, each labelled
    "partial, injection not complete", and the run time of every done job
    with its star's number of sectors. The preview figure goes to
    ``<data>/previews/`` with a Turkish caption in ``captions.json``.
    """
    import duckdb  # noqa: PLC0415

    root = _injection_root()
    jobs, dropped, cfg, stars = _injection_jobs(root)
    with duckdb.connect(str(root / "manifest.duckdb"), read_only=True) as connection:
        manifest = connection.execute(
            "SELECT tic_id, step, variant, seconds FROM manifest WHERE status = 'done'"
        ).df()
    done = {(int(t), str(v)) for t, v in zip(manifest["tic_id"], manifest["variant"], strict=True)}
    finished = [j for j in jobs if (int(j["tic_id"]), str(j["variant"])) in done]
    from datetime import UTC, datetime  # noqa: PLC0415

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = root / "interim" / stamp
    out.mkdir(parents=True, exist_ok=True)
    results = _injection_results(root, finished, cfg, stars)
    results["label"] = PARTIAL
    results.to_parquet(out / "injection_recovery.parquet", index=False)
    tables = _completeness_tables(results)
    for name, table in tables.items():
        table["label"] = PARTIAL
        table.to_parquet(out / f"completeness_{name}.parquet", index=False)
    sectors = {}
    for job in _validation_jobs(root)[0]:
        tic = int(job["tic_id"])
        segments = pd.read_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
        sectors[tic] = int(segments["sector"].nunique())
    manifest["n_sectors"] = manifest["tic_id"].astype(int).map(sectors)
    manifest.to_parquet(out / "job_seconds.parquet", index=False)
    summary = {
        "label": PARTIAL,
        "synthetic": True,
        "written_utc": stamp,
        "jobs_total": len(jobs),
        "jobs_done": len(finished),
        "stars_total": len({int(j["tic_id"]) for j in jobs}),
        "stars_with_done_jobs": len({int(j["tic_id"]) for j in finished}),
        "injections": len(results),
        "injections_with_no_covered_epoch": {
            str(k): int(v)
            for k, v in results[results["n_covered"] == 0].groupby("mode").size().items()
        },
        "dropped": dropped,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    name = interim_figure(tables["mode_period_bin_k_bin"], summary, caption)
    typer.echo(json.dumps({**summary, "out": str(out), "preview": name}, indent=2))
    for name in ("mode", "mode_covered_class", "duo_pair"):
        if name in tables:
            typer.echo(tables[name].to_string())


def interim_figure(table: pd.DataFrame, summary: Mapping[str, Any], caption: str) -> str:
    """Draw the partial completeness maps (period x radius ratio per mode); return the file name."""
    import matplotlib as mpl  # noqa: PLC0415

    mpl.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    def left(label: str) -> float:
        return float(label.strip("([").split(",")[0])

    modes = [m for m in ("periodic", "duo", "single") if m in set(table["mode"])]
    fig, axes = plt.subplots(
        1, len(modes), figsize=(5.6 * len(modes), 4.8), squeeze=False, layout="constrained"
    )
    image = None
    for ax, mode in zip(axes[0], modes, strict=True):
        part = table[table["mode"] == mode]
        periods = sorted(set(part["period_bin"]), key=left)
        ratios = sorted(set(part["k_bin"]), key=left)
        grid = np.full((len(ratios), len(periods)), np.nan)
        for row in part.to_dict("records"):
            i, j = ratios.index(row["k_bin"]), periods.index(row["period_bin"])
            grid[i, j] = row["fraction"]
            text = f"{row['fraction']:.2f}\nn={row['n']}"
            ax.text(j, i, text, ha="center", va="center", color="white", fontsize=8)
        image = ax.imshow(grid, vmin=0, vmax=1, origin="lower", cmap="cividis", aspect="auto")
        ax.set_xticks(range(len(periods)), periods, rotation=30, ha="right")
        ax.set_yticks(range(len(ratios)), ratios)
        ax.set_xlabel("period (d)")
        if ax is axes[0][0]:
            ax.set_ylabel("radius ratio")
        ax.set_title(mode)
    if image is not None:
        fig.colorbar(image, ax=list(axes[0]), label="recovered fraction", shrink=0.85)
    fig.suptitle(
        f"Injection-recovery completeness: {PARTIAL} (synthetic). "
        f"{summary['jobs_done']} of {summary['jobs_total']} jobs, {summary['written_utc']}"
    )
    previews = data_dir() / "previews"
    previews.mkdir(parents=True, exist_ok=True)
    name = "6_tamlik_kismi.png"
    fig.savefig(previews / name, dpi=130)
    plt.close(fig)
    captions_path = previews / "captions.json"
    captions = (
        json.loads(captions_path.read_text(encoding="utf-8")) if captions_path.is_file() else {}
    )
    captions[name] = f"{caption} ({summary['jobs_done']} / {summary['jobs_total']})"
    captions_path.write_text(json.dumps(captions, indent=2, ensure_ascii=False), encoding="utf-8")
    return name


def _gate_attempt(root: Path, fold: int, current: dict[str, str]) -> int:
    """Log the attempt before any result is read; a rerun under the same state reuses it."""
    from golge.validation.gate import log_attempt  # noqa: PLC0415

    path = root / "gate_attempts.jsonl"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            earlier = json.loads(line)
            if int(earlier["fold"]) == fold and earlier["state"] == current:
                return int(earlier["attempt"])
    return log_attempt(path, fold, current)


def _gate_fit_jobs(
    root: Path,
    objects: list[tuple[dict[str, Any], dict[str, Any] | None]],
    jobs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Return fit jobs of recovered archive-confirmed objects, and how many lack limb darkening."""
    from golge.catalog import claret  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        fit_prior,
        star_parameters,
    )

    cfg = load_config("validation")
    ld_cfg = cfg["limb_darkening"]
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    by_tic = {int(j["tic_id"]): j for j in jobs}
    out, no_ld = [], 0
    for index, (row, matched) in enumerate(objects):
        if row["component"] != "a" or matched is None:
            continue
        job = by_tic[int(row["tic_id"])]
        try:
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
        except LimbDarkeningError:
            no_ld += 1
            continue
        out.append(
            {
                **job,
                "step": "gate-fit",
                "variant": f"fit-{index:04d}",
                "tce": matched,
                "ld_prior": fit_prior(coefficients, ld_cfg),
                "fit_cfg": dict(cfg["fit"]),
                "fit_path": str(root / "fits" / f"object{index:04d}.json"),
            }
        )
    return out, no_ld


def _gate_z(
    rows: pd.DataFrame, fit_jobs: list[dict[str, Any]], parameters: list[str]
) -> tuple[dict[str, list[float]], dict[int, dict[str, float]]]:
    """Return the z-scores of the fitted objects: per parameter, and per object row."""
    from golge.validation.evaluate import z_rows  # noqa: PLC0415

    z_by: dict[str, list[float]] = {p: [] for p in parameters}
    by_object: dict[int, dict[str, float]] = {}
    for job in fit_jobs:
        fit = json.loads(Path(job["fit_path"]).read_text(encoding="utf-8"))
        if fit["status"] != "fitted":
            continue
        index = int(str(job["variant"]).split("-")[1])
        literature = {str(k): v for k, v in rows.iloc[index].to_dict().items()}
        by_object[index] = dict(z_rows(literature, fit))
        for name, value in by_object[index].items():
            z_by.setdefault(name, []).append(value)
    return z_by, by_object


@app.command("gate-evaluate")
@locked(_gate_root)
def gate_evaluate_command(
    *, fold: Annotated[int, typer.Option(help="Frozen fold index (0 is the first attempt).")] = 0
) -> None:
    """Run the validation gate's object matching and fits on one fold (P3.3), sealed.

    Refuses (exit 4) while any star of the fold lacks its search; nothing is
    computed or written. The attempt is logged before any TCE is read. The
    object table, the fit jobs and the fits go only into the attempt's sealed
    directory (``golge.validation.sealed``), marked complete when every fit job
    has ended; no statistic is computed or printed here. ``gate-report`` is the
    only command that reads them.
    """
    from golge.search.stitch import load_star  # noqa: PLC0415
    from golge.validation import sealed  # noqa: PLC0415
    from golge.validation.gate_run import fit_job, object_row  # noqa: PLC0415

    root = _gate_root()
    rows = _frozen_fold(fold)
    jobs, _ = _validation_jobs(root)
    out_dir = root / "search" / "observed"
    tics = sorted({int(t) for t in rows["tic_id"]})
    missing = [t for t in tics if not (out_dir / f"tic{t}_summary.json").is_file()]
    if missing or not jobs:
        typer.echo(
            f"{len(missing)} of {len(tics)} fold {fold} stars not searched yet; "
            "no gate statistic computed"
        )
        raise typer.Exit(code=4)
    record_run(root, f"gate-evaluate --fold {fold}")
    current = _gate_state(root, jobs, fold)
    attempt = _gate_attempt(root, fold, current)
    seal = sealed.sealed_dir(root, fold, attempt)
    typer.echo(f"attempt {attempt} on fold {fold} logged; outputs sealed in {seal}")
    search_cfg, cfg = load_config("search"), load_config("validation")
    priority = list(search_cfg["stitch"]["priority"])
    objects = []
    for obj in rows.to_dict("records"):
        tic = int(obj["tic_id"])
        lc = load_star(root / "lightcurves", tic, priority)
        tces_path = out_dir / f"tic{tic}_tces.parquet"
        tces = pd.read_parquet(tces_path) if tces_path.is_file() else pd.DataFrame()
        summary = json.loads((out_dir / f"tic{tic}_summary.json").read_text(encoding="utf-8"))
        objects.append(
            object_row({str(k): v for k, v in obj.items()}, lc, tces, summary, (search_cfg, cfg))
        )
    table = pd.DataFrame([r for r, _ in objects])
    fit_jobs, no_ld = _gate_fit_jobs(seal, objects, jobs)
    for job in fit_jobs:
        job["no_limb_darkening"] = no_ld
    sealed.write_inputs(seal, table, fit_jobs)
    outcomes = run_jobs(
        fit_job, fit_jobs, root / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    sealed.mark_complete(seal, outcomes, len(fit_jobs))
    typer.echo(f"attempt {attempt} complete; run gate-report --fold {fold}")


def _gate_state(root: Path, jobs: list[dict[str, Any]], fold: int) -> dict[str, str]:
    """Return the gate state (config, code and fold hashes) the attempt is logged under."""
    from golge.config import configs_dir  # noqa: PLC0415
    from golge.validation import gate  # noqa: PLC0415

    del root
    git_dir = os.environ.get("GOLGE_GIT_DIR")
    fold_sha = str(load_config("validation")["folds"]["fold_sha256"][fold])
    return gate.state(
        configs_dir().parent,
        str(jobs[0]["config_hash"]),
        fold_sha,
        Path(git_dir) if git_dir else None,
    )


def _joint_gate_verdict(
    result: dict[str, Any],
    table: pd.DataFrame,
    shared: list[bool],
    fits: tuple[dict[int, dict[str, float]], list[tuple[int, str]]],
) -> None:
    """Add the clean-subset gate and set the joint verdict (operator rule of 2026-12-02).

    ``shared``: per object of the fold, whether its host star was also in an
    earlier fold (the folds were split by object, not by host star). The
    primary computation is on all objects, as frozen; the clean subset leaves
    the shared hosts' objects out. The gate passes only if both pass; when
    the two differ the verdict is "inconclusive". Both are written.
    """
    from golge.validation import gate  # noqa: PLC0415
    from golge.validation.gate_run import joint_verdict, subset_gate  # noqa: PLC0415

    if len(shared) != len(table):
        msg = f"{len(table)} objects in the sealed table, {len(shared)} in the frozen fold"
        raise typer.BadParameter(msg)
    cfg = load_config("validation")["gate"]
    z_by_object, fit_status = fits
    clean = subset_gate(table, z_by_object, fit_status, [not s for s in shared], cfg)
    result["primary_verdict"] = gate.verdict(result)
    result["primary_passed"] = result["primary_verdict"] == "passed"
    result["clean_subset_without_hosts_of_earlier_folds"] = {
        "excluded_objects": int(sum(shared)),
        **clean,
    }
    result["verdict"] = joint_verdict(result["primary_verdict"], clean["verdict"])
    result["passed"] = result["verdict"] == "passed"


def _gate_v2_report(
    root: Path,
    fold: int,
    table: pd.DataFrame,
    fits: tuple[dict[int, dict[str, float]], list[tuple[int, str]]],
    shared: list[bool],
) -> dict[str, Any]:
    """Return the gate version 2 result of a fold (golge.validation.gate_run.v2_result).

    Reads the fold's injected-duo result (``gate-duo-injection``) when it
    exists; refuses (exit 6) when the duo test needs it and it does not.
    """
    from golge.validation.gate_run import v2_result  # noqa: PLC0415

    if len(shared) != len(table):
        msg = f"{len(table)} objects in the sealed table, {len(shared)} in the frozen fold"
        raise typer.BadParameter(msg)
    path = root / f"gate_fold{fold}_injected_duos.json"
    injected = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    try:
        return v2_result(
            table, fits[0], fits[1], shared, injected, load_config("validation")["gate"]
        )
    except ValueError as error:
        typer.echo(str(error))
        raise typer.Exit(code=6) from error


@app.command("gate-report")
@locked(_gate_root)
def gate_report_command(
    *, fold: Annotated[int, typer.Option(help="Frozen fold index of the attempt.")] = 0
) -> None:
    """Write the gate report of a complete attempt; the only reader of its sealed outputs.

    Refuses (exit 5) until ``gate-evaluate`` has marked the attempt complete.
    Writes ``gate_record.json`` and ``gate_fold<F>_report.json``, with every
    gate statistic also split by QLP cotrending category (no QLP, QLP
    cotrended, QLP uncotrended, QLP mixed; information only).
    """
    from golge.validation import gate, sealed  # noqa: PLC0415
    from golge.validation.gate_run import duo_rows, split_gate  # noqa: PLC0415

    root = _gate_root()
    rows = _frozen_fold(fold)
    earlier = {int(t) for f in range(fold) for t in _frozen_fold(f)["tic_id"]}
    jobs, _ = _validation_jobs(root)
    current = _gate_state(root, jobs, fold)
    attempt = _gate_attempt(root, fold, current)
    try:
        table, fit_jobs = sealed.open_sealed(sealed.sealed_dir(root, fold, attempt))
    except sealed.SealedError as error:
        typer.echo(str(error))
        raise typer.Exit(code=5) from error
    cfg = load_config("validation")
    z_by, z_by_object = _gate_z(rows, fit_jobs, list(cfg["gate"]["parameters"]))
    n_fitted = len(z_by_object)
    detectable = table[table["expected_detectable"].astype(bool)]
    fit_status = [
        (
            int(str(j["variant"]).split("-")[1]),
            str(json.loads(Path(j["fit_path"]).read_text(encoding="utf-8"))["status"]),
        )
        for j in fit_jobs
    ]
    shared = [int(t) in earlier for t in rows["tic_id"]]
    if int(cfg["gate"].get("version", 1)) >= 2:  # noqa: PLR2004 - gate version 2
        result = _gate_v2_report(root, fold, table, (z_by_object, fit_status), shared)
    else:
        result = gate.evaluate(
            list(detectable["recovered"].astype(bool)),
            {p: pd.Series(v, dtype=float) for p, v in z_by.items()},
            list(duo_rows(table, cfg["gate"])["duo_contained"].astype(bool)),
            cfg["gate"],
        )
        result["split_by_qlp_cotrending_information_only"] = split_gate(
            table, z_by_object, cfg["gate"]
        )
        result["convergence"] = gate.convergence(
            [(str(table.iloc[i]["qlp_category"]), status) for i, status in fit_status],
            cfg["gate"],
        )
        _joint_gate_verdict(result, table, shared, (z_by_object, fit_status))
    complete = json.loads(
        (sealed.sealed_dir(root, fold, attempt) / sealed.COMPLETE).read_text(encoding="utf-8")
    )
    result["counts"] = {
        "objects": len(table),
        "expected_detectable": len(detectable),
        "fit_jobs": len(fit_jobs),
        "fitted": n_fitted,
        "fit_failures": sum(n for s, n in complete["job_status"].items() if s != "done"),
        "no_limb_darkening": int(fit_jobs[0]["no_limb_darkening"]) if fit_jobs else 0,
        "duo_cases": int(table["duo_case"].astype(bool).sum()),
        "duo_cases_counted": len(duo_rows(table, cfg["gate"])),
        "duo_denominator": str(cfg["gate"]["duo_denominator"]),
    }
    gate.write_record(root / "gate_record.json", current, fold, attempt, result)
    (root / f"gate_fold{fold}_report.json").write_text(
        json.dumps(result, indent=2, default=float), encoding="utf-8"
    )
    typer.echo(
        json.dumps(
            {"verdict": result["verdict"], "passed": result["passed"], **result["counts"]},
            indent=2,
        )
    )


def _gate_duo_jobs(root: Path, fold: int) -> list[dict[str, Any]]:
    """Return the injected-duo jobs of a fold's stars (gate v2, proposal section 4).

    Per fetched and ready star of the fold: ``[gate] injected_duos_per_star``
    duos drawn on its data as ``draw_duos`` draws them (exactly two covered
    epochs in two seasons, no other epoch on the data; radius ratios of the
    injection grid), from the stream ``[injected_duo_seed, tic]``; one job
    per duo, searched alone with the campaign search, unchanged. Labelled
    synthetic.
    """
    from golge.catalog import claret  # noqa: PLC0415
    from golge.search.pipeline import stellar_parameters  # noqa: PLC0415
    from golge.validation.injection import Star, draw_duos, to_payload  # noqa: PLC0415
    from golge.validation.limb_darkening import (  # noqa: PLC0415
        ClaretModel,
        GridModel,
        LimbDarkeningError,
        star_parameters,
    )

    validation, detrend_cfg = load_config("validation"), load_config("detrend")
    gate_cfg, ld_cfg = validation["gate"], validation["limb_darkening"]
    inj_cfg = {**validation["injection"], "duo_per_star": int(gate_cfg["injected_duos_per_star"])}
    wanted = {int(t) for t in _frozen_fold(fold)["tic_id"]}
    base_jobs = [j for j in _validation_jobs(root)[0] if int(j["tic_id"]) in wanted]
    model = ClaretModel(
        GridModel(claret.load(ld_cfg)), GridModel(claret.load_phoenix(ld_cfg)), ld_cfg
    )
    cfgs = (load_config("search"), detrend_cfg)
    target = root / "injected_duos" / f"fold{fold}"
    jobs = []
    for job in base_jobs:
        tic = int(job["tic_id"])
        try:
            coefficients = model.coefficients(star_parameters(job["stellar"], ld_cfg))
        except LimbDarkeningError:
            continue
        stellar = stellar_parameters(job["stellar"], detrend_cfg["fallback"])
        radius_cm = float(stellar["radius_rsun"]) * 6.957e10
        density = float(stellar["mass_msun"]) * 1.98847e33 / (4.0 / 3.0 * np.pi * radius_cm**3)
        coverage = _star_coverage(job, cfgs).coverage
        star = Star(tic, coverage.time, density, (coefficients.u1, coefficients.u2), coverage)
        rng = np.random.default_rng([int(gate_cfg["injected_duo_seed"]), tic])
        for i, injection in enumerate(draw_duos(star, inj_cfg, rng)):
            variant = f"gate-duo-{i:02d}"
            jobs.append(
                {
                    **job,
                    "variant": variant,
                    "search_variant": "observed",
                    "step": "gate-duo-injection",
                    "injections": [to_payload(injection)],
                    "synthetic": True,
                    "config_hash": _validation_digest(root, variant),
                    "out_dir": str(target / variant),
                    "log_dir": str(target / "logs"),
                }
            )
    return jobs


@app.command("gate-duo-injection")
@locked(_gate_root)
def gate_duo_injection_command(
    *, fold: Annotated[int, typer.Option(help="Frozen fold index.")] = 2
) -> None:
    """Search duos injected into a fold's stars and write their containment (gate v2, section 4).

    Resumable. Writes ``gate_fold<F>_injected_duos.json``: per recovered
    injected duo (a promoted duo TCE on both its epochs), whether the
    injected period is among the duo's surviving aliases within
    ``alias_period_rel_tolerance``. Synthetic; ``gate-report`` reads it only
    when fewer than ``duo_min_cases`` real duo cases count.
    """
    from golge.search.pipeline import search_star  # noqa: PLC0415
    from golge.validation.evaluate import alias_contains, match_duo  # noqa: PLC0415
    from golge.validation.injection import from_payload  # noqa: PLC0415

    root = _gate_root()
    record_run(root, f"gate-duo-injection --fold {fold}")
    jobs = _gate_duo_jobs(root, fold)
    target = root / "injected_duos" / f"fold{fold}"
    target.mkdir(parents=True, exist_ok=True)
    (target / "jobs.json").write_text(json.dumps(jobs, default=str), encoding="utf-8")
    outcomes = run_jobs(search_star, jobs, target / "manifest.duckdb", _workers())
    failed = sum(o["status"] != "done" for o in outcomes)
    gate_cfg = load_config("validation")["gate"]
    fraction = float(load_config("validation")["injection"]["match_duration_fraction"])
    rows = []
    for job in jobs:
        tic = int(job["tic_id"])
        path = Path(str(job["out_dir"])) / f"tic{tic}_tces.parquet"
        injection = from_payload(job["injections"][0])
        tces = pd.read_parquet(path) if path.is_file() else pd.DataFrame()
        pair = match_duo(list(injection.data_epochs), tces, injection.duration_days, fraction)
        rows.append(
            {
                "tic_id": tic,
                "variant": str(job["variant"]),
                "period_days": float(injection.period_days),
                "radius_ratio": float(injection.radius_ratio),
                "searched": path.is_file(),
                "recovered": pair is not None,
                "contained": bool(
                    pair is not None
                    and alias_contains(
                        pair,
                        float(injection.period_days),
                        float(gate_cfg["alias_period_rel_tolerance"]),
                    )
                ),
            }
        )
    recovered = [r for r in rows if r["recovered"]]
    out = {
        "label": "exploratory, validation incomplete; synthetic (injected duos)",
        "fold": fold,
        "stars": len({r["tic_id"] for r in rows}),
        "injected": len(rows),
        "search_failures": failed,
        "recovered": len(recovered),
        "contained": [r["contained"] for r in recovered],
        "rows": rows,
    }
    (root / f"gate_fold{fold}_injected_duos.json").write_text(
        json.dumps(out, indent=1, default=float), encoding="utf-8"
    )
    typer.echo(
        f"fold {fold}: {len(rows)} injected duos on {out['stars']} stars, "
        f"{len(recovered)} recovered, {failed} search failures"
    )


@app.command("gate-progress")
def gate_progress_command() -> None:
    """Count the gate's fit jobs by status from the job manifest; reads no result."""
    from golge.validation.sealed import progress  # noqa: PLC0415

    typer.echo(json.dumps(progress(_gate_root() / "manifest.duckdb")))


@app.command("retention-plan")
def retention_plan_command() -> None:
    """Write the raw-file manifest and a deletion list (ADR 0006); delete nothing.

    Every raw file is hashed against its manifest entry.
    """
    from golge.data.retention import plan  # noqa: PLC0415

    _, listing = plan(data_dir())
    typer.echo(f"deletion list: {listing}")
    typer.echo(listing.with_suffix(".json").read_text(encoding="utf-8"))


@app.command("retention-prune")
def retention_prune_command(
    listing: Annotated[Path, typer.Argument(help="A deletion list from retention-plan.")],
) -> None:
    """Delete exactly the raw FITS of a deletion list (ADR 0006).

    Every path is checked to lie inside <data>/cache/mast/ and end in .fits
    before anything is deleted; one failure stops the command with nothing
    deleted. Each file is hashed again just before deletion.
    """
    from golge.data.retention import UnsafePathError, prune  # noqa: PLC0415

    data = data_dir()
    try:
        result = prune(listing, data)
    except UnsafePathError as error:
        typer.echo(f"refused, nothing deleted: {error}")
        raise typer.Exit(code=3) from None
    record = {"listing": str(listing), **result}
    listing.with_name(listing.stem + "_done.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )
    typer.echo(json.dumps(record, indent=2))


@app.command("benchmark")
@locked(_benchmark_root)
def benchmark_command(
    *,
    score_only: Annotated[
        bool, typer.Option(help="Rescore the existing benchmark searches; no fetch or search.")
    ] = False,
    search_only: Annotated[
        bool,
        typer.Option(help="Search the stored light curves again and score; no fetch (ADR 0006)."),
    ] = False,
) -> None:
    """Search the Hawthorn et al. 2024 candidates and long-period TOIs, and score recovery."""
    if score_only:
        _rescore_benchmark()
        return
    if search_only:
        _research_benchmark()
        return
    from astropy import units as u  # noqa: PLC0415
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    from golge.campaign.benchmark import (  # noqa: PLC0415
        hawthorn_targets,
        toi_candidates,
        toi_query_text,
    )
    from golge.data import mast, target_lists  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    root = campaign_dir("benchmark")
    record_run(root, "benchmark")
    cfg = load_config("search")["benchmark"]
    hawthorn = hawthorn_targets(read_table("hawthorn2024"))
    exptimes = [float(x) for x in load_config("selection")["ffi_only"]["short_cadence_exptimes_s"]]
    tois: list[dict[str, object]] = []
    for row in toi_candidates(read_table("exofop_toi"), cfg).to_dict("records"):
        if len(tois) >= int(cfg["n_tois"]):
            break
        tic = int(row["tic_id"])
        if not target_lists.short_cadence_sectors([tic], exptimes)[tic]:
            tois.append({str(k): v for k, v in row.items()})
    toi_frame = pd.DataFrame(tois)
    tics = sorted(set(hawthorn["tic_id"].astype(int)) | set(toi_frame["tic_id"].astype(int)))
    typer.echo(f"{len(hawthorn)} Hawthorn targets, {len(toi_frame)} TOIs; {toi_query_text(cfg)}")
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    hawthorn_rows = read_table("hawthorn2024").set_index("tic_id")
    toi_rows = read_table("exofop_toi").drop_duplicates("TIC ID").set_index("TIC ID")
    rows = []
    for tic in tics:
        started = time.monotonic()
        source = hawthorn_rows.loc[tic] if tic in hawthorn_rows.index else None
        if source is not None:
            ra_dec = (float(source["ra_deg"]), float(source["dec_deg"]))
        else:
            # ExoFOP gives sexagesimal RA (hours) and Dec (degrees).
            coord = SkyCoord(
                str(toi_rows.loc[tic, "RA"]),
                str(toi_rows.loc[tic, "Dec"]),
                unit=(u.hourangle, u.deg),
            )
            ra_dec = (float(coord.ra.deg), float(coord.dec.deg))
        ccds = mast.observed_ccds(*ra_dec)
        fetch_star(tic, root / "lightcurves")
        rows.append(
            {
                "tic_id": tic,
                "observed_sectors": sorted({s for s, _, _ in ccds}),
                "observed_ccds": [list(c) for c in ccds],
                "selected": True,
            }
        )
        time.sleep(max(0.0, pause - (time.monotonic() - started)))
    selection = pd.DataFrame(rows)
    selection.to_parquet(root / "selection.parquet", index=False)
    # The veto marks bad times per sector, camera and CCD, calibrated on the
    # pilot; it applies to every star on those CCDs, so the pilot's intervals
    # are used for the benchmark stars too.
    pilot_veto = campaign_dir(load_config("selection")["sample"]["name"]) / "veto_intervals.parquet"
    if pilot_veto.is_file():
        shutil.copy2(pilot_veto, root / "veto_intervals.parquet")
        typer.echo(f"veto intervals copied from {pilot_veto}")
    jobs = search_jobs(root, selection, ["observed"])
    run_jobs(
        search_star,
        jobs,
        root / "manifest.duckdb",
        _workers(),
        attempt_id=CURRENT_RUN_ID.get(),
    )
    _score_benchmark(root, hawthorn, toi_frame, cfg)


def _research_benchmark() -> None:
    """Search the stored benchmark light curves again (current code and configuration) and score.

    The star list and TOI list are those of the last full run; nothing is
    fetched, so raw files deleted under ADR 0006 are not needed.
    """
    from golge.campaign.benchmark import hawthorn_targets  # noqa: PLC0415
    from golge.search.pipeline import search_star  # noqa: PLC0415

    root = _benchmark_root()
    record_run(root, "benchmark --search-only")
    cfg = load_config("search")["benchmark"]
    selection = pd.read_parquet(root / "selection.parquet")
    pilot_veto = campaign_dir(load_config("selection")["sample"]["name"]) / "veto_intervals.parquet"
    if pilot_veto.is_file():
        shutil.copy2(pilot_veto, root / "veto_intervals.parquet")
    jobs = search_jobs(root, selection, ["observed"])
    run_jobs(
        search_star, jobs, root / "manifest.duckdb", _workers(), attempt_id=CURRENT_RUN_ID.get()
    )
    previous = pd.read_parquet(root / "benchmark_results.parquet")
    columns = ["tic_id", "toi", "period_days", "epoch_btjd", "duration_hours"]
    tois = previous[previous["source"] == "toi"].drop_duplicates("tic_id")[columns]
    _score_benchmark(root, hawthorn_targets(read_table("hawthorn2024")), tois, cfg)


def _rescore_benchmark() -> None:
    """Score again from the saved searches, with the TOI list of the last full run."""
    from golge.campaign.benchmark import hawthorn_targets  # noqa: PLC0415

    root = _benchmark_root()
    record_run(root, "benchmark --score-only")
    cfg = load_config("search")["benchmark"]
    previous = pd.read_parquet(root / "benchmark_results.parquet")
    columns = ["tic_id", "toi", "period_days", "epoch_btjd", "duration_hours"]
    tois = previous[previous["source"] == "toi"].drop_duplicates("tic_id")[columns]
    _score_benchmark(root, hawthorn_targets(read_table("hawthorn2024")), tois, cfg)


def _score_benchmark(
    root: Path, hawthorn: pd.DataFrame, toi_frame: pd.DataFrame, cfg: dict[str, Any]
) -> None:
    """Score the benchmark targets at several single-event thresholds and write them."""
    check_outputs(summary_records([root / "search" / "observed"]), (root.name, "search"))
    from golge.campaign.benchmark import score_hawthorn, score_toi, toi_query_text  # noqa: PLC0415

    configured = {
        str(k): float(v) for k, v in load_config("search")["single"]["snr_threshold"].items()
    }
    levels: list[tuple[str, float | dict[str, float]]] = [
        ("snr_11.2", 11.2),
        ("snr_12", 12.0),
        ("snr_20", 20.0),
        ("configured", configured),
    ]
    results = []
    for label, threshold in levels:
        for raw in hawthorn.to_dict("records"):
            target = {str(k): v for k, v in raw.items()}
            tces = _tces_at(root, int(target["tic_id"]), threshold)
            results.append({**target, "level": label, **score_hawthorn(target, tces, cfg)})
        for raw in toi_frame.to_dict("records"):
            target = {str(k): v for k, v in raw.items()}
            tces = _tces_at(root, int(target["tic_id"]), threshold)
            data_time = _data_time(root, int(target["tic_id"]))
            results.append(
                {
                    **target,
                    "source": "toi",
                    "level": label,
                    **score_toi(target, tces, data_time, cfg),
                }
            )
    frame = pd.DataFrame(results)
    frame["toi_query"] = toi_query_text(cfg)
    frame.to_parquet(root / "benchmark_results.parquet", index=False)
    digest = hashlib.sha256((root / "benchmark_results.parquet").read_bytes()).hexdigest()
    typer.echo(f"benchmark_results.parquet sha256 {digest}")


def _tces_at(root: Path, tic: int, threshold: float | dict[str, float]) -> pd.DataFrame:
    from golge.campaign.benchmark import tces_at  # noqa: PLC0415

    base = root / "search" / "observed"
    events = base / f"tic{tic}_events.parquet"
    duos = base / f"tic{tic}_duo_candidates.parquet"
    return tces_at(
        pd.read_parquet(events) if events.is_file() else pd.DataFrame(),
        pd.read_parquet(duos) if duos.is_file() else pd.DataFrame(),
        _tces(root, tic),
        threshold,
    )


def _tces(root: Path, tic: int) -> pd.DataFrame:
    path = root / "search" / "observed" / f"tic{tic}_tces.parquet"
    return pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=["kind", "t0_btjd"])


def _data_time(root: Path, tic: int) -> np.ndarray:
    path = root / "lightcurves" / f"tic{tic}_points.parquet"
    if not path.is_file():
        return np.zeros(0)
    return pd.read_parquet(path, columns=["time_btjd"])["time_btjd"].to_numpy(dtype=float)


def _explore_cfg() -> dict[str, Any]:
    """Return the configuration of the exploratory campaign named by GOLGE_CAMPAIGN."""
    from golge.campaign.explore import campaign_config  # noqa: PLC0415

    return campaign_config()


def _explore_root() -> Path:
    return campaign_dir(str(_explore_cfg()["campaign"]["name"]))


def _explore_label(root: Path) -> str:
    """Return the campaign label (with the field's flag, if any), written to ``LABEL.txt``."""
    cfg = _explore_cfg()
    flag = str(cfg["field"].get("flag", ""))
    label = str(cfg["campaign"]["label"]) + (f"; {flag}" if flag else "")
    root.mkdir(parents=True, exist_ok=True)
    (root / "LABEL.txt").write_text(label + "\n", encoding="utf-8")
    return label


def _explore_sectors(root: Path, field: Mapping[str, Any]) -> list[int]:
    """Return the sectors that observed any part of the field (TESScut), kept on disk."""
    from golge.campaign.explore import ring_points  # noqa: PLC0415
    from golge.data import mast  # noqa: PLC0415

    path = root / "field_sectors.json"
    if path.is_file():
        return [int(s) for s in json.loads(path.read_text(encoding="utf-8"))["sectors"]]
    points = ring_points(
        float(field["ra"]), float(field["dec"]), float(field["radius_deg"]), int(field["ring"])
    )
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    placed = []
    for ra, dec in points:
        placed.append([list(c) for c in mast.observed_ccds(ra, dec)])
        time.sleep(pause)
    sectors = sorted({int(c[0]) for ccds in placed for c in ccds})
    record = {
        "points": [list(p) for p in points],
        "placements": placed,
        "sectors": sectors,
        "queried_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return sectors


def _explore_field_tic() -> pd.DataFrame:
    """Return the TIC rows of the campaign field in the target magnitude range."""
    cfg = _explore_cfg()
    field, targets = cfg["field"], cfg["targets"]
    table = tic_from_config().bright_cone(
        float(field["ra"]),
        float(field["dec"]),
        float(field["radius_deg"]),
        (float(targets["tmag_min"]), float(targets["tmag_max"])),
    )
    frame: pd.DataFrame = table.to_pandas()
    return frame


@app.command("explore-select")
@locked(_explore_root)
def explore_select_command() -> None:
    """Draw the exploratory campaign's targets (configs/exploratory.toml); offline after the TIC.

    One filtered TIC query for the field, TESScut at the centre and on the
    field's edge for its sectors, then the local indexes and target lists:
    FFI-only stars with QLP or TESS-SPOC light curves in two seasons, without
    validation, basis and retention stars. Indexes missing for the field's
    sectors are built first. Writes ``selection.parquet`` (every star tested,
    with the reason it is not eligible), ``files.parquet`` (the light-curve
    files of the selected stars) and ``tic_params.parquet``.
    """
    from golge.campaign.explore import draw, evaluate, regular_sectors  # noqa: PLC0415
    from golge.campaign.jobs import STELLAR_COLUMNS  # noqa: PLC0415
    from golge.data import bulk_index, target_lists  # noqa: PLC0415

    root = _explore_root()
    cfg = _explore_cfg()
    field, targets = cfg["field"], cfg["targets"]
    label = _explore_label(root)
    digest = record_run(root, "explore-select")
    # Non-regular entries of the sector table (1751) are not searched.
    sectors = regular_sectors(
        _explore_sectors(root, field),
        load_config("selection")["baseline"]["non_regular_sectors"],
    )
    indexed: dict[str, list[int]] = {}
    for product in bulk_index.TABLES:
        links = bulk_index.page_links(product)
        indexed[product] = [s for s in sectors if s in links]
        for sector in indexed[product]:
            bulk_index.build_index(product, sector, links[sector])
    typer.echo(f"field sectors {sectors}; indexed {indexed}")
    tic = _explore_field_tic()
    tics = [int(t) for t in tic["ID"]]
    selection = load_config("selection")
    short = target_lists.short_cadence_sectors(
        tics, [float(x) for x in selection["ffi_only"]["short_cadence_exptimes_s"]]
    )
    found = pd.concat(
        [bulk_index.lookup(p, indexed[p], tics) for p in bulk_index.TABLES], ignore_index=True
    )
    lc_sectors: dict[int, set[int]] = {}
    for t, s in zip(found["tic_id"].tolist(), found["sector"].tolist(), strict=True):
        lc_sectors.setdefault(int(t), set()).add(int(s))
    excluded = _bases_exclusions(load_config("cotrend"))[0] | _basis_star_tics()
    dates = SectorDates.from_config(
        load_config("tess_sectors"), selection["baseline"]["non_regular_sectors"]
    )
    evaluated = evaluate(
        tic,
        tic_filter=selection["tic_filter"],
        short=short,
        excluded=excluded,
        sectors={t: sorted(v) for t, v in lc_sectors.items()},
        dates=dates,
        min_days=float(selection["baseline"]["min_days"]),
    )
    evaluated["selected"] = draw(evaluated, int(targets["stars"]), int(targets["seed"]))
    # Filled from the light-curve headers after the fetch (explore-fetch).
    evaluated["observed_sectors"] = evaluated["lc_sectors"]
    evaluated["observed_ccds"] = [[] for _ in range(len(evaluated))]
    evaluated["label"] = label
    evaluated["config_hash"] = digest
    evaluated.to_parquet(root / "selection.parquet", index=False)
    chosen = {int(t) for t in evaluated.loc[evaluated["selected"], "tic_id"]}
    files = found[found["tic_id"].astype(int).isin(chosen)].assign(label=label)
    files.to_parquet(root / "files.parquet", index=False)
    stellar = tic[tic["ID"].astype(int).isin(chosen)][
        [c for c in STELLAR_COLUMNS if c in tic.columns]
    ].copy()
    stellar["ID"] = stellar["ID"].astype(int)
    stellar["retrieved_utc"] = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    stellar.to_parquet(root / "tic_params.parquet", index=False)
    reasons = evaluated["reason"].replace("", "eligible").value_counts().to_dict()
    typer.echo(
        f"{label}: {len(evaluated)} TIC stars tested {reasons}; selected {len(chosen)}; "
        f"{len(files)} files ({files.groupby('product').size().to_dict()})"
    )


@app.command("explore-fetch")
@locked(_explore_root)
def explore_fetch_command(
    *, batch: Annotated[int, typer.Option(help="Stars per batch.")] = 100
) -> None:
    """Fetch the selected stars' QLP and TESS-SPOC light curves through the indexed path.

    Resumable. After each batch the raw cache is brought back under
    ``[disk] raw_budget_gb``; downloads that fall back to MAST are paced and
    hold a slot of the global MAST limit (``golge.data.cache``). A star with a
    file that could not be downloaded is fetched again by the next run. A
    star with a file still short or unreadable after it was downloaded again
    (``golge.campaign.fetch.fetch_indexed``) is recorded as failed in
    ``fetch_failed.parquet``, with its files and errors, and left out of the
    campaign from then on; delete its rows to try it again. At the end each
    star's CCD placements are read from its light-curve headers into the
    selection. Exit status 1 while any other star is incomplete.
    """
    from golge.campaign.explore import placements  # noqa: PLC0415
    from golge.campaign.fetch import FetchResult, fetch_indexed_in_batches  # noqa: PLC0415
    from golge.data import bulk_index  # noqa: PLC0415
    from golge.data.budget import evict  # noqa: PLC0415
    from golge.data.stream import budget_bytes  # noqa: PLC0415

    root = _explore_root()
    record_run(root, "explore-fetch")
    out = root / "lightcurves"
    failed_path = root / FETCH_FAILED
    skipped = _fetch_failed(root)
    files = {
        t: v
        for t, v in bulk_index.files_of(pd.read_parquet(root / "files.parquet")).items()
        if t not in skipped
    }
    log_path = root / "fetch_log.parquet"
    incomplete: list[int] = []
    failed: list[dict[str, object]] = []

    def after(results: list[FetchResult]) -> None:
        rows = [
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
        done = pd.read_parquet(log_path) if log_path.is_file() else pd.DataFrame()
        pd.concat([done, pd.DataFrame(rows)], ignore_index=True).to_parquet(log_path, index=False)
        now = []
        for r in results:
            if r.failures:
                if set(r.failures) == set(r.unreadable):
                    now.append(
                        {
                            "tic_id": r.tic_id,
                            "files": "; ".join(r.unreadable),
                            "recorded_utc": pd.Timestamp.now(tz="UTC").isoformat(
                                timespec="seconds"
                            ),
                        }
                    )
                else:
                    incomplete.append(r.tic_id)
                for suffix in ("segments", "points"):
                    (out / f"tic{r.tic_id}_{suffix}.parquet").unlink(missing_ok=True)
        if now:
            earlier = pd.read_parquet(failed_path) if failed_path.is_file() else pd.DataFrame()
            pd.concat([earlier, pd.DataFrame(now)], ignore_index=True).to_parquet(
                failed_path, index=False
            )
            failed.extend(now)
            for row in now:
                typer.echo(f"TIC {row['tic_id']}: recorded as failed: {row['files']}")
        began = time.perf_counter()
        evicted = evict(data_dir(), budget_bytes())
        typer.echo(
            f"batch of {len(results)}: {sum(r.segments for r in results)} segments, "
            f"{sum(bool(r.failures) for r in results)} stars incomplete, "
            f"{sum(r.fetch_s for r in results):.0f} s download, {len(evicted)} raw files evicted"
            f" ({sum(r.normalise_s for r in results):.0f} s tables, "
            f"{time.perf_counter() - began:.0f} s eviction)"
        )

    results = fetch_indexed_in_batches(
        files,
        out,
        connections=int(load_config("runtime")["download"]["aws_connections"]),
        batch=batch,
        after_batch=after,
    )
    typer.echo(
        f"{len(files)} stars, {len(results)} fetched now, {len(incomplete)} incomplete, "
        f"{len(failed)} recorded as failed now ({len(skipped)} earlier, {FETCH_FAILED})"
    )
    if incomplete:
        raise typer.Exit(code=1)
    path = root / "selection.parquet"
    selection = pd.read_parquet(path)
    ccds = []
    for tic, chosen in zip(
        selection["tic_id"].tolist(), selection["selected"].tolist(), strict=True
    ):
        table = out / f"tic{int(tic)}_segments.parquet"
        ccds.append(placements(pd.read_parquet(table)) if chosen and table.is_file() else [])
    selection["observed_ccds"] = pd.Series(ccds, index=selection.index, dtype=object)
    selection.to_parquet(path, index=False)


# QLP files that are short at MAST and in the AWS copy, so never whole (ADR 0001,
# addition of 2026-12-31): no candidates for a cotrending basis.
UNREADABLE_QLP_FILES = ("hlsp_qlp_tess_ffi_s0057-0000000352319869_tess_v01_llc.fits",)


def _readable(rows: pd.DataFrame) -> pd.DataFrame:
    """Return index rows (``url``) without the files the archive holds only in part."""
    names = rows["url"].astype(str).str.rsplit("/", n=1).str[-1]
    return rows[~names.isin(UNREADABLE_QLP_FILES)]


@app.command("explore-bases")
@locked(_gate_bases_root)
def explore_bases_command() -> None:  # noqa: PLR0915 - one command: the plan, then each CCD-sector
    """Build the bases the exploratory campaign lacks, the adopted way, through the indexes.

    The CCD-sectors with at least ``[bases] min_stars`` campaign stars and
    neither a basis nor a decision are frozen once as the policy addendum of
    the campaign (``golge.cotrend.stream_bases.freeze_addendum``); the others
    stay uncotrended. Each is then built as ``gate-bases`` builds one (the
    same draw, retention test and basis job), with two substitutions: the
    candidates are the field's TIC stars that the sector's QLP index names
    (no MAST cone query), and files are fetched from their script URLs.
    Campaign targets and every held-out star are never drawn. Resumable.
    """
    from golge.campaign.explore import header_lookup  # noqa: PLC0415
    from golge.config import search_config_hash  # noqa: PLC0415
    from golge.cotrend.confirm import basis_job, split_roles  # noqa: PLC0415
    from golge.cotrend.sample import _header_placement  # noqa: PLC0415
    from golge.cotrend.stage2 import find_stars  # noqa: PLC0415
    from golge.cotrend.stream_bases import (  # noqa: PLC0415
        build_key,
        fetched_keys,
        freeze_addendum,
        keep_under_budget,
        key_name,
        order,
        release_looked_up,
        status,
    )
    from golge.data import bulk_index  # noqa: PLC0415
    from golge.data.cache import fetch_script_file  # noqa: PLC0415
    from golge.data.compact import write_ccd_sector  # noqa: PLC0415
    from golge.data.stream import budget_bytes, release  # noqa: PLC0415

    root, work = _explore_root(), _gate_bases_root()
    record_run(work, "explore-bases")
    data = data_dir()
    explore, cotrend, runtime = (
        _explore_cfg(),
        load_config("cotrend"),
        load_config("runtime"),
    )
    name = str(explore["campaign"]["name"])
    cfg = {**cotrend["study"], **cotrend["confirm"]}
    apply_cfg = cotrend["apply"]
    bases_dir = campaign_dir(apply_cfg["bases_campaign"]) / apply_cfg["bases_dir"]
    selected = _selected(root)
    missing = [
        int(t)
        for t in selected["tic_id"]
        if not (root / "lightcurves" / f"tic{int(t)}_segments.parquet").is_file()
    ]
    if missing:
        typer.echo(f"{len(missing)} selected stars are not fetched yet; no basis is planned")
        raise typer.Exit(code=1)
    needs = fetched_keys(root / "lightcurves", list(load_config("search")["stitch"]["priority"]))
    decided = [work, _adopt_root()]
    min_stars = int(explore["bases"]["min_stars"])
    counts = {key_name(k): len(set(v)) for k, v in needs.items()}
    wanted = [
        key_name(k)
        for k, v in needs.items()
        if len(set(v)) >= min_stars and status(k, bases_dir, decided) == "pending"
    ]
    addendum = freeze_addendum(work, name, wanted, counts, min_stars)
    build = {k for k in needs if key_name(k) in set(addendum["build"])}
    pending = [k for k in order(needs) if k in build and status(k, bases_dir, decided) == "pending"]
    typer.echo(
        f"{len(needs)} QLP CCD-sectors searched; addendum {addendum['sha256'][:12]} builds "
        f"{sorted(addendum['build'])}; {len(pending)} pending"
    )
    tic = _explore_field_tic()
    position = tic.assign(tic_id=tic["ID"].astype(int)).set_index("tic_id")
    lookup = work / "ccd_header_lookup_indexed.parquet"
    need = int(cfg["basis_cap"]) + int(cfg["retention_stars"])
    digest = search_config_hash()
    connections = int(runtime["download"]["aws_connections"])

    def path_of(url: str) -> str:
        return str(fetch_script_file("QLP", url).path)

    def draw(key: tuple[int, int, int]) -> pd.DataFrame:
        exclude = _bases_exclusions(cotrend)[0] | {int(t) for t in selected["tic_id"]}
        rows = bulk_index.lookup("QLP", [key[0]], [int(t) for t in tic["ID"]])
        rows = _readable(rows[~rows["tic_id"].astype(int).isin(exclude)])
        ids = rows["tic_id"].astype(int).to_numpy()
        candidates = pd.DataFrame(
            {
                "tic_id": ids,
                "ra_deg": position.loc[ids, "ra"].to_numpy(dtype=float),
                "dec_deg": position.loc[ids, "dec"].to_numpy(dtype=float),
                "sector": key[0],
                "obsid": rows["url"].astype(str).to_numpy(),
            }
        )
        chosen = find_stars(
            candidates,
            {key: need},
            lambda batch: header_lookup(batch, lookup, path_of, _header_placement, connections),
            float(cfg["lookup_factor"]),
            int(cfg["seed"]),
        )
        return split_roles(chosen, int(cfg["retention_stars"]), int(cfg["seed"]) + 1)

    def fetch(plan: pd.DataFrame) -> pd.DataFrame:
        with ThreadPoolExecutor(max_workers=connections) as pool:
            paths = list(pool.map(path_of, [str(u) for u in plan["obsid"]]))
        return plan.assign(path=paths)

    def run(key: tuple[int, int, int], sample: pd.DataFrame) -> dict[str, Any]:
        basis = sample[sample["role"] == "basis"].sort_values("tic_id")
        kept = sample[sample["role"] == "retention"].sort_values("tic_id")
        provenances = [_provenance_of(str(p)) for p in [*basis["path"], *kept["path"]]]
        cadences, files = write_ccd_sector(key, provenances, data / "compact" / "qlp")
        summary = basis_job(
            {
                "sector": key[0],
                "camera": key[1],
                "ccd": key[2],
                "basis_paths": [str(p) for p in basis["path"]],
                "retention_paths": [str(p) for p in kept["path"]],
                "compact": [str(cadences), str(files)],
                "cfg": cfg,
                "out_dir": str(work / "retention"),
                "bases_dir": str(bases_dir),
                "config_hash": digest,
                "run_id": CURRENT_RUN_ID.get(),
            }
        )
        release(provenances, files, data)
        cadences.unlink()
        return summary

    for count, key in enumerate(pending, start=1):
        started = time.monotonic()
        summary = build_key(key, (draw, fetch, run), cfg, work)
        freed = len(release_looked_up(data, lookup, [key[0]]))
        evicted = keep_under_budget(data, budget_bytes())
        typer.echo(
            f"{count}/{len(pending)} {key_name(key)} ({len(needs[key])} stars): "
            f"basis {summary['basis']}, n_basis {summary['n_basis']}, "
            f"retention measurable {summary['retention_measurable']}; "
            f"{freed} looked-up files released, {evicted} evicted, "
            f"{time.monotonic() - started:.0f} s"
        )
    left = [key_name(k) for k in build if status(k, bases_dir, decided) == "pending"]
    if left:
        typer.echo(f"still pending: {left}")
        raise typer.Exit(code=1)


@app.command("explore-search")
@locked(_explore_root)
def explore_search_command() -> None:
    """Search the exploratory campaign's stars (``explore-bases`` first); resumable.

    The search of the validation campaigns, unchanged: a star is searched
    once each of its QLP CCD-sectors has a basis or stays uncotrended under
    the frozen policy and its addenda. Outputs are exploratory
    (``LABEL.txt``); nothing is fitted, exported or evaluated here.
    """
    root = _explore_root()
    _explore_label(root)
    record_run(root, "explore-search")
    _validation_search(root)
