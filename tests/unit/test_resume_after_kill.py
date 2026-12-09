"""Every step type resumes after its process dies in the middle (synthetic data only).

A JupyterHub server may be shut down under a running chain. Each test runs
one step type in a child process that ends itself with ``os._exit`` at the
worst moment (tests/unit/kill_steps.py), checks that nothing unfinished
counts as done, and then runs the step again to its end.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from golge.campaign.fetch import fetch_indexed_in_batches
from golge.campaign.runner import done_jobs
from golge.cotrend import stream_bases
from golge.data.atomic import replacing, write_text

HERE = Path(__file__).parent
KILLED = 9


def _child(step: str, directory: Path, *, die: bool) -> int:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(HERE), *sys.path])}
    command = [sys.executable, str(HERE / "kill_steps.py"), step, str(directory)]
    return subprocess.run([*command, "die"] if die else command, env=env, check=False).returncode  # noqa: S603


def test_a_file_is_replaced_whole_or_not_at_all(tmp_path: Path) -> None:
    target = tmp_path / "table.json"
    write_text(target, "first")

    def interrupted() -> None:
        with replacing(target) as partial:
            partial.write_text("half of the sec", encoding="utf-8")
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        interrupted()
    assert target.read_text(encoding="utf-8") == "first"
    assert list(tmp_path.iterdir()) == [target]


def test_fetch_killed_while_writing_a_star_fetches_that_star_again(tmp_path: Path) -> None:
    assert _child("fetch", tmp_path, die=True) == KILLED
    # The points table was finished, the segments table was not: the star is not fetched.
    assert (tmp_path / "tic4242_points.parquet").is_file()
    assert not (tmp_path / "tic4242_segments.parquet").exists()
    asked: list[list[int]] = []

    def refetch(part: dict[int, list[tuple[str, str]]], *_rest: object) -> list[object]:
        asked.append(sorted(part))
        return []

    import golge.campaign.fetch as fetch_module  # noqa: PLC0415

    real = fetch_module.fetch_indexed
    fetch_module.fetch_indexed = refetch  # type: ignore[assignment]
    try:
        fetch_indexed_in_batches(
            {4242: [("QLP", "u")]}, tmp_path, connections=1, batch=10, after_batch=lambda _r: None
        )
    finally:
        fetch_module.fetch_indexed = real
    assert asked == [[4242]]
    assert _child("fetch", tmp_path, die=False) == 0
    assert len(pd.read_parquet(tmp_path / "tic4242_segments.parquet")) == 0


def test_bases_killed_while_writing_a_basis_leaves_the_sector_pending(tmp_path: Path) -> None:
    key = (21, 1, 1)
    assert _child("bases", tmp_path, die=True) == KILLED
    assert stream_bases.status(key, tmp_path / "bases", tmp_path) == "pending"
    assert not list((tmp_path / "bases").glob("*.npz"))
    assert _child("bases", tmp_path, die=False) == 0
    assert stream_bases.status(key, tmp_path / "bases", tmp_path) == "basis"
    summary = json.loads((tmp_path / "retention" / "s0021_c1_1_summary.json").read_text("utf-8"))
    assert summary["basis"] is True


def test_bases_killed_before_the_decision_decides_on_the_rerun(tmp_path: Path) -> None:
    key = (21, 1, 1)
    assert _child("bases_before_decision", tmp_path, die=True) == KILLED
    # The plan exists, no decision does: a plan alone decides nothing.
    assert (tmp_path / "retention" / "s0021_c1_1_plan.parquet").is_file()
    assert stream_bases.status(key, tmp_path / "bases", tmp_path) == "pending"
    assert _child("bases_before_decision", tmp_path, die=False) == 0
    assert stream_bases.status(key, tmp_path / "bases", tmp_path) == "none"


def test_search_killed_in_a_job_reruns_only_what_was_not_recorded(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.duckdb"
    assert _child("search", tmp_path, die=True) != 0
    # Star 1 was recorded before the run died in star 2; star 3 never started.
    assert done_jobs(manifest, "search", "synthetic") == {(1, "observed")}
    assert not (tmp_path / "tic3_summary.json").exists()
    first = (tmp_path / "tic1_summary.json").stat().st_mtime_ns
    assert _child("search", tmp_path, die=False) == 0
    assert done_jobs(manifest, "search", "synthetic") == {(t, "observed") for t in (1, 2, 3)}
    assert (tmp_path / "tic1_summary.json").stat().st_mtime_ns == first
