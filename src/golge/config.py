"""Loading of TOML configuration files and the hash that identifies a configuration."""

import hashlib
import json
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any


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
