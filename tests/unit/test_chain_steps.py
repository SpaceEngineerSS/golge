"""The step runner of the detached chains (scripts/lib_chain.sh): a chain killed in a step resumes.

The steps here are synthetic shell commands. The chain is run by bash, as
on both platforms (Git Bash on Windows); the tests are skipped where no
usable bash is found.
"""

import shutil
import subprocess
import time
from pathlib import Path

import psutil
import pytest

REPO = Path(__file__).resolve().parents[2]
CHAIN = """
set -u
main="$1/chain.log"
steps="$1/steps"
mkdir -p "$steps"
. "$2/scripts/lib_chain.sh"
note "### CHAIN START synthetic"
run s1_select 0 bash -c "echo selected >> '$1/select.runs'"
run s2_fetch 0 bash -c "echo started >> '$1/fetch.runs'; if [ -f '$1/slow' ]; then sleep 60; fi; echo fetched"
run s3_search 0 bash -c "echo searched >> '$1/search.runs'"
finish DONE "synthetic searched" 0
"""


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


def _posix(path: Path) -> str:
    """Return the path as bash takes it (Git Bash reads C:/x forms)."""
    return path.as_posix()


def _start(tmp_path: Path) -> subprocess.Popen[bytes]:
    script = tmp_path / "chain.sh"
    script.write_text(CHAIN, encoding="utf-8", newline="\n")
    assert BASH is not None
    return subprocess.Popen(  # noqa: S603 - the synthetic chain above
        [BASH, _posix(script), _posix(tmp_path), _posix(REPO)]
    )


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    try:
        family = [
            psutil.Process(process.pid),
            *psutil.Process(process.pid).children(recursive=True),
        ]
    except psutil.Error:
        family = []
    for member in family:
        try:
            member.kill()
        except psutil.Error:
            continue
    process.wait(timeout=30)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def test_a_chain_killed_in_a_step_resumes_at_that_step(tmp_path: Path) -> None:
    (tmp_path / "slow").write_text("x", encoding="utf-8")
    chain = _start(tmp_path)
    deadline = time.monotonic() + 60
    while not _lines(tmp_path / "fetch.runs") and time.monotonic() < deadline:
        time.sleep(0.2)
    assert _lines(tmp_path / "fetch.runs") == ["started"]
    _kill_tree(chain)
    steps = tmp_path / "steps"
    # The finished step is marked; the step that was killed is not, and nothing after it ran.
    assert (steps / "s1_select.done").read_text(encoding="utf-8").strip() == "0"
    assert not (steps / "s2_fetch.done").exists()
    assert not (tmp_path / "search.runs").exists()
    assert not any("### CHAIN DONE" in line for line in _lines(tmp_path / "chain.log"))

    (tmp_path / "slow").unlink()
    again = _start(tmp_path)
    assert again.wait(timeout=120) == 0
    log = _lines(tmp_path / "chain.log")
    assert any("skip  s1_select (done earlier)" in line for line in log)
    assert _lines(tmp_path / "select.runs") == ["selected"]  # not run a second time
    assert _lines(tmp_path / "fetch.runs") == ["started", "started"]  # run again
    assert _lines(tmp_path / "search.runs") == ["searched"]
    assert log[-1].endswith("### CHAIN DONE synthetic searched")

    # A third run finds everything done and repeats nothing.
    assert _start(tmp_path).wait(timeout=120) == 0
    assert _lines(tmp_path / "fetch.runs") == ["started", "started"]
    assert _lines(tmp_path / "search.runs") == ["searched"]


def test_a_failed_step_stops_the_chain_and_is_not_marked(tmp_path: Path) -> None:
    script = tmp_path / "chain.sh"
    body = CHAIN.replace('echo fetched"', 'echo fetched; exit 7"')
    script.write_text(body, encoding="utf-8", newline="\n")
    assert BASH is not None
    result = subprocess.run(  # noqa: S603 - the synthetic chain above
        [BASH, _posix(script), _posix(tmp_path), _posix(REPO)], check=False, timeout=120
    )
    assert result.returncode == 7
    assert not (tmp_path / "steps" / "s2_fetch.done").exists()
    assert _lines(tmp_path / "chain.log")[-1].endswith("### CHAIN FAILED at s2_fetch")
    assert not (tmp_path / "search.runs").exists()
