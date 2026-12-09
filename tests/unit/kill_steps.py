# ruff: noqa: ANN401 - synthetic stand-ins take whatever the step passes
"""Child-process bodies for tests/unit/test_resume_after_kill.py (synthetic data only).

Each function does the work of one step type and dies in the middle of it
with ``os._exit``: no exception handler, no clean-up and no flush runs, as
when a server is shut down under a running step. Run as
``python kill_steps.py <function> <directory> [die]``.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

KILLED = 9


def _die_in_write(module: Any, name: str, after: int) -> None:
    """Make ``module.name`` leave half a file and end the process on its call number ``after``."""
    real = getattr(module, name)
    calls = {"n": 0}

    def dying(table: Any, where: Any, *args: Any, **kwargs: Any) -> None:
        calls["n"] += 1
        if calls["n"] < after:
            real(table, where, *args, **kwargs)
            return
        Path(str(where)).write_bytes(b"PAR1 half a file")
        os._exit(KILLED)

    setattr(module, name, dying)


def fetch(directory: Path, *, die: bool) -> None:
    """Write one star's tables as the fetch step does; die while writing the second."""
    import pyarrow.parquet as pq  # noqa: PLC0415

    from golge.campaign import fetch as fetch_module  # noqa: PLC0415

    if die:
        _die_in_write(pq, "write_table", 2)
    fetch_module.write_tables(4242, [], directory)


def _plan() -> Any:
    import pandas as pd  # noqa: PLC0415

    return pd.DataFrame(
        {
            "tic_id": [1, 2, 3],
            "role": ["basis", "basis", "retention"],
            "obsid": ["a", "b", "c"],
        }
    )


def bases(directory: Path, *, die: bool) -> None:
    """Decide one CCD-sector as the bases step does; die while the basis file is written."""
    import numpy as np  # noqa: PLC0415

    from golge.cotrend import apply, stream_bases  # noqa: PLC0415

    key = (21, 1, 1)

    def run(_key: tuple[int, int, int], _sample: Any) -> dict[str, Any]:
        if die:
            real = np.savez_compressed

            def dying(handle: Any, **arrays: Any) -> None:
                del arrays
                handle.write(b"PK half a basis")
                handle.flush()
                os._exit(KILLED)

            apply.np.savez_compressed = dying
            del real
        apply.save_basis(
            directory / "bases", key, np.arange(3.0), np.ones((1, 3)), {"synthetic": True}
        )
        summary = {"basis": True, "n_basis": 2, "retention_measurable": True}
        stream_bases.write_text(
            directory / "retention" / "s0021_c1_1_summary.json", __import__("json").dumps(summary)
        )
        return summary

    stream_bases.build_key(
        key,
        (lambda _k: _plan(), lambda plan: plan.assign(path="x"), run),
        {"basis_min": 2},
        directory,
    )


def bases_before_decision(directory: Path, *, die: bool) -> None:
    """Die after the plan of a CCD-sector is written and before anything is decided."""
    from golge.cotrend import stream_bases  # noqa: PLC0415

    def fetch_files(plan: Any) -> Any:
        if die:
            os._exit(KILLED)
        return plan.assign(path="x")

    def run(_key: tuple[int, int, int], _sample: Any) -> dict[str, Any]:
        summary = {"basis": False, "n_basis": 2, "retention_measurable": True}
        stream_bases.write_text(
            directory / "retention" / "s0021_c1_1_summary.json", __import__("json").dumps(summary)
        )
        return summary

    stream_bases.build_key(
        (21, 1, 1), (lambda _k: _plan(), fetch_files, run), {"basis_min": 2}, directory
    )


def job(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A search-like job: star 2 ends the whole run (its parent) on the first attempt."""
    marker = Path(str(spec["log_dir"])).parent / "killed_once"
    if int(spec["tic_id"]) == 2 and not marker.exists():
        marker.write_text("x", encoding="utf-8")
        import psutil  # noqa: PLC0415

        psutil.Process(os.getppid()).kill()
        os._exit(KILLED)
    out = Path(str(spec["log_dir"])).parent / f"tic{int(spec['tic_id'])}_summary.json"
    out.write_text("{}", encoding="utf-8")
    return {"value": int(spec["tic_id"])}


def jobs(directory: Path) -> list[dict[str, Any]]:
    """Return three search-like jobs of one run (synthetic)."""
    return [
        {
            "tic_id": t,
            "step": "search",
            "variant": "observed",
            "config_hash": "synthetic",
            "log_dir": str(directory / "logs"),
        }
        for t in (1, 2, 3)
    ]


def search(directory: Path, *, die: bool) -> None:
    """Run the three jobs through the campaign runner, one worker (the order is then fixed)."""
    from golge.campaign.runner import run_jobs  # noqa: PLC0415

    del die
    run_jobs(job, jobs(directory), directory / "manifest.duckdb", workers=1)


if __name__ == "__main__":
    {
        "fetch": fetch,
        "bases": bases,
        "bases_before_decision": bases_before_decision,
        "search": search,
    }[sys.argv[1]](Path(sys.argv[2]), die=len(sys.argv) > 3)
