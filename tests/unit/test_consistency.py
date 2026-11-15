"""Output consistency check and logical run IDs."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from golge.campaign.consistency import (
    InconsistentOutputsError,
    check_frame_hash,
    check_outputs,
    summary_records,
)
from golge.campaign.runner import logical_run, run_jobs


def _summary(directory: Path, tic: int, digest: str, run_id: str | None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"tic{tic}_summary.json"
    record: dict[str, Any] = {"tic_id": tic, "family": directory.name, "config_hash": digest}
    if run_id is not None:
        record["run_id"] = run_id
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_consistent_outputs_pass(tmp_path: Path) -> None:
    for tic in (1, 2, 3):
        _summary(tmp_path / "shuffle", tic, "h1", "run-a")
        _summary(tmp_path / "inverted", tic, "h1", "run-a")
    records = summary_records([tmp_path / "shuffle", tmp_path / "inverted"])
    assert check_outputs(records, ("pilot", "far"), overrides=[]) == ("h1", "run-a")


def test_a_different_hash_is_refused_and_named(tmp_path: Path) -> None:
    for tic in (1, 2):
        _summary(tmp_path / "shuffle", tic, "h1", None)
    odd = _summary(tmp_path / "shuffle", 3, "h2", None)
    records = summary_records([tmp_path / "shuffle"])
    with pytest.raises(InconsistentOutputsError) as error:
        check_outputs(records, ("pilot", "far"), overrides=[])
    assert str(odd) in str(error.value)
    assert "h2" in str(error.value)


def test_a_different_run_id_is_refused(tmp_path: Path) -> None:
    _summary(tmp_path / "shuffle", 1, "h1", "run-a")
    _summary(tmp_path / "shuffle", 2, "h1", "run-b")
    with pytest.raises(InconsistentOutputsError, match="run-b"):
        check_outputs(summary_records([tmp_path / "shuffle"]), ("pilot", "far"), overrides=[])


def _override(digest: str) -> list[Mapping[str, Any]]:
    return [
        {
            "campaign": "pilot",
            "step": "far",
            "tic_ids": [3],
            "variants": ["shuffle"],
            "config_hash": digest,
            "run_id": "",
            "reason": "test",
            "commit": "abc1234",
        }
    ]


def test_a_listed_override_is_allowed_only_with_its_listed_values(tmp_path: Path) -> None:
    for tic in (1, 2):
        _summary(tmp_path / "shuffle", tic, "h1", None)
    _summary(tmp_path / "shuffle", 3, "h2", None)
    records = summary_records([tmp_path / "shuffle"])
    assert check_outputs(records, ("pilot", "far"), overrides=_override("h2")) == (
        "h1",
        "unrecorded",
    )
    with pytest.raises(InconsistentOutputsError, match="abc1234"):
        check_outputs(records, ("pilot", "far"), overrides=_override("h3"))
    with pytest.raises(InconsistentOutputsError):
        check_outputs(records, ("other", "far"), overrides=_override("h2"))


def test_a_retired_override_exempts_nothing(tmp_path: Path) -> None:
    retired = [{**_override("h2")[0], "retired": "outputs archived"}]
    for tic in (1, 2, 3):
        _summary(tmp_path / "shuffle", tic, "h1", "run-a")
    records = summary_records([tmp_path / "shuffle"])
    assert check_outputs(records, ("pilot", "far"), overrides=retired) == ("h1", "run-a")
    _summary(tmp_path / "shuffle", 3, "h2", None)
    with pytest.raises(InconsistentOutputsError, match="h2"):
        check_outputs(summary_records([tmp_path / "shuffle"]), ("pilot", "far"), overrides=retired)


def test_a_table_with_two_hashes_is_refused(tmp_path: Path) -> None:
    frame = pd.DataFrame({"config_hash": ["a", "a", "b"]})
    with pytest.raises(InconsistentOutputsError, match=r"selection.parquet"):
        check_frame_hash(frame, "config_hash", tmp_path / "selection.parquet")
    assert check_frame_hash(frame.iloc[:2], "config_hash", tmp_path / "x") == "a"


def test_a_resumed_run_keeps_its_run_id(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.duckdb"
    first = logical_run(manifest, "search", "h1", "attempt-1")
    assert first == "attempt-1"
    assert logical_run(manifest, "search", "h1", "attempt-2") == "attempt-1"
    assert logical_run(manifest, "search", "h2", "attempt-3") == "attempt-3"


def record_run_id(job: Mapping[str, Any]) -> dict[str, Any]:
    return {"run_id": job["run_id"]}


def test_jobs_receive_the_logical_run_id(tmp_path: Path) -> None:
    jobs = [
        {"tic_id": t, "step": "s", "variant": "v", "config_hash": "h", "log_dir": str(tmp_path)}
        for t in (1, 2)
    ]
    outcomes = run_jobs(record_run_id, jobs, tmp_path / "m.duckdb", 1, attempt_id="attempt-9")
    assert {o["summary"]["run_id"] for o in outcomes} == {"attempt-9"}
    mixed = [*jobs, {**jobs[0], "tic_id": 3, "config_hash": "other"}]
    with pytest.raises(ValueError, match="share step"):
        run_jobs(record_run_id, mixed, tmp_path / "m2.duckdb", 1)
