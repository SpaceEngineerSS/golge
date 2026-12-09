"""Run golge as a background workload that never competes with the user's programs.

``background`` lowers the CPU and I/O priority of the current process and
limits numerical libraries to a few threads. It is applied by the CLI at
start-up (so every command and the processes it starts run low) and again in
every job-runner worker. Settings: ``configs/runtime.toml [process]``.

On Windows the priority is a priority class: "idle" is IDLE_PRIORITY_CLASS
("Low" in Task Manager), "below_normal" BELOW_NORMAL_PRIORITY_CLASS; child
processes inherit it. Elsewhere the same names map to nice 19 and 10.

Thread limit: numpy's OpenBLAS starts one thread per core in every process,
so four workers on 16 cores ran about 50 threads each and saturated the
machine (2026-11-04). The limit is set through the environment (read by the
libraries when a child process loads them) and through threadpoolctl for
libraries already loaded.
"""

import contextlib
import logging
import os
from collections.abc import Mapping
from typing import Any

import psutil

_LOG = logging.getLogger(__name__)
THREAD_VARIABLES = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)
NICE = {"below_normal": 10, "idle": 19, "normal": 0}


WINDOWS_CLASSES = {
    "below_normal": "BELOW_NORMAL_PRIORITY_CLASS",
    "idle": "IDLE_PRIORITY_CLASS",
    "normal": "NORMAL_PRIORITY_CLASS",
}


def _priority_value(name: str) -> int:
    """Return the Windows priority class (psutil constant) or, elsewhere, the nice value."""
    value = getattr(psutil, WINDOWS_CLASSES[name], None)
    return int(value) if value is not None else NICE[name]


def lower_priority(process: psutil.Process, name: str) -> bool:
    """Set the CPU priority ``name``; return whether the process now runs at it or lower.

    Outside Windows the priority is a nice value, and a process without
    privileges may only raise it: when the process is already nicer than
    asked (a chain reniced it to 19, the configuration asks for 10) nothing
    is changed, because the call would be refused (EPERM) and the process
    is already further in the background. A refusal for any other reason is
    logged and not fatal: a search must not stop because a host forbids a
    priority change.
    """
    wanted = _priority_value(name)
    posix = getattr(psutil, WINDOWS_CLASSES[name], None) is None
    try:
        if posix and int(process.nice()) >= wanted:
            return True
        process.nice(wanted)
    except (psutil.AccessDenied, PermissionError) as error:
        _LOG.warning("CPU priority %r not set (%s); running at %s", name, error, process.nice())
        return False
    return True


def background(cfg: Mapping[str, Any]) -> None:
    """Lower this process's CPU and I/O priority and limit its library threads."""
    process = psutil.Process()
    lower_priority(process, str(cfg["priority"]))
    if str(cfg.get("io_priority", "normal")) == "low":
        with contextlib.suppress(AttributeError, psutil.Error, OSError):
            low = getattr(psutil, "IOPRIO_LOW", None)
            process.ionice(low if low is not None else psutil.IOPRIO_CLASS_IDLE)
    threads = str(int(cfg["blas_threads"]))
    for name in THREAD_VARIABLES:
        os.environ[name] = threads
    with contextlib.suppress(ImportError):
        from threadpoolctl import threadpool_limits  # noqa: PLC0415

        threadpool_limits(int(threads))


def is_background(cfg: Mapping[str, Any]) -> bool:
    """Return whether this process runs at the configured priority."""
    wanted = _priority_value(str(cfg["priority"]))
    current = int(psutil.Process().nice())
    if getattr(psutil, WINDOWS_CLASSES[str(cfg["priority"])], None) is None:
        return current >= wanted
    return current == wanted
