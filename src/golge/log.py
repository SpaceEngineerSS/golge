"""Logging setup for command-line entry points.

Library modules only call ``logging.getLogger(__name__)``; this module is used
by the CLI to attach handlers.
"""

import logging
import time
from pathlib import Path

_FORMAT = "%(asctime)sZ %(levelname)s %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


def configure(level: int | str = logging.INFO, log_file: Path | None = None) -> None:
    """Send log records to stderr and, optionally, to a file, with UTC timestamps.

    Parameters
    ----------
    level
        Minimum level to emit.
    log_file
        Optional file that also receives every record; its parent is created.
    """
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    formatter = logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT)
    formatter.converter = time.gmtime
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=level, handlers=handlers, force=True)
