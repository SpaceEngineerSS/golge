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
import os
from collections.abc import Mapping
from typing import Any

import psutil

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


def background(cfg: Mapping[str, Any]) -> None:
    """Lower this process's CPU and I/O priority and limit its library threads."""
    process = psutil.Process()
    process.nice(_priority_value(str(cfg["priority"])))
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
    return int(psutil.Process().nice()) == _priority_value(str(cfg["priority"]))
