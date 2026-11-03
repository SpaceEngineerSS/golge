"""Run lock of a campaign directory."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from golge.campaign.lock import LOCK_NAME, RunLock, RunLockError, read_lock
from golge.cli import app


def _dead_pid() -> int:
    """Return the PID of a process that has exited."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_second_run_refuses_while_the_lock_is_held(tmp_path: Path) -> None:
    with RunLock(tmp_path, "first") as first:
        assert read_lock(tmp_path)["run_id"] == first.run_id
        with pytest.raises(RunLockError, match="held"), RunLock(tmp_path, "second"):
            pass
        assert read_lock(tmp_path)["run_id"] == first.run_id
    assert read_lock(tmp_path) is None


def test_a_dead_lock_is_reported_and_kept(tmp_path: Path) -> None:
    record = {
        "run_id": "dead-run",
        "pid": _dead_pid(),
        "host": __import__("socket").gethostname(),
        "command": "far",
        "started_utc": "2026-11-03T16:55:48+00:00",
    }
    (tmp_path / LOCK_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RunLockError, match=r"stale.*dead-run.*never removed automatically"):
        RunLock(tmp_path, "new").__enter__()
    assert read_lock(tmp_path)["run_id"] == "dead-run"


def test_a_lock_from_another_host_counts_as_held(tmp_path: Path) -> None:
    record = {"run_id": "elsewhere", "pid": os.getpid(), "host": "another-host", "command": "x"}
    (tmp_path / LOCK_NAME).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RunLockError, match="foreign"):
        RunLock(tmp_path, "new").__enter__()


def test_release_leaves_another_runs_lock_alone(tmp_path: Path) -> None:
    lock = RunLock(tmp_path, "mine").__enter__()
    other = {**read_lock(tmp_path), "run_id": "someone-else"}
    (tmp_path / LOCK_NAME).write_text(json.dumps(other), encoding="utf-8")
    lock.__exit__(None, None, None)
    assert read_lock(tmp_path)["run_id"] == "someone-else"


def test_a_locked_command_refuses_to_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("GOLGE_DATA_DIR", str(data))
    from golge.campaign.store import campaign_dir  # noqa: PLC0415
    from golge.config import load_config  # noqa: PLC0415

    root = campaign_dir(load_config("selection")["sample"]["name"])
    with RunLock(root, "another run"):
        result = CliRunner().invoke(app, ["coverage"])
    assert result.exit_code == 3
    assert "refusing to start" in result.output
    assert "another run" in result.output
