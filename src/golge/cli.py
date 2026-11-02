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

import typer

from golge import __version__
from golge.config import config_files, config_hash, load_toml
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
