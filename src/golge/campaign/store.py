"""Location of campaign outputs in the data directory, and the run log."""

import json
from datetime import UTC, datetime
from pathlib import Path

from golge import __version__
from golge.config import config_files, config_hash, configs_dir
from golge.paths import data_dir


def campaign_dir(name: str) -> Path:
    """Return (and create) ``<data dir>/campaigns/<name>``."""
    path = data_dir() / "campaigns" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def record_run(directory: Path, command: str) -> str:
    """Append one line to ``runs.jsonl`` in a directory and return the config hash.

    Each line records the command, the UTC time, the golge version and the
    hash of every file in ``configs/``, so any output can be traced to the
    configuration that produced it.
    """
    files = config_files(configs_dir())
    digest = config_hash(files)
    entry = {
        "command": command,
        "utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "golge_version": __version__,
        "config_hash": digest,
        "config_files": [p.name for p in files],
    }
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "runs.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    return digest
