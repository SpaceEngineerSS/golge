"""The fetch of gate fold 2 on another machine: saving, resuming and bringing back.

Synthetic stars and files; no network.
"""

import importlib.util
import json
import sys
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from golge.campaign import fetch, jobs
from golge.data import mast
from golge.data.cache import cache_path
from golge.data.readers import FileProvenance
from golge.data.tglc_bulk import ScriptHit
from golge.data.tglc_lists import stored_urls

SCRIPT = Path(__file__).parents[2] / "scripts" / "p4_fold2_colab_fetch.py"
STARS = [101, 102, 103]
SECTORS = [14, 15]
URL = "https://example.org/tglc/s{sector:04d}/gaiaid-{gaia}-s{sector:04d}-cam1-ccd1_llc.fits"


@pytest.fixture
def colab(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("colab_fetch_under_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path / "scratch"))
    yield module
    module.disarm()


def _tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    selection = pd.DataFrame(
        {
            "tic_id": STARS,
            "gaia_dr3_id": pd.array([11, 12, 13], dtype="Int64"),
            "observed_sectors": [SECTORS] * 3,
            "observed_ccds": [[[s, 1, 1] for s in SECTORS]] * 3,
            "products": [json.dumps({"QLP": [14], "TESS-SPOC": [], "TGLC": []})] * 3,
        }
    )
    rows = [
        {"tic_id": t, "sector": s, "listed": not (t == 102 and s == 14)}
        for s in SECTORS
        for t in STARS
    ]
    return selection, pd.DataFrame(rows)


@pytest.fixture
def folder(colab: ModuleType, tmp_path: Path) -> Path:
    selection, lists = _tables()
    root = tmp_path / "golge-fold2"
    colab.write_mode(root / "test", selection, lists, STARS)
    names = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    manifest = {
        "written_utc": "2026-12-27T00:00:00+00:00",
        "sha256": {n: colab.sha256((root / n).read_bytes()) for n in names},
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


class Server:
    """Stands in for the script lookup and for the download of a star."""

    def __init__(self, colab: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        self.checks: list[str] = []
        self.lookups: list[tuple[int, int]] = []
        self.stars: list[int] = []
        self.stop_at_lookup: int | None = None
        self.stop_at_star: int | None = None
        self.colab = colab
        monkeypatch.setattr(jobs, "content_length", lambda _url, _timeout: 1000)
        monkeypatch.setattr(
            jobs, "check_script_order", lambda url, _size, _read: self.checks.append(url)
        )
        monkeypatch.setattr(jobs, "find_url", self.find)
        # fetch_star itself runs; its MAST queries, downloads and tables are synthetic.
        monkeypatch.setattr(mast, "product_observations", self.observations)
        monkeypatch.setattr(
            mast,
            "light_curve_products",
            lambda found: [
                {"productFilename": f"hlsp_{p}_{t}.fits", "dataURI": "uri"}
                for t in found
                for p in ("tess-spoc", "qlp")
            ],
        )
        monkeypatch.setattr(fetch, "fetch_mast_file", self.mast_file)
        monkeypatch.setattr(
            fetch, "fetch_url", lambda p, url: self.mast_file(p, "", url.rsplit("/", 1)[-1])
        )
        monkeypatch.setattr(fetch, "write_tables", self.write)
        monkeypatch.setattr(
            colab, "load_config", lambda _n: {"campaign": {"mast_min_interval_s": 0}}
        )

    def find(
        self, placement: tuple[int, int, int], gaia: int, *, size: int, read: Callable[..., bytes]
    ) -> ScriptHit | None:
        del size, read
        if self.stop_at_lookup == len(self.lookups):
            raise self.colab.StopRun
        self.lookups.append((placement[0], gaia))
        if gaia == 13 and placement[0] == 15:
            return None  # listed, but without a line in the script
        url = URL.format(sector=placement[0], gaia=gaia)
        return ScriptHit(url, "script", 0, datetime(2026, 12, 27, tzinfo=UTC))

    def observations(self, tic: int) -> list[int]:
        if self.stop_at_star == len(self.stars):
            raise self.colab.StopRun
        self.stars.append(tic)
        return [tic]

    def mast_file(self, product: str, _uri: str, name: str) -> FileProvenance:
        path = cache_path(product, name)
        body = f"{product} {name}".encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        side = {
            "source_url": f"https://example.org/{name}",
            "sha256": self.colab.sha256(body),
            "retrieved_utc": "2026-12-27T00:00:00+00:00",
            "size_bytes": len(body),
        }
        path.with_name(f"{name}.provenance.json").write_text(json.dumps(side))
        when = datetime(2026, 12, 27, tzinfo=UTC)
        return FileProvenance(path, side["source_url"], side["sha256"], when)

    @staticmethod
    def write(
        tic: int, downloaded: list[tuple[str, FileProvenance]], out_dir: Path
    ) -> tuple[pa.Table, pa.Table, list[str]]:
        """Write tables that hold the files' names in the order given."""
        table = pa.table({"file_name": [c.path.name for _, c in downloaded]})
        out_dir.mkdir(parents=True, exist_ok=True)
        for kind in ("points", "segments"):
            pq.write_table(table, out_dir / f"tic{tic}_{kind}.parquet")
        return table, table, []


@pytest.fixture
def server(colab: ModuleType, monkeypatch: pytest.MonkeyPatch) -> Server:
    return Server(colab, monkeypatch)


def _run(colab: ModuleType, folder: Path, hours: float = 1.0) -> int:
    return int(colab.run(folder, "test", time.time() + hours * 3600, 60.0, 60.0))


def _unbroken() -> str:
    """Return the lookup file that ``golge gate-fetch`` would have written."""
    selection, lists = _tables()
    extra = jobs.tglc_bulk_urls(selection, lists)
    return json.dumps({"stars": sorted(STARS), "urls": {str(t): v for t, v in extra.items()}})


def test_run_gives_the_file_of_one_unbroken_lookup(
    colab: ModuleType, folder: Path, server: Server
) -> None:
    assert _run(colab, folder) == 0
    out = folder / "out-test"
    text = (out / colab.URLS).read_text(encoding="utf-8")
    assert len(server.checks) == 2, "each script's order is checked once"
    assert text == _unbroken()
    assert stored_urls(json.loads(text), set(STARS)) is not None
    assert server.stars == STARS


def test_the_watches_are_taken_off(colab: ModuleType, folder: Path, server: Server) -> None:
    before = [mast.product_observations, fetch.write_tables, vars(jobs)["content_length"]]
    assert _run(colab, folder) == 0
    assert [mast.product_observations, fetch.write_tables, vars(jobs)["content_length"]] == before
    assert server.stars == STARS


def test_stop_in_a_sector_and_in_a_star_then_resume(
    colab: ModuleType, folder: Path, server: Server
) -> None:
    server.stop_at_lookup = 3
    assert _run(colab, folder) == colab.EXIT_TIME_LIMIT
    assert len(colab.saved_pairs(folder / "out-test" / "lookup")) == 3
    server.stop_at_lookup, server.stop_at_star = None, 1
    assert _run(colab, folder) == colab.EXIT_TIME_LIMIT
    assert len(server.lookups) == 5, "no lookup is made twice"
    server.stop_at_star = None
    assert _run(colab, folder) == 0
    assert server.stars == STARS, "no star is fetched twice"
    assert (folder / "out-test" / colab.URLS).read_text(encoding="utf-8") == _unbroken()


def test_files_cut_short_are_done_again(colab: ModuleType, folder: Path, server: Server) -> None:
    assert _run(colab, folder) == 0
    out = folder / "out-test"
    whole = {p: p.read_bytes() for p in (out / "stars").glob("*.zip")}
    part = next((out / "lookup").glob("part-*.json"))
    part.write_bytes(part.read_bytes()[:-40])
    star = out / "stars" / "tic102.zip"
    star.write_bytes(whole[star][:-30])
    (out / colab.URLS).unlink()
    server.lookups.clear()
    server.stars.clear()
    assert _run(colab, folder) == 0
    assert len(server.lookups) == 5
    assert server.stars == [102]
    assert (out / colab.URLS).read_text(encoding="utf-8") == _unbroken()


def test_time_limit_is_kept_between_two_lookups(
    colab: ModuleType, folder: Path, server: Server
) -> None:
    assert _run(colab, folder, hours=-1.0) == colab.EXIT_TIME_LIMIT
    assert server.lookups == []


@pytest.mark.skipif(sys.platform == "win32", reason="no alarm signal on Windows")
def test_time_limit_ends_a_wait(colab: ModuleType) -> None:
    started = time.monotonic()
    colab.arm(time.time() + 1.0)
    with pytest.raises(colab.StopRun):
        time.sleep(30)
    assert time.monotonic() - started < 10


def test_lookups_are_saved_while_the_server_keeps_the_run_waiting(
    colab: ModuleType, folder: Path, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    find, lookup_dir = server.find, folder / "out-test" / "lookup"

    def slow(placement: tuple[int, int, int], gaia: int, **kwargs: object) -> ScriptHit | None:
        if len(server.lookups) == 2:
            limit = time.monotonic() + 20
            while not (saved := len(colab.saved_pairs(lookup_dir))) and time.monotonic() < limit:
                time.sleep(0.05)
            seen.append(saved)
        return find(placement, gaia, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(jobs, "find_url", slow)
    assert colab.run(folder, "test", time.time() + 3600, 0.1, 60.0) == 0
    assert seen == [2]


def test_run_stops_when_saving_keeps_failing(
    colab: ModuleType, folder: Path, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_path: Path, _body: bytes) -> None:
        raise OSError(28, "No space left on device")

    find, main = server.find, threading.main_thread()
    assert threading.current_thread() is main

    def slow(placement: tuple[int, int, int], gaia: int, **kwargs: object) -> ScriptHit | None:
        time.sleep(0.2)
        return find(placement, gaia, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(jobs, "find_url", slow)
    monkeypatch.setattr(colab, "write_bytes", full)
    with pytest.raises((OSError, RuntimeError)):
        colab.run(folder, "test", time.time() + 3600, 0.02, 60.0)
    assert server.stars == []


def test_changed_script_stops_the_run(
    colab: ModuleType, folder: Path, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.stop_at_lookup = 1
    assert _run(colab, folder) == colab.EXIT_TIME_LIMIT
    server.stop_at_lookup = None
    monkeypatch.setattr(jobs, "content_length", lambda _url, _timeout: 1001)
    with pytest.raises(RuntimeError, match="changed size"):
        _run(colab, folder)


def test_fold2_is_refused_before_the_test_has_passed(colab: ModuleType, folder: Path) -> None:
    assert colab.run(folder, "fold2", time.time() + 3600, 60.0, 60.0) == 2


def test_changed_input_is_refused(colab: ModuleType, folder: Path) -> None:
    (folder / "test" / colab.TODO).write_text('{"stars": []}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="upload it again"):
        _run(colab, folder)


def test_scratch_refuses_a_folder_with_other_data(colab: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "campaigns").mkdir()
    with pytest.raises(RuntimeError, match="not this script's"):
        colab.scratch_cache()


def test_bring_back_installs_whole_files_only(
    colab: ModuleType, folder: Path, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del server
    assert _run(colab, folder) == 0
    home = tmp_path / "home"
    monkeypatch.setenv("GOLGE_DATA_DIR", str(home))
    star = folder / "out-test" / "stars" / "tic101.zip"
    whole = star.read_bytes()
    # A changed byte in a stored file, with a directory that still looks right.
    with zipfile.ZipFile(star) as archive:
        members = {n: archive.read(n) for n in archive.namelist()}
    with zipfile.ZipFile(star, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, b"X" + body[1:] if name == "qlp/hlsp_qlp_101.fits" else body)
    assert colab.bring_back(folder, "test", install=True) == 1
    assert not (home / "cache").exists()

    star.write_bytes(whole)
    assert colab.bring_back(folder, "test", install=True) == 0
    cached = home / "cache" / "mast" / "qlp" / "hlsp_qlp_101.fits"
    assert cached.read_bytes() == b"QLP hlsp_qlp_101.fits"
    assert cached.with_name("hlsp_qlp_101.fits.provenance.json").is_file()
    urls = home / "campaigns" / "gate" / colab.URLS
    assert urls.read_text(encoding="utf-8") == _unbroken()
    gate = home / "campaigns" / "gate"
    table = pq.read_table(gate / "lightcurves" / "tic101_segments.parquet")
    names = table["file_name"].to_pylist()
    assert names[:2] == ["hlsp_tess-spoc_101.fits", "hlsp_qlp_101.fits"], "the download's order"
    assert len(names) == 4
    assert colab.bring_back(folder, "test", install=True) == 0, "a second run changes nothing"
    assert len(pd.read_parquet(gate / "fetch_log.parquet")) == 3

    cached.write_bytes(b"another")
    with pytest.raises(RuntimeError, match="other content"):
        colab.bring_back(folder, "test", install=True)


def test_bring_back_keeps_an_earlier_lookup_without_a_copy(
    colab: ModuleType, folder: Path, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del server
    assert _run(colab, folder) == 0
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path / "home"))
    gate = tmp_path / "home" / "campaigns" / "gate"
    gate.mkdir(parents=True)
    (gate / colab.URLS).write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no kept copy"):
        colab.bring_back(folder, "test", install=True)
    assert (gate / colab.URLS).read_text(encoding="utf-8") == "{}"
