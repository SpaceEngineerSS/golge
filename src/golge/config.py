"""Loading of TOML configuration files and the hash that identifies a configuration."""

import hashlib
import json
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from golge.paths import find_repo_roots


def load_toml(path: Path) -> dict[str, Any]:
    """Load one TOML file.

    Parameters
    ----------
    path
        File to read.

    Returns
    -------
    dict
        Parsed content.
    """
    with path.open("rb") as handle:
        return tomllib.load(handle)


def config_files(config_dir: Path) -> list[Path]:
    """Return the TOML files directly inside a directory, sorted by name.

    Parameters
    ----------
    config_dir
        Directory to list; a missing directory yields an empty list.

    Returns
    -------
    list of Path
        The ``*.toml`` files.
    """
    if not config_dir.is_dir():
        return []
    return sorted(config_dir.glob("*.toml"))


def hash_mapping(mapping: Mapping[str, Any]) -> str:
    """Return the SHA-256 hex digest of a mapping, independent of key order.

    Parameters
    ----------
    mapping
        Content to hash. Values that JSON cannot encode, such as TOML dates,
        are hashed through their ``str`` form.

    Returns
    -------
    str
        Hex digest.
    """
    canonical = json.dumps(mapping, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def config_hash(paths: Iterable[Path]) -> str:
    """Return the hash of a set of configuration files.

    The hash covers the parsed content of each file, keyed by file name, so
    formatting and comment changes do not alter it.

    Parameters
    ----------
    paths
        Configuration files. An empty set has a well-defined hash.

    Returns
    -------
    str
        Hex digest.

    Raises
    ------
    ValueError
        If two files share a name.
    """
    content: dict[str, Any] = {}
    for path in paths:
        if path.name in content:
            msg = f"duplicate configuration file name: {path.name}"
            raise ValueError(msg)
        content[path.name] = load_toml(path)
    return hash_mapping(content)


# Configuration files that describe how a run is operated or audited, not what
# it computes: worker counts and timeouts (runtime.toml) and the documented
# exceptions to the output consistency check (run_overrides.toml). They are
# left out of the search hash so that changing them does not invalidate
# finished work.
OPERATIONAL_CONFIGS = frozenset({"runtime.toml", "run_overrides.toml"})


def search_config_hash(config_dir: Path | None = None) -> str:
    """Return the hash of every configuration file that affects results."""
    files = config_files(config_dir or configs_dir())
    return config_hash(p for p in files if p.name not in OPERATIONAL_CONFIGS)


def configs_dir() -> Path:
    """Return the repository's ``configs`` directory.

    Returns
    -------
    Path
        The ``configs`` directory of the repository that contains this
        package or the current directory.

    Raises
    ------
    FileNotFoundError
        If no repository with a ``configs`` directory is found.
    """
    for root in find_repo_roots([Path(__file__).parent, Path.cwd()]):
        candidate = root / "configs"
        if candidate.is_dir():
            return candidate
    msg = "no repository configs directory found"
    raise FileNotFoundError(msg)


def load_config(name: str) -> dict[str, Any]:
    """Load ``configs/<name>.toml`` from the repository.

    Parameters
    ----------
    name
        File stem, for example ``"endpoints"``.

    Returns
    -------
    dict
        Parsed content.
    """
    return load_toml(configs_dir() / f"{name}.toml")
