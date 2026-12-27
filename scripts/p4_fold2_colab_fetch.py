"""Run the fetch of gate fold 2 on another machine (Google Colab) and bring its files back.

Only the fetch moves (docs/reports/p4-gate-v2-proposal.md, amendment of
2026-12-27): the TGLC script lookup and the download of the light curves. The
lookup is ``golge.campaign.jobs.tglc_bulk_urls`` and the download
``golge.campaign.fetch.fetch_star``, both called unchanged, one request at a
time, with the retry waits of ``configs/runtime.toml``. This script changes
only what is saved and when. It lives outside ``src`` and ``configs``, so the
state hash of the gate stays as committed.

Usage: python scripts/p4_fold2_colab_fetch.py COMMAND ...

``inputs DIR``
    On the development machine: write the input folder (``test/``, ``fold2/``
    and ``manifest.json`` with every file's sha256).
``run DIR MODE``
    On Colab: look up and download for MODE ``test`` or ``fold2``. It resumes
    from what is saved in ``DIR/out-MODE``. ``fold2`` is refused until the
    fold 1 test has passed.
``selftest DIR``
    On Colab: the fold 1 test. It runs MODE ``test``, kills it in the middle of
    a sector and again in the middle of a star, resumes it, compares the
    result with the development machine's files by sha256, and estimates the
    time of all of fold 2.
``bring-back DIR MODE [--install]``
    On the development machine: check every saved file and, with
    ``--install``, put the raw files into the download cache and the lookup
    into the gate directory, and write the light-curve tables from them with
    ``golge.campaign.fetch.write_tables``, the function ``fetch_star`` itself
    ends with. No network. The unchanged step ``fetch`` of
    ``scripts/p4_gate_v2_fold2.py`` then finds nothing left to fetch.

What is saved, under ``DIR/out-MODE``. Every file is written under a partial
name and renamed, never changed afterwards, and checked when it is read, so
a file cut short by a lost session is ignored and its work done again:

- ``lookup/part-*.json``: the lookups finished since the part before, with
  the log lines, at most ``SAVE_S`` seconds apart, also inside a sector;
- ``stars/tic*.zip``: one star's raw files, their provenance sidecars and a
  record with each file's sha256, written as soon as the star is fetched;
- ``tglc_bulk_urls.json``: the whole lookup, as ``golge gate-fetch`` writes it.
"""

import argparse
import contextlib
import functools
import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from golge.campaign import fetch, jobs
from golge.config import load_config
from golge.data import mast
from golge.data.atomic import replacing, write_text
from golge.data.readers import FileProvenance
from golge.data.tglc_bulk import script_url
from golge.data.tglc_lists import stored_urls
from golge.paths import data_dir

_LOG = logging.getLogger("golge.colab_fetch")

MODES = ("test", "fold2")
SELECTION = "selection.parquet"
LISTS = "tglc_target_lists.parquet"
TODO = "todo.json"
REFERENCE = "reference.json"
URLS = "tglc_bulk_urls.json"
REPORT = "report.json"
# Only these columns of the selection are read by the two functions.
COLUMNS = ["tic_id", "gaia_dr3_id", "observed_sectors", "observed_ccds"]

SESSION_H = 11.0  # the author's limit; Colab ends a session at about 12 h
SAVE_S = 120.0  # the author asked for at most 5 minutes
PROGRESS_S = 60.0
SAVE_TRIES = 3  # failed saves in a row before the run stops
KILL_AFTER_STAR_START_S = 3.0
EXIT_TIME_LIMIT = 3
EXIT_INTERRUPTED = 130
SCRATCH_MARK = "colab-fetch-scratch.txt"

# The fold 1 test set (development data). None of these stars is in fold 2.
# Raw files are fetched for TEST_STARS; the lookup also covers every fold 1
# star with a known address in TEST_SECTORS. 26 holds 13 stars, so the forced
# stop falls inside a sector; 20 and 21 have two of the smallest scripts.
TEST_STARS = (270788519, 159179987, 173103335)
TEST_SECTORS = (20, 21, 26)
KILL_IN_SECTOR = 26

Url = tuple[str, str]


class StopRun(BaseException):
    """The time limit was reached. Not an Exception, so that no retry catches it."""


def now() -> str:
    """Return the UTC time to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256(body: bytes) -> str:
    """Return the sha256 hex digest of bytes."""
    return hashlib.sha256(body).hexdigest()


def write_bytes(path: Path, body: bytes) -> None:
    """Write bytes to ``path`` whole or not at all, flushed before the rename."""
    with replacing(path) as partial, partial.open("wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())


def read_json(path: Path) -> Any:  # noqa: ANN401 - parsed JSON
    """Read a JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- saved state


def part_text(payload: Mapping[str, object]) -> str:
    """Return a lookup part: the payload and its own sha256."""
    body = json.dumps(payload, sort_keys=True)
    return json.dumps({"sha256": sha256(body.encode()), "payload": body})


def read_part(path: Path) -> dict[str, Any] | None:
    """Return a part's payload, or None when the file is not whole."""
    try:
        outer = read_json(path)
        body = str(outer["payload"])
        if sha256(body.encode()) != outer["sha256"]:
            return None
        payload: dict[str, Any] = json.loads(body)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return payload


def saved_pairs(lookup_dir: Path) -> dict[int, dict[str, Any]]:
    """Return every saved lookup by its row in the target-list table.

    Raises
    ------
    RuntimeError
        If two parts hold different answers for one row.
    """
    found: dict[int, dict[str, Any]] = {}
    for path in sorted(lookup_dir.glob("part-*.json")):
        payload = read_part(path)
        if payload is None:
            print(f"not whole, ignored (its lookups run again): {path.name}", flush=True)
            continue
        for pair in payload["pairs"]:
            earlier = found.setdefault(int(pair["row"]), pair)
            if earlier["urls"] != pair["urls"]:
                msg = f"two saved answers differ for row {pair['row']} ({path.name})"
                raise RuntimeError(msg)
    return found


def assemble(pairs: Mapping[int, Mapping[str, Any]], tics: set[int]) -> str:
    """Return the text of ``tglc_bulk_urls.json`` as ``golge gate-fetch`` writes it.

    The rows are taken in the table's order, the order in which one unbroken
    lookup would have met them, so the text does not depend on the stops.
    """
    urls: dict[str, list[list[str]]] = {}
    for row in sorted(pairs):
        for product, url in pairs[row]["urls"]:
            urls.setdefault(str(pairs[row]["tic"]), []).append([product, url])
    return json.dumps({"stars": sorted(tics), "urls": urls})


def star_record(path: Path) -> dict[str, Any] | None:
    """Return a star archive's record, or None when the archive is missing or not whole.

    Reads the archive's directory, which is at the end of the file, and the
    record; ``bring-back`` reads and checks every byte.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            record: dict[str, Any] = json.loads(archive.read("record.json"))
            sizes = {i.filename: i.file_size for i in archive.infolist()}
        whole = all(
            sizes.get(f["path"]) == f["size_bytes"] and f["path"] + ".provenance.json" in sizes
            for f in record["files"]
        ) and {n for _, n in record["order"]} == {
            f["path"].rsplit("/", 1)[-1] for f in record["files"]
        }
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        return None
    return record if whole else None


def pack_star(target: Path, cache: Path, record: Mapping[str, Any]) -> dict[str, Any]:
    """Write one star's raw files, sidecars and record to an archive; return the record."""
    files = []
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / target.name
        with zipfile.ZipFile(local, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(p for p in cache.rglob("*") if p.is_file()):
                name = path.relative_to(cache).as_posix()
                body = path.read_bytes()
                archive.writestr(name, body)
                if not name.endswith(".provenance.json"):
                    files.append({"path": name, "sha256": sha256(body), "size_bytes": len(body)})
            full = {**record, "files": files}
            archive.writestr("record.json", json.dumps(full, indent=1))
        write_bytes(target, local.read_bytes())
    return full


# ------------------------------------------------------------------- the work


@dataclass
class Plan:
    """The input of one mode."""

    selection: pd.DataFrame
    pairs: pd.DataFrame
    todo: list[tuple[int, int]]
    """(TIC, expected number of files) of the stars to download."""

    @classmethod
    def read(cls, folder: Path) -> "Plan":
        """Read a mode's input files."""
        lists = pd.read_parquet(folder / LISTS)
        todo = [(int(t), int(n)) for t, n in read_json(folder / TODO)["stars"]]
        return cls(
            pd.read_parquet(folder / SELECTION),
            lists[lists["listed"]].reset_index(drop=True),
            todo,
        )

    @property
    def tics(self) -> set[int]:
        """Return every selected star."""
        return {int(t) for t in self.selection["tic_id"]}


@dataclass
class Rates:
    """Seconds per unit of work, measured on earlier work."""

    lookup_s: float = 5.0
    sector_s: float = 5.0
    query_s: float = 25.0
    """Two MAST queries per star, before its first file."""
    file_s: float = 1.0

    @classmethod
    def measure(
        cls, pairs: Sequence[Mapping[str, Any]], stars: Sequence[Mapping[str, Any]], start: "Rates"
    ) -> "Rates":
        """Return the mean rates of saved work; ``start`` where there is none yet."""
        checks = [float(p["check_s"]) for p in pairs if float(p["check_s"]) > 0]
        files = sum(len(s["files"]) for s in stars)
        return cls(
            sum(float(p["lookup_s"]) for p in pairs) / len(pairs) if pairs else start.lookup_s,
            sum(checks) / len(checks) if checks else start.sector_s,
            sum(float(s["query_s"]) for s in stars) / len(stars) if stars else start.query_s,
            sum(float(s["seconds"]) - float(s["query_s"]) for s in stars) / files
            if files
            else start.file_s,
        )

    def hours(self, lookups: int, sectors: int, stars: int, files: int) -> tuple[float, float]:
        """Return the hours of the lookup and of the download."""
        return (
            (lookups * self.lookup_s + sectors * self.sector_s) / 3600.0,
            (stars * self.query_s + files * self.file_s) / 3600.0,
        )


class LogLines(logging.Handler):
    """Collect log lines for the next saved part and count the retries."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.retries = 0

    def emit(self, record: logging.LogRecord) -> None:
        """Keep one line."""
        line = self.format(record)
        self.retries += "retrying in" in line
        self.lines.append(line)


@dataclass
class Session:
    """Saves finished lookups and prints progress from a thread of its own.

    The thread keeps the saves on time while the main thread waits for the
    server, which can take 20 minutes at a time.
    """

    out: Path
    plan: Plan
    start_rates: Rates
    save_s: float
    progress_s: float
    deadline: float
    log: LogLines
    pairs: dict[int, dict[str, Any]] = field(default_factory=dict)
    stars: dict[int, dict[str, Any]] = field(default_factory=dict)
    pending: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.RLock = field(default_factory=threading.RLock)
    failures: int = 0
    doing: str = "starting"

    def __post_init__(self) -> None:
        """Set up the thread; ``started`` starts it."""
        self._end = threading.Event()
        self._name = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{os.getpid()}"
        self._count = 0
        self._logged = 0

    def add(self, pair: dict[str, Any]) -> None:
        """Take one finished lookup."""
        with self.lock:
            self.pairs[int(pair["row"])] = pair
            self.pending.append(pair)

    def save(self) -> None:
        """Write the finished lookups and new log lines as one part."""
        with self.lock:
            lines = self.log.lines[self._logged :]
            if not self.pending and not lines:
                return
            pairs = list(self.pending)
            name = f"part-{self._name}-{self._count:05d}.json"
            text = part_text({"saved_utc": now(), "pairs": pairs, "log": lines})
            write_bytes(self.out / "lookup" / name, text.encode())
            self._count += 1
            self._logged += len(lines)
            del self.pending[: len(pairs)]
            if pairs:
                print(f"saved {len(pairs)} lookups ({len(self.pairs)} in all)", flush=True)

    def check(self) -> None:
        """Stop the run at the time limit, or when saving keeps failing."""
        if time.time() >= self.deadline:
            raise StopRun
        if self.failures >= SAVE_TRIES:
            msg = f"{self.failures} saves in a row failed; the folder is full or not connected"
            raise RuntimeError(msg)

    def progress(self) -> str:
        """Return one line: what is done, what is left, and how long it should take."""
        with self.lock:
            pairs, stars = list(self.pairs.values()), list(self.stars.values())
        rates = Rates.measure(pairs, stars, self.start_rates)
        rows = self.plan.pairs
        left = rows[~rows.index.isin([int(p["row"]) for p in pairs])]
        begun = {int(p["sector"]) for p in pairs}
        sectors = len({int(s) for s in left["sector"]} - begun)
        done = {int(s["tic_id"]) for s in stars}
        files = [n for t, n in self.plan.todo if t not in done]
        lookup_h, files_h = rates.hours(len(left), sectors, len(files), sum(files))
        stop_h = (self.deadline - time.time()) / 3600.0
        return (
            f"{datetime.now(UTC):%H:%M:%SZ} lookups {len(pairs)}/{len(rows)}, "
            f"stars {len(stars)}/{len(self.plan.todo)}; now {self.doing}; "
            f"left about {lookup_h:.1f} h + {files_h:.1f} h, this session stops in {stop_h:.1f} h; "
            f"server retries {self.log.retries}"
        )

    def _loop(self) -> None:
        saved = shown = time.monotonic()
        while not self._end.wait(min(1.0, self.save_s)):
            clock = time.monotonic()
            if clock - saved >= self.save_s:
                saved = clock
                try:
                    self.save()
                    self.failures = 0
                except OSError as error:
                    self.failures += 1
                    print(f"save failed ({error}); trying again", flush=True)
            if clock - shown >= self.progress_s:
                shown = clock
                print(self.progress(), flush=True)

    @contextlib.contextmanager
    def started(self) -> Iterator[None]:
        """Run the thread; save what is left at the end, whatever ended the run."""
        thread = threading.Thread(target=self._loop, daemon=True)
        thread.start()
        try:
            yield
        finally:
            disarm()
            self._end.set()
            thread.join()
            self.save()


def _stop(_signal: int, _frame: object) -> None:
    raise StopRun


def arm(deadline: float) -> None:
    """Raise ``StopRun`` in the main thread at the deadline, also inside a wait.

    Where the platform has no alarm signal (Windows), ``Session.check`` stops
    the run between two pieces of work instead.
    """
    if sys.platform != "win32":
        signal.signal(signal.SIGALRM, _stop)
        # Repeated each minute in case a library swallows the first one.
        signal.setitimer(signal.ITIMER_REAL, max(1.0, deadline - time.time()), 60.0)


def disarm() -> None:
    """Cancel the alarm of ``arm``."""
    if sys.platform != "win32":
        signal.setitimer(signal.ITIMER_REAL, 0)


class SectorChecks:
    """Answer a sector script's size and order check once per run, timing them.

    ``tglc_bulk_urls`` makes both once per sector and call. It is called here
    for one star-sector at a time, so that every lookup can be saved; without
    this it would repeat them (17 requests) before each lookup.
    """

    def __init__(self) -> None:
        self.seconds = 0.0
        self._length = vars(jobs)["content_length"]
        self._order = vars(jobs)["check_script_order"]
        self._sizes: dict[str, int] = {}
        self._ordered: set[tuple[str, int]] = set()

    def _timed(self, call: Callable[[], Any]) -> Any:  # noqa: ANN401 - passes the value through
        started = time.monotonic()
        try:
            return call()
        finally:
            self.seconds += time.monotonic() - started

    def size(self, url: str, timeout_s: float) -> int:
        """Return ``content_length(url, timeout_s)``."""
        if url not in self._sizes:
            self._sizes[url] = int(self._timed(lambda: self._length(url, timeout_s)))
        return self._sizes[url]

    def order(self, url: str, size: int, read: Callable[[str, int, int], bytes]) -> None:
        """Run ``check_script_order`` unless this script has passed it."""
        if (url, size) not in self._ordered:
            self._timed(lambda: self._order(url, size, read))
            self._ordered.add((url, size))

    @contextlib.contextmanager
    def in_place(self) -> Iterator["SectorChecks"]:
        """Put the two answers in front of ``tglc_bulk_urls``."""
        vars(jobs)["content_length"] = self.size
        vars(jobs)["check_script_order"] = self.order
        try:
            yield self
        finally:
            vars(jobs)["content_length"] = self._length
            vars(jobs)["check_script_order"] = self._order

    def script_bytes(self) -> int:
        """Return the size of the script asked for last."""
        return next(reversed(self._sizes.values()))


class StarWatch:
    """Time a star's MAST queries and note its files in the order they are read.

    Three functions that ``fetch_star`` calls are passed through as they are.
    The order is that of the rows of the light-curve tables, so the tables
    written on the development machine are those ``fetch_star`` writes.
    """

    def __init__(self) -> None:
        self.query_s = 0.0
        self.order: list[list[str]] = []
        self._queries = {n: vars(mast)[n] for n in ("product_observations", "light_curve_products")}
        self._write = vars(fetch)["write_tables"]

    def _query(self, name: str, *args: object) -> Any:  # noqa: ANN401 - passes the value through
        started = time.monotonic()
        try:
            return self._queries[name](*args)
        finally:
            self.query_s += time.monotonic() - started

    def _tables(
        self, tic: int, downloaded: Sequence[tuple[str, FileProvenance]], out_dir: Path
    ) -> Any:  # noqa: ANN401 - passes the value through
        self.order = [[product, cached.path.name] for product, cached in downloaded]
        return self._write(tic, downloaded, out_dir)

    @contextlib.contextmanager
    def in_place(self) -> Iterator["StarWatch"]:
        """Put the watch in front of the three functions."""
        for name in self._queries:
            vars(mast)[name] = functools.partial(self._query, name)
        vars(fetch)["write_tables"] = self._tables
        try:
            yield self
        finally:
            vars(mast).update(self._queries)
            vars(fetch)["write_tables"] = self._write


def look_up(session: Session) -> None:
    """Look up every star-sector that is not saved yet."""
    plan = session.plan
    sizes = {int(p["sector"]): int(p["script_bytes"]) for p in session.pairs.values()}
    with SectorChecks().in_place() as checks:
        for row in range(len(plan.pairs)):
            if row in session.pairs:
                continue
            session.check()
            pair = plan.pairs.iloc[[row]]
            tic, sector = int(pair["tic_id"].iloc[0]), int(pair["sector"].iloc[0])
            session.doing = f"sector {sector}"
            star = plan.selection[plan.selection["tic_id"] == tic]
            checks.seconds, started = 0.0, time.monotonic()
            found = jobs.tglc_bulk_urls(star, pair)
            seconds = time.monotonic() - started
            script_bytes = checks.size(script_url(sector), 0.0)
            if sizes.setdefault(sector, script_bytes) != script_bytes:
                msg = f"the sector {sector} script changed size since the saved lookups"
                raise RuntimeError(msg)
            session.add(
                {
                    "row": row,
                    "tic": tic,
                    "sector": sector,
                    "urls": [[product, url] for product, url in found.get(tic, [])],
                    "script_bytes": script_bytes,
                    "lookup_s": round(seconds - checks.seconds, 3),
                    "check_s": round(checks.seconds, 3),
                }
            )


def scratch_cache() -> Path:
    """Return this run's empty download cache; refuse a directory this script did not make."""
    root = data_dir()
    mark = root / SCRATCH_MARK
    if not mark.is_file():
        if root.exists() and any(root.iterdir()):
            msg = f"{root} holds data that is not this script's; set GOLGE_DATA_DIR to a new folder"
            raise RuntimeError(msg)
        root.mkdir(parents=True, exist_ok=True)
        mark.write_text("scratch of scripts/p4_fold2_colab_fetch.py\n", encoding="utf-8")
    cache = root / "cache" / "mast"
    if cache.exists():
        shutil.rmtree(cache)
    cache.mkdir(parents=True)
    return cache


def download(session: Session, urls: Mapping[int, Sequence[Url]]) -> None:
    """Fetch every star that is not saved yet and save its raw files."""
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    total = len(session.plan.todo)
    for count, (tic, _) in enumerate(session.plan.todo, start=1):
        if tic in session.stars:
            continue
        session.check()
        session.doing = f"star {count} of {total}"
        print(f"star {count} of {total}: started", flush=True)
        # Emptied first, so the cache holds this star's files and nothing else.
        cache = scratch_cache()
        started = time.monotonic()
        with StarWatch().in_place() as watch:
            result = fetch.fetch_star(tic, data_dir() / "tables", urls.get(tic, []))
        time.sleep(max(0.0, pause - (time.monotonic() - started)))
        record = pack_star(
            session.out / "stars" / f"tic{tic}.zip",
            cache,
            {
                "tic_id": tic,
                "seconds": round(time.monotonic() - started, 3),
                "query_s": round(watch.query_s, 3),
                "fetch_s": result.fetch_s,
                "normalise_s": result.normalise_s,
                "order": watch.order,
                "segments": result.segments,
                "points": result.points,
                "failures": list(result.failures),
                "saved_utc": now(),
            },
        )
        with session.lock:
            session.stars[tic] = record
        print(f"star {count} of {total}: saved, {len(record['files'])} files", flush=True)


def check_inputs(folder: Path) -> dict[str, Any]:
    """Return the manifest after checking every input file against it."""
    manifest: dict[str, Any] = read_json(folder / "manifest.json")
    for name, digest in manifest["sha256"].items():
        if sha256((folder / name).read_bytes()) != digest:
            msg = f"input file {name} is not the one that was written; upload it again"
            raise RuntimeError(msg)
    return manifest


def passed_rates(folder: Path, manifest: Mapping[str, Any]) -> Rates | None:
    """Return the test's rates when the fold 1 test passed with these inputs."""
    path = folder / "out-test" / REPORT
    if not path.is_file():
        return None
    report = read_json(path)
    if not report["passed"] or report["inputs_utc"] != manifest["written_utc"]:
        return None
    return Rates(**report["rates"])


def run(folder: Path, mode: str, deadline: float, save_s: float, progress_s: float) -> int:
    """Do or resume the work of one mode; return the exit code."""
    manifest = check_inputs(folder)
    rates = passed_rates(folder, manifest)
    if mode == "fold2" and rates is None:
        print("refused: the fold 1 test has not passed with these input files")
        return 2
    scratch_cache()
    out = folder / f"out-{mode}"
    for name in ("lookup", "stars"):
        (out / name).mkdir(parents=True, exist_ok=True)
    log = LogLines()
    log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(log)
    plan = Plan.read(folder / mode)
    session = Session(out, plan, rates or Rates(), save_s, progress_s, deadline, log)
    session.pairs = saved_pairs(out / "lookup")
    for tic, _ in plan.todo:
        record = star_record(out / "stars" / f"tic{tic}.zip")
        if record is not None:
            session.stars[tic] = record
    print(
        f"{mode}: {len(session.pairs)} of {len(plan.pairs)} lookups and "
        f"{len(session.stars)} of {len(plan.todo)} stars are saved",
        flush=True,
    )
    arm(deadline)
    try:
        with session.started():
            look_up(session)
            text = assemble(session.pairs, plan.tics)
            if not (out / URLS).is_file():
                write_text(out / URLS, text)
            urls = stored_urls(json.loads(text), plan.tics)
            if urls is None:
                msg = "the lookup does not cover the selected stars"
                raise RuntimeError(msg)
            download(session, urls)
    except StopRun:
        print(f"time limit reached; everything finished is saved. {session.progress()}")
        print("NOT FINISHED: run all cells again in a new session to go on.")
        return EXIT_TIME_LIMIT
    except KeyboardInterrupt:
        print("interrupted; everything finished is saved. Run all cells again to go on.")
        return EXIT_INTERRUPTED
    failed = sum(bool(s["failures"]) for s in session.stars.values())
    print(session.progress())
    print(
        f"FINISHED: {len(session.pairs)} lookups, {len(session.stars)} stars, "
        f"{sum(len(s['files']) for s in session.stars.values())} files; "
        f"{failed} stars with a file that could not be read"
    )
    return 0


# ------------------------------------------------------------- the fold 1 test


def _child(folder: Path, deadline: float, kill_when: str | None) -> tuple[int, list[str]]:
    """Run MODE ``test`` as a process of its own; kill it at the wanted moment.

    ``kill_when``: ``"sector"`` (some but not all lookups of
    ``KILL_IN_SECTOR`` are saved) or ``"star"`` (the second star has begun).
    The scratch directory is new each time: only the saved files survive, as
    after a lost session.
    """
    rows = Plan.read(folder / "test").pairs
    first = int(rows.index[rows["sector"] == KILL_IN_SECTOR][0])
    lines: list[str] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        command = [sys.executable, "-u", __file__, "run", str(folder), "test"]
        command += ["--deadline", str(deadline), "--save-s", "4", "--progress-s", "20"]
        env = {**os.environ, "GOLGE_DATA_DIR": str(Path(tmp) / "data")}
        child = subprocess.Popen(  # noqa: S603 - this script
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        assert child.stdout is not None  # noqa: S101 - set by PIPE
        for raw in child.stdout:
            line = raw.rstrip()
            lines.append(line)
            print("  " + line, flush=True)
            if kill_when == "sector" and line.startswith("saved "):
                done = int(line.split("(")[1].split()[0])
                if done > first + 1:
                    child.kill()
                    break
            if kill_when == "star" and line.startswith("star 2 of"):
                time.sleep(KILL_AFTER_STAR_START_S)
                child.kill()
                break
        child.stdout.close()
        return child.wait(), lines


def compare(folder: Path) -> dict[str, Any]:
    """Compare the test's output with the development machine's files."""
    out = folder / "out-test"
    reference = read_json(folder / "test" / REFERENCE)
    pairs = saved_pairs(out / "lookup")
    wrong = [r for r, p in pairs.items() if p["urls"] != reference["lookups"][r]]
    got: dict[str, str] = {}
    for tic, _ in Plan.read(folder / "test").todo:
        with zipfile.ZipFile(out / "stars" / f"tic{tic}.zip") as archive:
            for entry in star_record(out / "stars" / f"tic{tic}.zip")["files"]:  # type: ignore[index]
                got[entry["path"].rsplit("/", 1)[-1]] = sha256(archive.read(entry["path"]))
    wanted: dict[str, str] = reference["files"]
    return {
        "lookups": len(pairs),
        "lookups_expected": len(reference["lookups"]),
        "lookups_different": wrong,
        "lookup_file_sha256_equal": sha256((out / URLS).read_bytes()) == reference["urls_sha256"],
        "files": len(got),
        "files_expected": len(wanted),
        "files_equal": sum(got.get(n) == d for n, d in wanted.items()),
        "files_missing": sorted(set(wanted) - set(got)),
        "files_different": sorted(n for n, d in wanted.items() if n in got and got[n] != d),
        # Files that MAST has added since the reference was made: reported, not a fault.
        "files_new_at_mast": sorted(set(got) - set(wanted)),
    }


def verdict(result: Mapping[str, Any], stops: Mapping[str, Any]) -> bool:
    """Return whether every lookup and file is equal and both stops were resumed from."""
    return bool(
        result["lookups"] == result["lookups_expected"]
        and not result["lookups_different"]
        and result["lookup_file_sha256_equal"]
        and result["files_equal"] == result["files_expected"]
        and stops["sector"]["resumed_in_sector"]
        and stops["star"]["resumed_with_a_star"]
    )


def selftest(folder: Path, deadline: float) -> int:
    """Run the fold 1 test with its two forced stops; write and print the report."""
    manifest = check_inputs(folder)
    out = folder / "out-test"
    if passed_rates(folder, manifest) is not None:
        print(f"the fold 1 test has already passed: {out / REPORT}")
        print((out / REPORT).read_text(encoding="utf-8"))
        return 0
    if (out / REPORT).is_file():
        # A failed test, or one of other inputs, is kept beside the new one.
        out.rename(folder / f"out-test-before-{datetime.now(UTC):%Y%m%dT%H%M%S}")
    out.mkdir(parents=True, exist_ok=True)
    stops_path = out / "stops.json"
    stops: dict[str, Any] = read_json(stops_path) if stops_path.is_file() else {}
    plan = Plan.read(folder / "test")
    in_sector = set(plan.pairs.index[plan.pairs["sector"] == KILL_IN_SECTOR])
    for when in ("sector", "star"):
        if when in stops:
            continue
        print(f"--- run to be killed in the middle of a {when}")
        code, _ = _child(folder, deadline, when)
        if code == EXIT_TIME_LIMIT:
            return code
        saved = set(saved_pairs(out / "lookup"))
        stars = sum(star_record(p) is not None for p in (out / "stars").glob("tic*.zip"))
        stops[when] = {
            "exit": code,
            "lookups_saved": len(saved),
            "stars_saved": stars,
            "resumed_in_sector": bool(saved & in_sector) and not in_sector <= saved,
            "resumed_with_a_star": 0 < stars < len(plan.todo),
        }
        print(f"--- stopped: {stops[when]}")
        if not stops[when]["resumed_in_sector" if when == "sector" else "resumed_with_a_star"]:
            aside = folder / f"out-test-before-{datetime.now(UTC):%Y%m%dT%H%M%S}"
            out.rename(aside)
            print(f"the stop missed its moment; kept as {aside.name}. Run all cells again.")
            return 1
        write_text(stops_path, json.dumps(stops, indent=1))
    print("--- run to the end")
    code, lines = _child(folder, deadline, None)
    resumed = next((x for x in lines if x.startswith("test: ")), "")
    print(f"--- the last run began with: {resumed}")
    if code != 0:
        print(f"the test run ended with exit code {code}; run all cells again")
        return code
    result = compare(folder)
    pairs = list(saved_pairs(out / "lookup").values())
    stars_done = [star_record(p) for p in sorted((out / "stars").glob("tic*.zip"))]
    rates = Rates.measure(pairs, [s for s in stars_done if s is not None], Rates())
    counts = manifest["fold2"]
    lookup_h, files_h = rates.hours(
        counts["lookups"], counts["sectors"], counts["stars"], counts["files"]
    )
    passed = verdict(result, stops)
    report = {
        "passed": passed,
        "written_utc": now(),
        "inputs_utc": manifest["written_utc"],
        "comparison": result,
        "forced_stops": stops,
        "last_run_began_with": resumed,
        "rates": vars(rates),
        "fold2_counts": counts,
        "fold2_estimate_h": {"lookup": round(lookup_h, 2), "light_curves": round(files_h, 2)},
        "fits_one_session": lookup_h + files_h < SESSION_H,
    }
    write_text(out / REPORT, json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))
    print(f"FOLD 1 TEST {'PASSED' if passed else 'FAILED'}")
    print(
        f"per lookup {rates.lookup_s:.1f} s; per star {rates.query_s:.1f} s of MAST queries, "
        f"then {rates.file_s:.1f} s per light curve"
    )
    print(
        f"all of fold 2: about {lookup_h:.1f} h of lookups + {files_h:.1f} h of light curves "
        f"= {lookup_h + files_h:.1f} h; one {SESSION_H:.0f} h session is "
        f"{'enough' if report['fits_one_session'] else 'NOT enough'}"
    )
    return 0 if passed else 1


# ---------------------------------------------------- on the development machine


def write_mode(folder: Path, chosen: pd.DataFrame, lists: pd.DataFrame, todo: Sequence[int]) -> int:
    """Write one mode's inputs; return the number of files expected for its stars."""
    folder.mkdir(parents=True)
    chosen[COLUMNS].to_parquet(folder / SELECTION, index=False)
    lists[["tic_id", "sector", "listed"]].to_parquet(folder / LISTS, index=False)
    script = lists[lists["listed"]].groupby("tic_id").size()
    indexed = {
        int(t): sum(len(v) for v in json.loads(p).values())
        for t, p in zip(chosen["tic_id"], chosen["products"], strict=True)
    }
    stars = [(t, indexed[t] + int(script.get(t, 0))) for t in todo]
    write_text(folder / TODO, json.dumps({"stars": stars}))
    return sum(n for _, n in stars)


def _test_lists(kept: Path, chosen: pd.DataFrame, fold2: set[int]) -> pd.DataFrame:
    """Return the fold 1 rows of the test, in the order of the kept target-list check."""
    lists = pd.read_parquet(kept / LISTS)
    ours = lists["tic_id"].isin(chosen["tic_id"]) & ~lists["tic_id"].isin(fold2) & lists["listed"]
    wanted = lists["tic_id"].isin(TEST_STARS) | lists["sector"].isin(TEST_SECTORS)
    return lists[ours & wanted].reset_index(drop=True)


def _reference(kept: Path, lists: pd.DataFrame, tics: set[int], gate: Path) -> dict[str, Any]:
    """Return the development machine's own answers for the fold 1 test.

    The addresses are those of the lookup of 2026-11-21, the files' sha256
    those recorded in the light-curve tables when they were downloaded.
    """
    urls: dict[str, list[list[str]]] = read_json(kept / URLS)
    lookups = []
    for tic, sector in zip(lists["tic_id"], lists["sector"], strict=True):
        tag = f"-s{int(sector):04d}-"
        lookups.append([u for u in urls[str(int(tic))] if tag in u[1].rsplit("/", 1)[-1]])
    pairs = {
        row: {"tic": int(tic), "urls": lookups[row]} for row, tic in enumerate(lists["tic_id"])
    }
    files: dict[str, str] = {}
    for tic in TEST_STARS:
        table = pd.read_parquet(gate / "lightcurves" / f"tic{tic}_segments.parquet")
        files.update(zip(table["file_name"], table["sha256"], strict=True))
    return {
        "lookups": lookups,
        "urls_sha256": sha256(assemble(pairs, tics).encode()),
        "files": files,
    }


def write_inputs(folder: Path) -> None:
    """Write the input folder from the gate directory, which is only read."""
    gate = data_dir() / "campaigns" / "gate"
    selection = pd.read_parquet(gate / SELECTION)
    if set(selection["fold"]) != {2}:
        msg = "the gate selection is not fold 2's"
        raise RuntimeError(msg)
    chosen = selection[selection["selected"]]
    lists = pd.read_parquet(gate / LISTS)
    tables = gate / "lightcurves"
    todo = [
        int(t) for t in chosen["tic_id"] if not (tables / f"tic{int(t)}_segments.parquet").is_file()
    ]
    files = write_mode(folder / "fold2", chosen, lists, todo)
    listed = lists[lists["listed"]]
    counts = {
        "stars": len(todo),
        "files": files,
        "lookups": len(listed),
        "sectors": int(listed["sector"].nunique()),
    }

    kept = gate / "stages" / "fold1_kept"
    fold2 = {int(t) for t in chosen["tic_id"]}
    earlier = pd.read_parquet(kept / SELECTION)
    earlier = earlier[earlier["selected"]]
    test_lists = _test_lists(kept, earlier, fold2)
    test = earlier[earlier["tic_id"].isin(test_lists["tic_id"])]
    write_mode(folder / "test", test, test_lists, TEST_STARS)
    reference = _reference(kept, test_lists, {int(t) for t in test["tic_id"]}, gate)
    write_text(folder / "test" / REFERENCE, json.dumps(reference))

    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    manifest = {
        "label": "exploratory, validation incomplete",
        "written_utc": now(),
        "fold2": counts,
        "test": {"lookups": len(test_lists), "files": len(reference["files"])},
        "sha256": {n: sha256((folder / n).read_bytes()) for n in names},
    }
    write_text(folder / "manifest.json", json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))


def _install_file(target: Path, body: bytes, sidecar: bytes) -> bool:
    """Put one raw file and its sidecar into the cache; refuse to replace a different file."""
    beside = target.with_name(target.name + ".provenance.json")
    if target.is_file():
        if target.read_bytes() != body:
            msg = f"{target} exists with other content; nothing is replaced"
            raise RuntimeError(msg)
        if beside.is_file():
            return False
    target.parent.mkdir(parents=True, exist_ok=True)
    write_bytes(beside, sidecar)
    write_bytes(target, body)
    return True


def _check_star(path: Path, tic: int) -> dict[str, tuple[bytes, bytes]] | None:
    """Return a star archive's (file, sidecar) pairs after checking every byte, or None."""
    record = star_record(path)
    if record is None or int(record["tic_id"]) != tic:
        return None
    out: dict[str, tuple[bytes, bytes]] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for entry in record["files"]:
                name = str(entry["path"])
                sidecar = archive.read(name + ".provenance.json")
                body = archive.read(name)
                if not sha256(body) == entry["sha256"] == json.loads(sidecar)["sha256"]:
                    return None
                product, file_name = name.split("/")
                if product not in {"qlp", "tess-spoc", "tglc"} or "\\" in file_name:
                    return None
                out[name] = (body, sidecar)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return None
    return out


def _write_star(archive: Path, cache: Path, tables: Path) -> dict[str, Any] | None:
    """Write one star's tables from its installed raw files; return its fetch-log row.

    None when the star has its tables already. The result must agree with
    what ``fetch_star`` reported when it fetched the star.
    """
    record = star_record(archive)
    if record is None:
        msg = f"{archive.name} is not whole"
        raise RuntimeError(msg)
    tic = int(record["tic_id"])
    if (tables / f"tic{tic}_segments.parquet").is_file():
        return None
    downloaded = []
    for product, name in record["order"]:
        path = cache / str(product).lower() / str(name)
        side = read_json(path.with_name(path.name + ".provenance.json"))
        retrieved = datetime.fromisoformat(side["retrieved_utc"])
        downloaded.append(
            (str(product), FileProvenance(path, side["source_url"], side["sha256"], retrieved))
        )
    with tempfile.TemporaryDirectory(dir=tables.parent) as tmp:
        segments, points, failures = fetch.write_tables(tic, downloaded, Path(tmp))
        got = [segments.num_rows, points.num_rows, len(failures)]
        if got != [record["segments"], record["points"], len(record["failures"])]:
            msg = f"star {tic}: the tables differ from those written at the download: {got}"
            raise RuntimeError(msg)
        tables.mkdir(exist_ok=True)
        # The segments table marks the star as fetched, so it goes last.
        for kind in ("points", "segments"):
            name = f"tic{tic}_{kind}.parquet"
            (Path(tmp) / name).replace(tables / name)
    return {
        "tic_id": tic,
        "segments": segments.num_rows,
        "points": points.num_rows,
        "products": ",".join(sorted({p for p, _ in downloaded})),
        "failures": "; ".join(failures),
        "fetch_s": record["fetch_s"],
        "normalise_s": record["normalise_s"],
    }


def bring_back(folder: Path, mode: str, *, install: bool) -> int:
    """Check everything a mode saved; with ``install``, put it into the data directory."""
    check_inputs(folder)
    plan, out = Plan.read(folder / mode), folder / f"out-{mode}"
    pairs = saved_pairs(out / "lookup")
    text = assemble(pairs, plan.tics)
    complete = set(pairs) == set(range(len(plan.pairs)))
    same = (out / URLS).is_file() and (out / URLS).read_text(encoding="utf-8") == text
    bad = [t for t, _ in plan.todo if _check_star(out / "stars" / f"tic{t}.zip", t) is None]
    print(f"lookups {len(pairs)} of {len(plan.pairs)}; lookup file agrees with them: {same}")
    print(f"stars whole {len(plan.todo) - len(bad)} of {len(plan.todo)}")
    if not (complete and same) or bad:
        print("NOT COMPLETE: nothing installed; run the notebook again for the rest")
        return 1
    if not install:
        print("complete and whole; nothing installed (--install not given)")
        return 0
    cache, gate = data_dir() / "cache" / "mast", data_dir() / "campaigns" / "gate"
    if (gate / URLS).is_file():
        # The earlier fold's lookup is replaced only when its copy was kept.
        held = (gate / URLS).read_bytes()
        kept = gate / "stages" / "fold1_kept" / URLS
        if held != text.encode() and not (kept.is_file() and kept.read_bytes() == held):
            msg = f"{gate / URLS} has no kept copy; nothing installed"
            raise RuntimeError(msg)
    new = 0
    for tic, _ in plan.todo:
        found = _check_star(out / "stars" / f"tic{tic}.zip", tic) or {}
        new += sum(_install_file(cache / n, body, side) for n, (body, side) in found.items())
    gate.mkdir(parents=True, exist_ok=True)
    write_text(gate / URLS, text)
    print(f"installed {new} new files in {cache} and {gate / URLS}", flush=True)
    rows = [
        row
        for tic, _ in plan.todo
        if (row := _write_star(out / "stars" / f"tic{tic}.zip", cache, gate / "lightcurves"))
    ]
    if rows:
        log = gate / "fetch_log.parquet"
        done = [pd.read_parquet(log)] if log.is_file() else []
        with replacing(log) as partial:
            pd.concat([*done, pd.DataFrame(rows)], ignore_index=True).to_parquet(
                partial, index=False
            )
    print(f"wrote the light-curve tables of {len(rows)} stars in {gate / 'lightcurves'}")
    return 0


def main() -> int:
    """Run one command."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inputs", "run", "selftest", "bring-back"):
        command = commands.add_parser(name)
        command.add_argument("folder", type=Path)
        if name in {"run", "bring-back"}:
            command.add_argument("mode", choices=MODES)
        if name in {"run", "selftest"}:
            command.add_argument(
                "--deadline", type=float, default=0.0, help="Unix time at which to stop"
            )
        if name == "run":
            command.add_argument("--save-s", type=float, default=SAVE_S)
            command.add_argument("--progress-s", type=float, default=PROGRESS_S)
        if name == "bring-back":
            command.add_argument("--install", action="store_true")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.command == "inputs":
        write_inputs(folder)
        return 0
    if args.command == "bring-back":
        return bring_back(folder, args.mode, install=args.install)
    deadline = args.deadline or time.time() + SESSION_H * 3600.0
    if args.command == "selftest":
        return selftest(folder, deadline)
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    return run(folder, args.mode, deadline, args.save_s, args.progress_s)


if __name__ == "__main__":
    raise SystemExit(main())
