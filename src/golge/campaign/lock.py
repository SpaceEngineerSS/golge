"""Exclusive run lock for a campaign directory.

A run that writes campaign outputs (fetch, search, false-alarm realizations,
benchmark, veto, flags) takes ``run.lock`` in the campaign directory. The
lock file holds the run ID, process ID, host, command and start time, and is
created atomically, so two runs can never write the same directory at once.

A second run refuses to start while the lock is held. A lock whose process no
longer exists on this host is reported as stale and is never removed
automatically: the author checks the outputs of the dead run and deletes the
file by hand. A lock taken on another host cannot be checked and counts as
held ("foreign").

Session marker (2026-12-09, for a JupyterHub whose server gets a new host
name and new process numbers at every start). A lock also records the
session it was taken in: the host name and the start time of the machine or
container (``session``). With it two more cases are decided, each named in
``lock_reason`` so that whoever moves the lock aside logs why:

- the same host name but an earlier session: the machine or container was
  restarted since, so the run is dead whatever process now has its number;
  the lock is stale;
- another host name: stale only when the operator has declared that the
  data directory is used by one session at a time (``GOLGE_SINGLE_SESSION=1``,
  true for a single-user JupyterHub whose home directory is mounted by one
  server at a time) and the lock's session started before this one.
  Without the declaration it stays foreign, as before.

A lock without a session record (written before this rule) is judged by the
old rule alone.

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
# Set to "1" by the operator where one session at a time uses the data
# directory (module docstring).
SINGLE_SESSION_ENV = "GOLGE_SINGLE_SESSION"
# Two readings of one session's start may differ by the clock's rounding
# (psutil derives the boot time from the uptime); a restart takes far longer.
SESSION_TOLERANCE_S = 60.0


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


def session_started() -> float:
    """Return the start of this session as epoch seconds.

    The creation time of process 1 where there is one (on Linux, in a
    container, the start of that container), else the boot time.
    """
    try:
        return float(psutil.Process(1).create_time())
    except psutil.Error:
        return float(psutil.boot_time())


def session() -> dict[str, Any]:
    """Return the session marker written into a lock: host and session start."""
    return {"host": socket.gethostname(), "started": session_started()}


def read_lock(directory: Path) -> dict[str, Any] | None:
    """Return the lock record of a directory, or None when it is not locked."""
    path = directory / LOCK_NAME
    if not path.is_file():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def lock_reason(record: dict[str, Any]) -> tuple[str, str]:
    """Return the state of a lock record ("held", "stale", "foreign") and the reason for it."""
    here = session()
    marker = record.get("session") if isinstance(record.get("session"), dict) else None
    started = float(marker["started"]) if marker and "started" in marker else None
    if record.get("host") == here["host"]:
        if started is not None and here["started"] - started > SESSION_TOLERANCE_S:
            return "stale", (
                f"taken in an earlier session of host {here['host']} (session start "
                f"{started:.0f}, now {here['started']:.0f}): the machine or container "
                "was restarted since"
            )
        if _alive(int(record["pid"])):
            return "held", f"process {record['pid']} is running on this host"
        return "stale", f"process {record['pid']} no longer exists on this host"
    declared = os.environ.get(SINGLE_SESSION_ENV) == "1"
    if declared and started is not None and here["started"] - started > SESSION_TOLERANCE_S:
        return "stale", (
            f"taken on host {record.get('host')} in a session that started at {started:.0f}, "
            f"before this one ({here['host']}, {here['started']:.0f}), and "
            f"{SINGLE_SESSION_ENV}=1 declares that one session at a time uses this directory"
        )
    why = "has no session record" if started is None else "cannot be checked from here"
    if not declared:
        why += f"; {SINGLE_SESSION_ENV} is not set"
    return "foreign", f"taken on host {record.get('host')}, which {why}"


def lock_state(record: dict[str, Any]) -> str:
    """Return "held", "stale" or "foreign" (another host) for a lock record."""
    return lock_reason(record)[0]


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
            "session": session(),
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
            state, reason = lock_reason(existing) if existing else ("unreadable", "")
            message = (
                f"{self.path} is {state}: run {existing.get('run_id')} "
                f"(pid {existing.get('pid')} on {existing.get('host')}, "
                f"started {existing.get('started_utc')}, command {existing.get('command')!r})."
            )
            if state == "stale":
                message += (
                    f" That run is dead ({reason}). Check its outputs, then delete "
                    "the lock file by hand; it is never removed automatically."
                )
            elif reason:
                message += f" It is {reason}."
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
