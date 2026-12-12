"""The foreground runner (scripts/p3_campaign_foreground.sh) and its notebook.

The chain and the watcher here are synthetic stand-ins with the real
scripts' names and log lines; the runner and the platform library are the
real ones, copied next to them. Run by bash, as on both platforms; skipped
where no usable bash is found.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import psutil
import pytest

REPO = Path(__file__).resolve().parents[2]
NUMBER = "987"  # no campaign of the queue has this number
CHAIN = """
set -u
runs="$GOLGE_DATA_DIR/runs"
main="$runs/p3_campaign${1}_chain.log"
steps="$runs/p3_campaign${1}_chain"
. "$(dirname "$0")/lib_chain.sh"
note "### CHAIN START synthetic (queue enabled: ${GOLGE_QUEUE_ENABLED:-no})"
run c00_select 0 bash -c "echo 'synthetic: selected 3 stars'"
run c01_fetch 0 bash -c "echo 'synthetic: batch of 3'; echo x >> '$runs/fetch.runs'; if [ -f '$runs/slow' ]; then sleep 60; fi"
finish DONE "campaign-$1 searched; synthetic" 0
"""
WATCH = """
set -u
runs="$GOLGE_DATA_DIR/runs"
echo "$(date -u +%FT%TZ) ### WATCH END synthetic reports" >> "$runs/p3_campaign${1}_watch.log"
mkdir -p "$runs/p3_campaign${1}_chain/watch_launched"
echo x > "$runs/p3_campaign${1}_chain/watch_launched/done"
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
needs_bash = pytest.mark.skipif(BASH is None, reason="no usable bash")


def _code(tmp_path: Path) -> Path:
    scripts = tmp_path / "code" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("lib_platform.sh", "lib_chain.sh", "p3_campaign_foreground.sh"):
        shutil.copy(REPO / "scripts" / name, scripts / name)
    (scripts / "p3_campaign_chain.sh").write_text(CHAIN, encoding="utf-8", newline="\n")
    (scripts / "p3_campaign_watch.sh").write_text(WATCH, encoding="utf-8", newline="\n")
    (tmp_path / "code" / "ARCHIVE_COMMIT").write_text(
        "commit=0000\nshort=0000\nbranch=synthetic\n", encoding="utf-8", newline="\n"
    )
    (tmp_path / "data" / "runs").mkdir(parents=True)
    return scripts / "p3_campaign_foreground.sh"


def _start(tmp_path: Path, script: Path) -> subprocess.Popen[str]:
    environment = {
        **os.environ,
        "GOLGE_DATA_DIR": (tmp_path / "data").as_posix(),
        "GOLGE_ENV_FILE": (tmp_path / "no-such-file").as_posix(),
        "GOLGE_QUEUE_ENABLED": "1",
    }
    assert BASH is not None
    return subprocess.Popen(  # noqa: S603 - the runner under test
        [BASH, script.as_posix(), NUMBER],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=environment,
    )


def _family() -> list[psutil.Process]:
    """Return the processes of this test's synthetic campaign."""
    found = []
    for process in psutil.process_iter(["cmdline"]):
        line = " ".join(process.info["cmdline"] or [])
        if (
            f"p3_campaign_chain.sh {NUMBER}" in line
            or f"p3_campaign_foreground.sh {NUMBER}" in line
        ):
            found.append(process)
    return found


def _kill(run: subprocess.Popen[str]) -> None:
    members = _family()
    for member in members:
        try:
            members.extend(member.children(recursive=True))
        except psutil.Error:
            continue
    for member in members:
        try:
            member.kill()
        except psutil.Error:
            continue
    run.kill()
    run.wait(timeout=30)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


@needs_bash
def test_the_runner_prints_the_logs_and_nothing_else(tmp_path: Path) -> None:
    run = _start(tmp_path, _code(tmp_path))
    out, _ = run.communicate(timeout=300)
    assert run.returncode == 0, out
    printed = out.splitlines()
    runs = tmp_path / "data" / "runs"
    steps = runs / f"p3_campaign{NUMBER}_chain"
    written = (
        _lines(runs / f"p3_campaign{NUMBER}_chain.log")
        + _lines(runs / f"p3_campaign{NUMBER}_watch.log")
        + _lines(steps / "c00_select.log")
        + _lines(steps / "c01_fetch.log")
    )
    # The first line and the last two are the runner's own; every line
    # between them is a line a step, the chain or the watcher wrote.
    assert printed[0].startswith(f"campaign-{NUMBER} in the foreground: code 0000 (synthetic)")
    assert printed[-2].startswith(f"campaign-{NUMBER}: ### CHAIN DONE campaign-{NUMBER} searched")
    assert printed[-1].startswith("watcher: ### WATCH END synthetic reports")
    assert [line for line in printed[1:-2] if line not in written] == []
    assert any("### CHAIN START synthetic (queue enabled: 1)" in line for line in printed)
    assert (steps / "watch_launched" / "done").is_file()


@needs_bash
def test_a_runner_killed_in_a_step_continues_with_the_same_command(tmp_path: Path) -> None:
    script = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    steps = runs / f"p3_campaign{NUMBER}_chain"
    (runs / "slow").write_text("x", encoding="utf-8")
    run = _start(tmp_path, script)
    deadline = time.monotonic() + 120
    while not _lines(runs / "fetch.runs") and time.monotonic() < deadline:
        time.sleep(0.2)
    started = _lines(runs / "fetch.runs")
    _kill(run)
    assert started == ["x"], run.stdout.read() if run.stdout else ""
    assert (steps / "c00_select.done").is_file()
    assert not (steps / "c01_fetch.done").exists()

    (runs / "slow").unlink()
    again = _start(tmp_path, script)
    out, _ = again.communicate(timeout=300)
    assert again.returncode == 0, out
    log = _lines(runs / f"p3_campaign{NUMBER}_chain.log")
    assert any("skip  c00_select (done earlier)" in line for line in log)
    assert _lines(runs / "fetch.runs") == ["x", "x"]
    assert f"### CHAIN DONE campaign-{NUMBER} searched" in log[-1]

    # A third start finds the campaign finished and runs nothing.
    third = _start(tmp_path, script)
    out, _ = third.communicate(timeout=300)
    assert third.returncode == 0, out
    assert "chain: finished earlier" in out
    assert "watcher: its reports are written" in out
    assert _lines(runs / "fetch.runs") == ["x", "x"]


def test_the_notebook_is_one_cell_that_runs_the_runner() -> None:
    notebook = json.loads((REPO / "notebooks" / "tike_run.ipynb").read_text(encoding="utf-8"))
    cells = [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]
    assert len(cells) == 1
    source = "".join(cells[0]["source"])
    compile(source, "tike_run.ipynb", "exec")
    # Nothing to edit: the cell is one statement that runs a file of the code.
    assert "scripts/tike_run_cell.py" in source
    assert len(source.splitlines()) == 2
    assert cells[0]["outputs"] == []
    script = (REPO / "scripts" / "tike_run_cell.py").read_text(encoding="utf-8")
    assert "p3_campaign_series.sh" in script
    # The campaigns are asked for, so no file is edited for a run.
    assert "input(" in script
    # Real work only: no timer, and nothing printed while it waits.
    assert "sleep" not in script
    assert "while True" not in script
