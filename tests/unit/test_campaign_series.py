"""The series runner, the one-line status and the notebook's cell script.

The chain and the watcher are synthetic stand-ins with the real scripts'
names and log lines; the series runner, the foreground runner, the status
script and the platform library are the real ones, copied next to them.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
FIRST, SECOND = "981", "982"  # no campaign of the queue has these numbers
CHAIN = """
set -u
runs="$GOLGE_DATA_DIR/runs"
main="$runs/p3_campaign${1}_chain.log"
steps="$runs/p3_campaign${1}_chain"
mkdir -p "$steps"
. "$(dirname "$0")/lib_chain.sh"
note "### CHAIN START synthetic"
run c00_select 0 bash -c "echo 'synthetic: selected 3 stars'"
echo x >> "$runs/chain_runs_$1"
if [ -f "$runs/fail_$1" ]; then finish FAILED "at synthetic step" 1; fi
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


def _code(tmp_path: Path, commit: str = "0000") -> Path:
    scripts = tmp_path / "code" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in (
        "lib_platform.sh",
        "lib_chain.sh",
        "p3_campaign_foreground.sh",
        "p3_campaign_series.sh",
        "p3_campaign_status.sh",
    ):
        shutil.copy(REPO / "scripts" / name, scripts / name)
    (scripts / "p3_campaign_chain.sh").write_text(CHAIN, encoding="utf-8", newline="\n")
    (scripts / "p3_campaign_watch.sh").write_text(WATCH, encoding="utf-8", newline="\n")
    (tmp_path / "code" / "ARCHIVE_COMMIT").write_text(
        f"commit={commit}\nshort={commit}\nbranch=synthetic\n", encoding="utf-8", newline="\n"
    )
    (tmp_path / "data" / "runs").mkdir(parents=True, exist_ok=True)
    return scripts


def _run(
    tmp_path: Path, script: Path, *words: str, **more: str
) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "GOLGE_DATA_DIR": (tmp_path / "data").as_posix(),
        "GOLGE_ENV_FILE": (tmp_path / "no-such-file").as_posix(),
        "GOLGE_QUEUE_ENABLED": "1",
        **more,
    }
    assert BASH is not None
    return subprocess.run(  # noqa: S603 - the scripts under test
        [BASH, script.as_posix(), *words],
        capture_output=True,
        text=True,
        env=environment,
        timeout=600,
        check=False,
    )


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


@needs_bash
def test_a_failed_campaign_is_logged_and_the_next_one_runs(tmp_path: Path) -> None:
    scripts = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    (runs / f"fail_{FIRST}").write_text("x", encoding="utf-8")
    first = _run(tmp_path, scripts / "p3_campaign_series.sh", f"{FIRST}-{SECOND}")
    assert first.returncode == 1, first.stdout + first.stderr
    log = _lines(runs / "p3_campaign_series.log")
    assert any(f"campaign-{FIRST}: NOT FINISHED" in line and "CHAIN FAILED" in line for line in log)
    assert any(f"campaign-{SECOND}: finished (searched, reports written)" in line for line in log)
    assert "1 finished now, 0 finished earlier, 1 not finished" in log[-1]
    # Every line of the series log was printed as well.
    assert [line for line in log if line not in first.stdout.splitlines()] == []

    # Run again: the finished campaign is skipped, the failed one is run again.
    (runs / f"fail_{FIRST}").unlink()
    again = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND)
    assert again.returncode == 0, again.stdout + again.stderr
    log = _lines(runs / "p3_campaign_series.log")
    assert any(f"campaign-{SECOND}: finished earlier, skipped" in line for line in log)
    assert "1 finished now, 1 finished earlier, 0 not finished" in log[-1]
    assert _lines(runs / f"chain_runs_{FIRST}") == ["x", "x"]
    assert _lines(runs / f"chain_runs_{SECOND}") == ["x"]
    chain = _lines(runs / f"p3_campaign{FIRST}_chain.log")
    assert any("skip  c00_select (done earlier)" in line for line in chain)


@needs_bash
def test_a_series_is_not_continued_with_another_code_version(tmp_path: Path) -> None:
    scripts = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    assert _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST).returncode == 0
    _code(tmp_path, commit="1111")
    refused = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST)
    assert refused.returncode == 3
    assert "### SERIES REFUSED" in refused.stdout
    assert "started with code 0000" in refused.stdout
    allowed = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, GOLGE_SERIES_NEW_CODE="1")
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert "0000 -> 1111" in allowed.stdout
    assert "commit=1111" in _lines(runs / "p3_campaign_series.record")
    # Another list is another series.
    other = _run(tmp_path, scripts / "p3_campaign_series.sh", SECOND)
    assert other.returncode == 0, other.stdout + other.stderr


@needs_bash
def test_the_status_is_one_line_for_each_campaign(tmp_path: Path) -> None:
    scripts = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    (runs / f"fail_{FIRST}").write_text("x", encoding="utf-8")
    _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, "983")
    status = _run(tmp_path, scripts / "p3_campaign_status.sh")
    assert status.returncode == 0, status.stdout + status.stderr
    lines = status.stdout.splitlines()
    # The time and the disk, the three campaigns of the series, the data directory.
    assert len(lines) == 5
    assert lines[1].startswith(f"campaign-{FIRST} FAILED at synthetic step")
    assert lines[2].startswith(f"campaign-{SECOND} FINISHED")
    assert lines[3].startswith("campaign-983 FINISHED")
    one = _run(tmp_path, scripts / "p3_campaign_status.sh", "984")
    assert one.stdout.splitlines()[1].split() == ["campaign-984", "not", "begun"]
    # The sizes: of the data directory in the first line, of each campaign in its own.
    assert all("size: tables" in line and "reports" in line for line in lines[1:4])
    assert lines[4].startswith("data directory")
    assert "raw cache" in lines[4]
    some = _run(tmp_path, scripts / "p3_campaign_status.sh", GOLGE_STATUS_SIZES="campaigns")
    assert len(some.stdout.splitlines()) == 4
    bare = _run(tmp_path, scripts / "p3_campaign_status.sh", GOLGE_STATUS_SIZES="0")
    assert "GiB" not in bare.stdout


def _cell() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "tike_run_cell", REPO / "scripts" / "tike_run_cell.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["tike_run_cell"] = module
    spec.loader.exec_module(module)
    return module


def test_the_answer_at_the_prompt_may_be_numbers_and_ranges() -> None:
    cell = _cell()
    assert cell.parse("7-11") == [7, 8, 9, 10, 11]
    assert cell.parse(" 7, 8 9;9 ") == [7, 8, 9]
    assert cell.parse("4") == [4]
    assert cell.parse("") == []
    for bad in ("7-", "x", "9-7", "-3"):
        with pytest.raises(ValueError, match=r"range|number"):
            cell.parse(bad)


@needs_bash
def test_the_list_offered_is_the_next_batch_of_unfinished_campaigns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scripts = _code(tmp_path)
    configs = tmp_path / "code" / "configs"
    configs.mkdir()
    (configs / "exploratory.toml").write_text(
        f"[queue]\nseries = [{FIRST}, {SECOND}, 983, 984]\nbatch = 2\n", encoding="utf-8"
    )
    cell = _cell()
    monkeypatch.setattr(cell, "CODE", tmp_path / "code")
    monkeypatch.setattr(cell, "SHELL", BASH)
    monkeypatch.setenv("GOLGE_DATA_DIR", (tmp_path / "data").as_posix())
    monkeypatch.setenv("GOLGE_ENV_FILE", (tmp_path / "no-such-file").as_posix())
    monkeypatch.delenv("GOLGE_RUN_CAMPAIGNS", raising=False)
    assert cell.offered() == f"{FIRST} {SECOND}"
    # The second campaign of the queue finishes, the first fails: the queue stands at the first.
    (tmp_path / "data" / "runs" / f"fail_{FIRST}").write_text("x", encoding="utf-8")
    ran = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND)
    assert cell.offered() == f"{FIRST} 983", ran.stdout + ran.stderr
    (tmp_path / "data" / "runs" / f"fail_{FIRST}").unlink()
    _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, "983", "984")
    assert cell.offered() == ""
    monkeypatch.setenv("GOLGE_RUN_CAMPAIGNS", "4 5")
    assert cell.offered() == "4 5"


def test_the_queue_of_the_configuration_is_offered_in_batches() -> None:
    with (REPO / "configs" / "exploratory.toml").open("rb") as handle:
        queue = tomllib.load(handle)["queue"]
    assert queue["batch"] == 5
    assert queue["series"] == sorted(queue["series"])


SECOND_LOOK = """
import os, pathlib, sys
name = sys.argv[1]
out = pathlib.Path(os.environ["GOLGE_DATA_DIR"]) / "previews" / f"{name}@{os.environ['GOLGE_PREVIEW_TAG']}" / "second_look"
out.mkdir(parents=True)
(out / "second_look.json").write_text("{}")
print(f"{name}: second look written to {out}: synthetic")
"""


@needs_bash
def test_the_second_look_follows_each_campaign_and_its_failure_stops_nothing(
    tmp_path: Path,
) -> None:
    scripts = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    # No second-look script in this code: it fails, the series goes on and ends well.
    first = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND)
    assert first.returncode == 0, first.stdout + first.stderr
    log = _lines(runs / "p3_campaign_series.log")
    assert (
        sum("second look NOT WRITTEN" in line and "the series goes on" in line for line in log) == 2
    )
    assert "2 finished now, 0 finished earlier, 0 not finished" in log[-1]
    # With the script, a later run writes what is missing, once.
    (scripts / "p3_second_look.py").write_text(SECOND_LOOK, encoding="utf-8", newline="\n")
    venv = Path(sys.prefix).as_posix()
    again = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, GOLGE_VENV=venv)
    assert again.returncode == 0, again.stdout + again.stderr
    for number in (FIRST, SECOND):
        written = tmp_path / "data" / "previews" / f"campaign-{number}@0000" / "second_look"
        assert (written / "second_look.json").is_file()
        assert f"campaign-{number}: second look written" in again.stdout
    third = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, GOLGE_VENV=venv)
    assert "second look" not in third.stdout


EB_CANDIDATES = """
import os, pathlib, sys
name = sys.argv[1]
out = pathlib.Path(os.environ["GOLGE_DATA_DIR"]) / "previews" / f"{name}@{os.environ['GOLGE_PREVIEW_TAG']}" / "eb_candidates"
out.mkdir(parents=True)
(out / "eb_candidates.json").write_text("{}")
print(f"{name}: eclipsing-binary candidates written to {out}: synthetic")
"""


@needs_bash
def test_the_eb_candidates_follow_the_second_look_and_their_failure_stops_nothing(
    tmp_path: Path,
) -> None:
    scripts = _code(tmp_path)
    runs = tmp_path / "data" / "runs"
    venv = Path(sys.prefix).as_posix()
    (scripts / "p3_second_look.py").write_text(SECOND_LOOK, encoding="utf-8", newline="\n")
    # No candidates script in this code: it fails after each second look, the series ends well.
    first = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, GOLGE_VENV=venv)
    assert first.returncode == 0, first.stdout + first.stderr
    log = _lines(runs / "p3_campaign_series.log")
    failed = [i for i, line in enumerate(log) if "eclipsing-binary candidates NOT WRITTEN" in line]
    looks = [i for i, line in enumerate(log) if "second look written" in line]
    assert len(failed) == 2
    assert all(look < fail for look, fail in zip(looks, failed, strict=True))
    assert "2 finished now, 0 finished earlier, 0 not finished" in log[-1]
    (scripts / "p3_eb_candidates.py").write_text(EB_CANDIDATES, encoding="utf-8", newline="\n")
    again = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, GOLGE_VENV=venv)
    assert again.returncode == 0, again.stdout + again.stderr
    for number in (FIRST, SECOND):
        written = tmp_path / "data" / "previews" / f"campaign-{number}@0000" / "eb_candidates"
        assert (written / "eb_candidates.json").is_file()
        assert f"campaign-{number}: eclipsing-binary candidates written" in again.stdout
    third = _run(tmp_path, scripts / "p3_campaign_series.sh", FIRST, SECOND, GOLGE_VENV=venv)
    assert "eclipsing-binary candidates" not in third.stdout
