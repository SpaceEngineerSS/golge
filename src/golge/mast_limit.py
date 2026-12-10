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
import threading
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


_AUDIT_THREADS = threading.Lock()


def _audit(data: Path, event: str, slot: int) -> None:
    """Append one line to the audit log under a lock (thread lock, then OS file lock).

    Appends from several handles are not atomic on Windows (the C runtime
    seeks to the end, then writes), so unlocked writers can overwrite each
    other's lines; the log would then lose acquisitions or releases.
    """
    stamp = datetime.now(UTC).isoformat(timespec="milliseconds")
    line = f"{stamp} {event} pid={os.getpid()} slot={slot}\n"
    path = data / "runs" / SLOTS_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    guard = data / "locks" / "mast" / "audit.lock"
    guard.parent.mkdir(parents=True, exist_ok=True)
    with _AUDIT_THREADS, guard.open("a+b") as handle:
        while not _try_lock(handle):
            time.sleep(0.001)
        try:
            with path.open("a", encoding="utf-8") as log:
                log.write(line)
        finally:
            _unlock(handle)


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


def bound_clients() -> None:
    """Give the astroquery MAST clients the configured connect and read timeouts.

    Their requests carry no timeout of their own (``golge.net.DefaultTimeout``).
    With one, a request the server does not answer ends as a timeout error,
    which the callers retry and log as a transient failure
    (``golge.net.retry_transient``). ``configs/runtime.toml [mast]``.
    """
    from astroquery.mast import Catalogs, Observations, Tesscut  # noqa: PLC0415

    from golge.net import bound  # noqa: PLC0415

    cfg = load_config("runtime")["mast"]
    for client in (Catalogs, Observations, Tesscut):
        bound(client._session, float(cfg["connect_timeout_s"]), float(cfg["read_timeout_s"]))  # noqa: SLF001


def limited[T](func: Callable[[], T]) -> Callable[[], T]:
    """Return ``func`` run inside a MAST slot (one attempt; retries take a new slot).

    Every MAST query of the package goes through here, so this is also where
    the clients are given their timeouts (``bound_clients``).
    """

    @functools.wraps(func)
    def run() -> T:
        bound_clients()
        with mast_slot():
            return func()

    return run
