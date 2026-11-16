"""The MAST limit shared across processes (operator, 2026-11-16); lock directories made up here."""

import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from golge.mast_limit import SLOTS_LOG, mast_slot

HOLD = """
import sys, time
from pathlib import Path
from golge.mast_limit import mast_slot
with mast_slot(Path(sys.argv[1]), slots=int(sys.argv[2])):
    time.sleep(float(sys.argv[3]))
"""


def _max_concurrent(log: Path) -> tuple[int, int]:
    """Return the largest number of slots held at once and the number of acquisitions."""
    held = peak = acquired = 0
    for line in log.read_text(encoding="utf-8").splitlines():
        event = line.split()[1]
        held += 1 if event == "acquire" else -1
        acquired += event == "acquire"
        peak = max(peak, held)
    return peak, acquired


def test_processes_never_hold_more_than_the_slots(tmp_path: Path) -> None:
    procs = [
        subprocess.Popen([sys.executable, "-c", HOLD, str(tmp_path), "2", "0.6"])  # noqa: S603
        for _ in range(5)
    ]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    peak, acquired = _max_concurrent(tmp_path / "runs" / SLOTS_LOG)
    assert acquired == 5
    assert peak <= 2


def test_threads_of_one_process_share_the_same_limit(tmp_path: Path) -> None:
    def hold(_: int) -> None:
        with mast_slot(tmp_path, slots=3):
            time.sleep(0.2)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(hold, range(8)))
    peak, acquired = _max_concurrent(tmp_path / "runs" / SLOTS_LOG)
    assert acquired == 8
    assert peak <= 3
    # No audit line is lost to concurrent appends (one release per acquire).
    lines = (tmp_path / "runs" / SLOTS_LOG).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 16


def test_a_slot_of_a_killed_process_is_free_again(tmp_path: Path) -> None:
    holder = subprocess.Popen([sys.executable, "-c", HOLD, str(tmp_path), "1", "60"])  # noqa: S603
    log = tmp_path / "runs" / SLOTS_LOG
    deadline = time.monotonic() + 60
    while not (log.is_file() and "acquire" in log.read_text(encoding="utf-8")):
        assert time.monotonic() < deadline
        time.sleep(0.1)
    holder.kill()
    holder.wait(timeout=30)
    started = time.monotonic()
    with mast_slot(tmp_path, slots=1) as slot:
        assert slot == 0
    assert time.monotonic() - started < 10
