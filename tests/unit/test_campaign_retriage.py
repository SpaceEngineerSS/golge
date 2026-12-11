"""The re-triage script's guards: it writes nothing without search outputs or over a report."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _bash() -> str | None:
    found = shutil.which("bash")
    if found is None:
        return None
    try:
        probe = subprocess.run(  # noqa: S603 - the bash found on the path
            [found, "-c", "echo ok"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return found if probe.stdout.strip() == "ok" else None


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="no usable bash")


def retriage(data: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "GOLGE_DATA_DIR": data.as_posix(),
        "GOLGE_ENV_FILE": (data / "no-such-file").as_posix(),
    }
    assert BASH is not None
    return subprocess.run(  # noqa: S603 - the script under test
        [BASH, (REPO / "scripts" / "p3_campaign_retriage.sh").as_posix(), *arguments],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=environment,
    )


def test_a_campaign_without_search_outputs_is_refused(tmp_path: Path) -> None:
    result = retriage(tmp_path, "987", "tag")
    assert result.returncode == 1
    assert "has no search output" in result.stderr
    assert not (tmp_path / "previews").exists()


def test_an_existing_report_directory_is_never_written_over(tmp_path: Path) -> None:
    observed = tmp_path / "campaigns" / "campaign-987" / "search" / "observed"
    observed.mkdir(parents=True)
    (observed / "tic1_summary.json").write_text("{}", encoding="utf-8")
    earlier = tmp_path / "previews" / "campaign-987@tag"
    earlier.mkdir(parents=True)
    (earlier / "kept.txt").write_text("a reading written by hand", encoding="utf-8")
    result = retriage(tmp_path, "987", "tag")
    assert result.returncode == 1
    assert "exists; nothing written" in result.stderr
    assert [p.name for p in earlier.iterdir()] == ["kept.txt"]


def test_the_campaign_must_be_a_number(tmp_path: Path) -> None:
    assert retriage(tmp_path, "campaign-4").returncode == 2
