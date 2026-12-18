"""Short light-curve files are found, downloaded again within a bound, or their star recorded."""

import io
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from golge import cli
from golge.campaign import fetch
from golge.data import cache, tglc_lists
from golge.data.fits_size import TruncatedFitsError, check_fits_bytes, declared_bytes
from golge.data.readers import FileProvenance
from golge.net import Backoff, EndpointError

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
QLP_NAME = "hlsp_qlp_tess_ffi_s0013-0000000261136679_tess_v01_llc.fits"
QLP_TIC = 261136679
URL = f"https://archive.example.invalid/download?uri=mast:HLSP/qlp/s0013/{QLP_NAME}"
SHORT_BYTES = 80_000  # inside the table's data, as campaign 15's file (213,440 of 221,760)


def _whole() -> bytes:
    return (FIXTURES / QLP_NAME).read_bytes()


def _short() -> bytes:
    return _whole()[:SHORT_BYTES]


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.fits")))
def test_a_whole_file_declares_no_more_bytes_than_it_has(name: str) -> None:
    body = (FIXTURES / name).read_bytes()
    assert declared_bytes(io.BytesIO(body), len(body)) <= len(body)
    check_fits_bytes(body, name)


@pytest.mark.parametrize("cut", [SHORT_BYTES, 2880 + 1000, 100])
def test_a_file_cut_in_its_data_or_its_header_is_short(cut: int) -> None:
    with pytest.raises(TruncatedFitsError, match=f"{cut} bytes"):
        check_fits_bytes(_whole()[:cut], QLP_NAME)


def test_a_body_that_is_not_fits_is_refused() -> None:
    with pytest.raises(TruncatedFitsError, match="not a FITS file"):
        check_fits_bytes(b"<html>Service Unavailable</html>" + b" " * 3000, QLP_NAME)


class _Server:
    """Stands in for ``golge.net.get``: serves the given bodies in turn, the last one after."""

    def __init__(self, *bodies: bytes) -> None:
        self.bodies = list(bodies)
        self.calls = 0

    def __call__(self, _url: str, **_: Any) -> bytes:  # noqa: ANN401
        self.calls += 1
        return self.bodies[min(self.calls, len(self.bodies)) - 1]


@pytest.fixture
def mast_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private cache; files come from the script URL (no AWS copy, no pacing, no pauses)."""
    monkeypatch.setattr(cache, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(cache, "aws_object", lambda *_: None)
    monkeypatch.setattr(cache, "_paced_mast", lambda download: download())
    monkeypatch.setattr(cache.time, "sleep", lambda _: None)
    return tmp_path


def _cache_short_file(data: Path) -> Path:
    """Put a short file in the cache with the sidecar written at its download, as on TIKE."""
    path = data / "cache" / "mast" / "qlp" / QLP_NAME
    path.parent.mkdir(parents=True)
    path.write_bytes(_short())
    record = {
        "source_url": URL,
        "sha256": "0" * 64,
        "retrieved_utc": "2026-12-18T04:50:00+00:00",
        "size_bytes": SHORT_BYTES,
    }
    path.with_name(path.name + ".provenance.json").write_text(json.dumps(record))
    return path


def test_a_short_cached_file_is_removed_logged_and_downloaded_again(
    mast_only: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = _cache_short_file(mast_only)
    server = _Server(_whole())
    monkeypatch.setattr(cache, "get", server)
    with caplog.at_level(logging.WARNING):
        got = cache.fetch_script_file("QLP", URL)
    assert server.calls == 1
    assert got.path == path
    assert path.read_bytes() == _whole()
    sidecar = json.loads(path.with_name(path.name + ".provenance.json").read_text())
    assert sidecar["size_bytes"] == len(_whole())
    assert f"Removing cached {path}" in caplog.text
    assert f"{SHORT_BYTES} bytes, its headers declare" in caplog.text


@pytest.mark.usefixtures("mast_only")
def test_a_short_download_is_retried_then_cached_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _Server(_short(), _whole())
    monkeypatch.setattr(cache, "get", server)
    got = cache.fetch_script_file("QLP", URL)
    assert server.calls == 2
    assert got.path.read_bytes() == _whole()


def test_a_file_that_stays_short_is_never_cached_and_the_downloads_are_bounded(
    mast_only: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _Server(_short())
    monkeypatch.setattr(cache, "get", server)
    with pytest.raises(TruncatedFitsError):
        cache.fetch_script_file("QLP", URL)
    attempts = int(cache.load_config("runtime")["download"]["whole_file_attempts"])
    assert server.calls == attempts
    assert not (mast_only / "cache" / "mast" / "qlp" / QLP_NAME).exists()


def test_a_file_the_reader_cannot_read_is_downloaded_again_and_read(tmp_path: Path) -> None:
    short = tmp_path / "cache" / QLP_NAME
    short.parent.mkdir()
    short.write_bytes(_short())
    provenance = FileProvenance(short, URL, "0" * 64, pd.Timestamp("2026-12-18").to_pydatetime())
    refetched: list[Path] = []

    def refetch(_product: str, cached: FileProvenance) -> FileProvenance:
        assert not cached.path.exists()  # removed before the new download
        refetched.append(cached.path)
        shutil.copy(FIXTURES / QLP_NAME, cached.path)
        return cached

    segments, _, failures = fetch.write_tables(
        QLP_TIC, [("QLP", provenance)], tmp_path / "lc", refetch
    )
    assert refetched == [short]
    assert failures == []
    assert segments.num_rows == 1


def test_the_reader_error_of_a_short_file_is_a_failure_not_a_crash(tmp_path: Path) -> None:
    short = tmp_path / QLP_NAME
    short.write_bytes(_short())
    provenance = FileProvenance(short, URL, "0" * 64, pd.Timestamp("2026-12-18").to_pydatetime())
    segments, _, failures = fetch.write_tables(QLP_TIC, [("QLP", provenance)], tmp_path / "lc")
    assert segments.num_rows == 0
    assert len(failures) == 1
    assert failures[0].startswith(QLP_NAME)


def test_a_star_whose_file_stays_short_is_unreadable_and_the_others_go_on(
    mast_only: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "hlsp_qlp_tess_ffi_s0013-0000000000000042_tess_v01_llc.fits"
    other_url = URL.replace(QLP_NAME, other)
    bodies = {URL: _short(), other_url: _whole()}
    monkeypatch.setattr(cache, "get", lambda url, **_: bodies[url])
    results = fetch.fetch_indexed(
        {QLP_TIC: [("QLP", URL)], 42: [("QLP", other_url)]},
        mast_only / "lc",
        {},
        connections=2,
    )
    by_tic = {r.tic_id: r for r in results}
    bad, good = by_tic[QLP_TIC], by_tic[42]
    assert bad.failures == bad.unreadable
    assert len(bad.unreadable) == 1
    assert bad.unreadable[0].startswith(f"{QLP_NAME}: TruncatedFitsError")
    assert good.failures == ()
    assert good.segments == 1
    assert (mast_only / "lc" / "tic42_segments.parquet").is_file()


def test_a_download_that_fails_on_the_network_is_not_unreadable(
    mast_only: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(url: str, **_: Any) -> bytes:  # noqa: ANN401
        raise EndpointError(url, 503, "Service Unavailable")

    monkeypatch.setattr(cache, "get", down)
    (result,) = fetch.fetch_indexed({QLP_TIC: [("QLP", URL)]}, mast_only / "lc", {}, 1)
    assert len(result.failures) == 1
    assert result.unreadable == ()


def test_stars_recorded_as_failed_are_not_selected(tmp_path: Path) -> None:
    pd.DataFrame({"tic_id": [1, 2, 3], "selected": [True, True, False]}).to_parquet(
        tmp_path / "selection.parquet"
    )
    assert list(cli._selected(tmp_path)["tic_id"]) == [1, 2]  # noqa: SLF001
    pd.DataFrame({"tic_id": [2], "files": ["x.fits: TruncatedFitsError: short"]}).to_parquet(
        tmp_path / cli.FETCH_FAILED
    )
    assert list(cli._selected(tmp_path)["tic_id"]) == [1]  # noqa: SLF001


class _Head:
    def __init__(self, *outcomes: int | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, url: str, **_: Any) -> requests.Response:  # noqa: ANN401
        outcome = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        response = requests.Response()
        response.status_code = outcome
        response.url = url
        if outcome == 200:
            response.headers["Content-Length"] = "348000000"
        return response


SCRIPT = "https://archive.example.invalid/hlsps/qlp/download_scripts/s0085_llc-fits.sh"
NO_PAUSE = Backoff(budget_s=60.0, first_pause_s=0.0, max_pause_s=0.0)


def test_the_script_size_is_asked_again_after_a_503_and_a_dropped_connection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    head = _Head(503, requests.ConnectionError("reset"), 200)
    monkeypatch.setattr(tglc_lists.requests, "head", head)
    with caplog.at_level(logging.WARNING):
        assert tglc_lists.content_length(SCRIPT, 5.0, NO_PAUSE) == 348_000_000
    assert head.calls == 3
    assert f"HEAD {SCRIPT} failed (HTTP 503" in caplog.text


def test_a_client_error_on_the_script_size_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    head = _Head(404, 200)
    monkeypatch.setattr(tglc_lists.requests, "head", head)
    with pytest.raises(EndpointError, match="HTTP 404"):
        tglc_lists.content_length(SCRIPT, 5.0, NO_PAUSE)
    assert head.calls == 1


def test_script_byte_ranges_are_read_again_after_a_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def fake_get(url: str, **_: Any) -> requests.Response:  # noqa: ANN401
        calls.append(1)
        response = requests.Response()
        response.url = url
        response.status_code = 502 if len(calls) == 1 else 206
        response._content = b"curl" if response.status_code == 206 else b""  # noqa: SLF001
        return response

    monkeypatch.setattr("golge.net.requests.get", fake_get)
    read = tglc_lists.http_range_reader(5.0, NO_PAUSE)
    assert read(SCRIPT, 0, 4) == b"curl"
    assert len(calls) == 2
