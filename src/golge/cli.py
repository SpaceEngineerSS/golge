"""Command-line interface."""

import contextlib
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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from importlib.metadata import version
from itertools import repeat
from pathlib import Path
from typing import Annotated, Any, ParamSpec, TypeVar

import numpy as np
import pandas as pd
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


@app.command("reingest")
@locked(_pilot_root)
def reingest(
    *,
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

    root = campaign_dir(load_config("selection")["sample"]["name"])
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


def _selected(root: Path) -> pd.DataFrame:
    evaluated = pd.read_parquet(root / "selection.parquet")
    return evaluated[evaluated["selected"]]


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
    _far_report(out, families, diagnostic=diagnostic is not None)


def _far_frames(root: Path, family: str, suffix: str) -> pd.DataFrame:
    frames = []
    for path in sorted((root / "far" / family).glob(f"tic*_{suffix}.parquet")):
        frame = pd.read_parquet(path)
        frame["tic_id"] = int(path.name.split("_")[0][3:])
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["tic_id"])


def _write_far(root: Path, frames: dict[str, pd.DataFrame], *, diagnostic: bool) -> None:
    for name, frame in frames.items():
        labelled = frame.assign(diagnostic=True) if diagnostic else frame
        labelled.to_parquet(root / f"{name}.parquet", index=False)
        digest = hashlib.sha256((root / f"{name}.parquet").read_bytes()).hexdigest()
        typer.echo(f"{name}.parquet sha256 {digest}")
    if diagnostic:
        typer.echo("DIAGNOSTIC (ADR 0004): no acceptance decision, no threshold from these curves")


def _check_far(root: Path, families: list[str]) -> None:
    digest, run_id = check_outputs(
        summary_records(root / "far" / f for f in families), (root.name, "far")
    )
    typer.echo(f"consistency: {digest[:12]}, run {run_id} (overrides: configs/run_overrides.toml)")


def _far_report(root: Path, families: list[str], *, diagnostic: bool = False) -> None:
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
        pairs = duo_pairs(detections, season_of, search_cfg["single"], search_cfg["duo"])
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
        diagnostic=diagnostic,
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
    from golge.detrend.biweight import detrend  # noqa: PLC0415
    from golge.search.flags import binned, sector_correlations, star_flags  # noqa: PLC0415
    from golge.search.pipeline import (  # noqa: PLC0415
        _t14_max,
        prepare_light_curve,
        star_windows,
        stellar_parameters,
    )
    from golge.search.stitch import load_star  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    cfg = load_config("search")["cross_star"]
    detrend_cfg = load_config("detrend")
    priority = load_config("search")["stitch"]["priority"]
    out = root if diagnostic is None else _diagnostic_root(diagnostic)
    record_run(out, "star-flags" + (f" --diagnostic {diagnostic}" if diagnostic else ""))
    selected = _selected(root)
    series: dict[tuple[int, int], pd.Series] = {}
    placement: dict[tuple[int, int], tuple[int, int]] = {}
    tested: set[int] = set()
    jobs = search_jobs(root, selected, ["observed"], step="flags")
    if diagnostic is not None:
        jobs = _diagnostic_jobs(jobs, diagnostic)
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
    if diagnostic is not None:
        typer.echo("DIAGNOSTIC (ADR 0004): not a recalibration of the cross-star flag")
        correlations = correlations.assign(diagnostic=True)
        flags = flags.assign(diagnostic=True)
    correlations.to_parquet(out / "cross_star_correlations.parquet", index=False)
    flags.to_parquet(out / "star_flags.parquet", index=False)
    stars_with_product = len({t for t, _ in series})
    typer.echo(
        f"{stars_with_product} stars with {cfg['products']} data; {len(tested)} share a CCD "
        f"with another pilot star; {int(flags['cross_star_flag'].sum())} flagged"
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


@app.command("benchmark")
@locked(_benchmark_root)
def benchmark_command(
    *,
    score_only: Annotated[
        bool, typer.Option(help="Rescore the existing benchmark searches; no fetch or search.")
    ] = False,
) -> None:
    """Search the Hawthorn et al. 2024 candidates and long-period TOIs, and score recovery."""
    if score_only:
        _rescore_benchmark()
        return
    from astropy import units as u  # noqa: PLC0415
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    from golge.campaign.benchmark import (  # noqa: PLC0415
        hawthorn_targets,
        toi_candidates,
        toi_query_text,
    )
    from golge.data import mast  # noqa: PLC0415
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
        if not mast.short_cadence_sectors(int(row["tic_id"]), exptimes):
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
