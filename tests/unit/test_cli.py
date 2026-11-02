import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from golge import __version__
from golge.campaign.store import record_run
from golge.cli import app
from golge.config import config_files, config_hash, configs_dir


@pytest.fixture(autouse=True)
def light_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    # The full import check runs through `golge info` itself in CI; importing the
    # whole science stack into the test process slows unrelated tests.
    monkeypatch.setattr("golge.cli.MAIN_STACK", ("numpy",))


def test_info_reports_versions_and_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path / "data"))
    result = CliRunner().invoke(app, ["info", "--no-bridge"])
    assert result.exit_code == 0, result.output
    assert f"golge {__version__}" in result.output
    assert str((tmp_path / "data").resolve()) in result.output
    assert "config: " in result.output
    assert "triceratops bridge: skipped (--no-bridge)" in result.output
    assert "FAIL" not in result.output


def test_info_fails_for_data_dir_inside_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("GOLGE_DATA_DIR", str(repo / "data"))
    result = CliRunner().invoke(app, ["info", "--no-bridge"])
    assert result.exit_code == 1
    assert "data dir: FAIL" in result.output


def test_record_run_appends_config_hash(tmp_path: Path) -> None:
    digest = record_run(tmp_path, "unit-test")
    record_run(tmp_path, "unit-test-2")
    lines = [
        json.loads(x) for x in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [x["command"] for x in lines] == ["unit-test", "unit-test-2"]
    assert digest == config_hash(config_files(configs_dir()))
    assert lines[0]["config_hash"] == digest
