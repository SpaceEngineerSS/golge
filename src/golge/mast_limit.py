"""A limit on concurrent MAST queries shared by every golge process (operator, 2026-11-16).

MAST answered HTTP 429 at four concurrent lookups, and two detached chains
query it at once. Each MAST query or MAST download (not the AWS copy) holds
one of ``configs/runtime.toml [mast] max_concurrent`` slots for the duration
of a single attempt. A slot is an OS file lock on
``<data>/locks/mast/slot<i>.lock``; the operating system releases it when
its process ends, so a stopped run never leaves a slot taken. The existing
pacing (``[campaign] mast_min_interval_s``) is unchanged.

Every acquire and release is appended to ``<data>/runs/mast_slots.log``
(UTC time, process, slot), so the concurrency can be audited.
"""

import functools
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from golge.config import load_config
from golge.paths import data_dir

SLOTS_LOG = "mast_slots.log"  # under <data>/runs


if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: IO[bytes]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: IO[bytes]) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _audit(data: Path, event: str, slot: int) -> None:
    stamp = datetime.now(UTC).isoformat(timespec="milliseconds")
    line = f"{stamp} {event} pid={os.getpid()} slot={slot}\n"
    path = data / "runs" / SLOTS_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(line)


@contextmanager
def mast_slot(directory: Path | None = None, slots: int | None = None) -> Iterator[int]:
    """Hold one of the shared MAST slots; wait (polling) until one is free."""
    cfg = load_config("runtime")["mast"]
    n = int(cfg["max_concurrent"]) if slots is None else int(slots)
    poll = float(cfg["slot_poll_s"])
    data = data_dir() if directory is None else directory
    folder = data / "locks" / "mast"
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        for slot in range(n):
            handle = (folder / f"slot{slot}.lock").open("a+b")
            if _try_lock(handle):
                _audit(data, "acquire", slot)
                try:
                    yield slot
                finally:
                    _audit(data, "release", slot)
                    _unlock(handle)
                    handle.close()
                return
            handle.close()
        time.sleep(poll)


def limited[T](func: Callable[[], T]) -> Callable[[], T]:
    """Return ``func`` run inside a MAST slot (one attempt; retries take a new slot)."""

    @functools.wraps(func)
    def run() -> T:
        with mast_slot():
            return func()

    return run
