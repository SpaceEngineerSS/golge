"""The starters of the stage-2 scripts, with a stand-in for Python. Nothing is vetted or triaged."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
if sys.platform == "win32" and BASH and "system32" in BASH.lower():  # WSL's bash, not Git's
    BASH = None
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")
# Writes what it was called with; a star numbered 3 is withheld, one numbered 1 fails.
PYTHON = """#!/bin/bash
echo "$* data=$GOLGE_DATA_DIR tag=${GOLGE_PREVIEW_TAG:-} code=${GOLGE_CODE_COMMIT:-}" >> "$CALLS"
if [ "$2" = snapshot ]; then echo "snapshot said"; exit "${SNAPSHOT_EXIT:-0}"; fi
echo "said by $1"
case "${@: -1}" in 3) exit 3 ;; 1 | campaign-1) exit 1 ;; esac
"""


def _run(
    tmp_path: Path, script: str, *words: str, **more: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    scripts = tmp_path / "code" / "scripts"
    if not scripts.is_dir():
        scripts.mkdir(parents=True)
        (scripts.parent / "ARCHIVE_COMMIT").write_text(
            "commit=abc1234\nshort=abc1234\nbranch=synthetic\n", newline="\n"
        )
        for name in ("lib_platform.sh", "p4_vetting.sh", "p4_campaign_triage.sh"):
            shutil.copy(REPO / "scripts" / name, scripts / name)
        python = tmp_path / "venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(PYTHON, encoding="utf-8", newline="\n")
        python.chmod(0o755)
    calls = tmp_path / "calls"
    calls.unlink(missing_ok=True)
    assert BASH is not None
    done = subprocess.run(  # noqa: S603 - the script under test
        [BASH, (scripts / script).as_posix(), *words],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={
            **{k: v for k, v in os.environ.items() if k != "GOLGE_PREVIEW_TAG"},
            "GOLGE_DATA_DIR": (tmp_path / "data").as_posix(),
            "GOLGE_VENV": (tmp_path / "venv").as_posix(),
            "GOLGE_ENV_FILE": (tmp_path / "no-such-file").as_posix(),
            "CALLS": calls.as_posix(),
            **more,
        },
        timeout=120,
        check=False,
    )
    return done, calls.read_text(encoding="utf-8").splitlines() if calls.is_file() else []


def test_the_vetting_takes_one_snapshot_first_and_goes_on_after_a_failure(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, "p4_vetting.sh", "1", "2", "3")
    assert done.returncode == 1, done.stdout + done.stderr
    words = [c.split(" data=")[0].split() for c in calls]
    run = words[0][2]
    assert words[0] == ["scripts/p4_vetting.py", "snapshot", run, "1", "2", "3"]
    assert [w[1:] for w in words[1:]] == [["star", run, t] for t in ("1", "2", "3")]
    assert all("tag=abc1234" in c for c in calls)
    last = done.stdout.splitlines()[-1]
    assert "Verdicts: 2. Withheld, run again later: 3. Not written: 1." in last
    assert _run(tmp_path, "p4_vetting.sh", "2")[0].returncode == 0


def test_no_star_is_vetted_without_a_snapshot(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, "p4_vetting.sh", "2", SNAPSHOT_EXIT="1")
    assert done.returncode == 1
    assert len(calls) == 1
    assert "no star was vetted" in done.stdout


def test_the_triage_runs_each_campaign_and_records_the_commit(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, "p4_campaign_triage.sh", "1", "21")
    assert done.returncode == 1
    assert "Not written: 1." in done.stdout
    assert [c.split()[1] for c in calls] == ["campaign-1", "campaign-21"]
    assert all("code=abc1234" in c and "tag= " in c for c in calls)


@pytest.mark.parametrize("script", ["p4_vetting.sh", "p4_campaign_triage.sh"])
def test_words_that_are_not_numbers_are_refused(tmp_path: Path, script: str) -> None:
    for words in ((), ("2", "x"), ("-1",)):
        done, calls = _run(tmp_path, script, *words)
        assert done.returncode == 2
        assert calls == []
