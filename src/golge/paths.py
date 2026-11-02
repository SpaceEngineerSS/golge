"""Resolution of the directory that holds downloaded data and caches."""

import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import platformdirs

_LOG = logging.getLogger(__name__)

ENV_VAR = "GOLGE_DATA_DIR"
_ONEDRIVE_ENV_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
_REPO_MARKERS = ("CONVENTIONS.md", "pyproject.toml")


class DataDirError(ValueError):
    """The configured data directory is not allowed."""

    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(f"{reason}: {path}")
        self.path = path
        self.reason = reason


def find_repo_roots(start_points: Iterable[Path]) -> list[Path]:
    """Return the repository roots that contain any of the given paths.

    Parameters
    ----------
    start_points
        Paths to search upward from.

    Returns
    -------
    list of Path
        Distinct resolved directories holding the repository marker files.
    """
    roots: list[Path] = []
    for start in start_points:
        for candidate in (start.resolve(), *start.resolve().parents):
            if all((candidate / marker).is_file() for marker in _REPO_MARKERS):
                if candidate not in roots:
                    roots.append(candidate)
                break
    return roots


def sync_risk_reasons(
    path: Path, env: Mapping[str, str], *, desktop_dirs: Sequence[Path]
) -> list[str]:
    """Return why a path may be unsuitable for bulk data, or an empty list.

    Parameters
    ----------
    path
        Resolved candidate data directory.
    env
        Environment variables, used to locate OneDrive folders.
    desktop_dirs
        Directories that count as the desktop.

    Returns
    -------
    list of str
        Human-readable reasons; empty when no risk was found.
    """
    reasons: list[str] = []
    if any(path.is_relative_to(d.resolve()) for d in desktop_dirs):
        reasons.append("path is under the Desktop")
    onedrive_roots = [Path(env[name]).resolve() for name in _ONEDRIVE_ENV_VARS if env.get(name)]
    if any(path.is_relative_to(root) for root in onedrive_roots) or any(
        part.lower().startswith("onedrive") for part in path.parts
    ):
        reasons.append("path is inside a OneDrive-synced folder")
    return reasons


def resolve_data_dir(
    env: Mapping[str, str],
    *,
    default: Path,
    repo_roots: Sequence[Path],
    desktop_dirs: Sequence[Path],
) -> Path:
    """Resolve the data directory from the environment.

    Parameters
    ----------
    env
        Environment variables; ``GOLGE_DATA_DIR`` takes precedence when set.
    default
        Directory used when ``GOLGE_DATA_DIR`` is unset or empty.
    repo_roots
        Repository roots the data directory must not lie inside.
    desktop_dirs
        Directories that count as the desktop.

    Returns
    -------
    Path
        The resolved data directory. It is not created.

    Raises
    ------
    DataDirError
        If the directory lies inside a repository root.
    """
    configured = env.get(ENV_VAR, "").strip()
    path = (Path(configured) if configured else default).expanduser().resolve()
    for root in repo_roots:
        if path.is_relative_to(root.resolve()):
            raise DataDirError(path, f"data directory is inside the repository at {root}")
    for reason in sync_risk_reasons(path, env, desktop_dirs=desktop_dirs):
        _LOG.warning("Data directory %s: %s", path, reason)
    return path


def default_desktop_dirs() -> list[Path]:
    """Return the desktop directories of the current user."""
    return [Path.home() / "Desktop", Path(platformdirs.user_desktop_dir())]


def data_dir() -> Path:
    """Return the data directory for the current process.

    Returns
    -------
    Path
        The resolved data directory. It is not created.

    Raises
    ------
    DataDirError
        If the directory lies inside the repository.
    """
    return resolve_data_dir(
        os.environ,
        default=Path(platformdirs.user_cache_dir("golge", appauthor=False)),
        repo_roots=find_repo_roots([Path(__file__).parent, Path.cwd()]),
        desktop_dirs=default_desktop_dirs(),
    )
