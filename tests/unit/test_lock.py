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


def _other_session(host: str, seconds_earlier: float) -> dict[str, object]:
    from golge.campaign.lock import session_started  # noqa: PLC0415

    return {"host": host, "started": session_started() - seconds_earlier}


def test_a_lock_records_the_session_it_was_taken_in(tmp_path: Path) -> None:
    from golge.campaign.lock import lock_reason, session  # noqa: PLC0415

    with RunLock(tmp_path, "first"):
        record = read_lock(tmp_path)
        assert record["session"]["host"] == session()["host"]
        assert lock_reason(record)[0] == "held"


def test_a_lock_of_an_earlier_session_of_this_host_is_stale_whatever_its_pid() -> None:
    from golge.campaign.lock import lock_reason  # noqa: PLC0415

    host = __import__("socket").gethostname()
    # A live process number (this one): after a restart the number says nothing.
    record = {"pid": os.getpid(), "host": host, "session": _other_session(host, 3600.0)}
    state, reason = lock_reason(record)
    assert state == "stale"
    assert "earlier session" in reason
    # Within the tolerance of the clock it is the same session, and the process is alive.
    record["session"] = _other_session(host, 5.0)
    assert lock_reason(record)[0] == "held"


def test_a_lock_of_another_host_is_stale_only_when_single_session_is_declared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from golge.campaign.lock import SINGLE_SESSION_ENV, lock_reason  # noqa: PLC0415

    record = {"pid": 1, "host": "jupyter-old", "session": _other_session("jupyter-old", 3600.0)}
    monkeypatch.delenv(SINGLE_SESSION_ENV, raising=False)
    state, reason = lock_reason(record)
    assert state == "foreign"
    assert SINGLE_SESSION_ENV in reason
    monkeypatch.setenv(SINGLE_SESSION_ENV, "1")
    state, reason = lock_reason(record)
    assert state == "stale"
    assert "jupyter-old" in reason
    # A lock without a session record, or of a session that is not earlier, stays foreign.
    assert lock_reason({"pid": 1, "host": "jupyter-old"})[0] == "foreign"
    later = {"pid": 1, "host": "elsewhere", "session": _other_session("elsewhere", -3600.0)}
    assert lock_reason(later)[0] == "foreign"
