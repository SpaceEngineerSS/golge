"""Location of campaign outputs in the data directory."""

from pathlib import Path

from golge.paths import data_dir


def campaign_dir(name: str) -> Path:
    """Return (and create) ``<data dir>/campaigns/<name>``."""
    path = data_dir() / "campaigns" / name
    path.mkdir(parents=True, exist_ok=True)
    return path
