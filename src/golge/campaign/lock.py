"""Exclusive run lock for a campaign directory.

A run that writes campaign outputs (fetch, search, false-alarm realizations,
benchmark, veto, flags) takes ``run.lock`` in the campaign directory. The
lock file holds the run ID, process ID, host, command and start time, and is
created atomically, so two runs can never write the same directory at once.

A second run refuses to start while the lock is held. A lock whose process no
longer exists on this host is reported as stale and is never removed
automatically: the author checks the outputs of the dead run and deletes the
file by hand. A lock taken on another host cannot be checked and counts as
held.

Added 2026-11-03 after a superseded false-alarm run, left running, overwrote
the outputs of one star in the final run (fixed in commit 5ed61f0).
"""

import json
import os
import socket
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import psutil

LOCK_NAME = "run.lock"


class RunLockError(RuntimeError):
    """The campaign directory is locked by another run, live or dead."""


def new_run_id() -> str:
    """Return a new run identifier: UTC time and a random suffix."""
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def _alive(pid: int) -> bool:
    try:
        return bool(psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)
    except psutil.Error:
        return False


def read_lock(directory: Path) -> dict[str, Any] | None:
    """Return the lock record of a directory, or None when it is not locked."""
    path = directory / LOCK_NAME
    if not path.is_file():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def lock_state(record: dict[str, Any]) -> str:
    """Return "held", "stale" or "foreign" (another host) for a lock record."""
    if record.get("host") != socket.gethostname():
        return "foreign"
    return "held" if _alive(int(record["pid"])) else "stale"


class RunLock:
    """Context manager holding the exclusive lock of one campaign directory."""

    def __init__(self, directory: Path, command: str, run_id: str | None = None) -> None:
        """Prepare a lock for ``directory``; it is taken on entering the context."""
        self.directory = directory
        self.path = directory / LOCK_NAME
        self.record = {
            "run_id": run_id or new_run_id(),
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "command": command,
            "started_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        }

    @property
    def run_id(self) -> str:
        """Return the identifier of the run holding this lock."""
        return str(self.record["run_id"])

    def __enter__(self) -> Self:
        """Take the lock, or raise RunLockError naming the run that holds it."""
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            existing = read_lock(self.directory) or {}
            state = lock_state(existing) if existing else "unreadable"
            message = (
                f"{self.path} is {state}: run {existing.get('run_id')} "
                f"(pid {existing.get('pid')} on {existing.get('host')}, "
                f"started {existing.get('started_utc')}, command {existing.get('command')!r})."
            )
            if state == "stale":
                message += (
                    " Its process no longer exists. Check that run's outputs, then delete "
                    "the lock file by hand; it is never removed automatically."
                )
            raise RunLockError(message) from None
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(self.record, handle, indent=2)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Release the lock if it is still this run's."""
        current = read_lock(self.directory)
        if current is not None and current.get("run_id") == self.run_id:
            self.path.unlink()
