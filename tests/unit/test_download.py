"""AWS-first light-curve downloads and header CCD lookups, on synthetic files built here."""

import hashlib
import io
import json
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from astropy.io import fits

from golge import net
from golge.cotrend import sample
from golge.cotrend.stage2 import find_stars
from golge.data import cache
from golge.net import EndpointError

URI = "mast:HLSP/qlp/s0061/0000/0000/0068/4096/hlsp_qlp_tess_ffi_s0061-0000000000684096_tess_v01_llc.fits"
NAME = URI.rsplit("/", 1)[-1]


def _synthetic_fits() -> bytes:
    # A whole FITS file: the cache refuses a .fits body shorter than its headers declare.
    hdu = fits.PrimaryHDU(data=np.zeros(4, dtype=np.int16))
    hdu.header["COMMENT"] = "synthetic test file"
    buffer = io.BytesIO()
    hdu.writeto(buffer)
    return buffer.getvalue()


BODY = _synthetic_fits()


def _listing(key: str, etag: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Contents><Key>{key}</Key><ETag>&quot;{etag}&quot;</ETag></Contents>"
        "</ListBucketResult>"
    ).encode()


class FakeNet:
    """Records the URLs asked for and answers like the bucket and MAST."""

    def __init__(self, listing: bytes, aws_body: bytes = BODY) -> None:
        self.listing, self.aws_body, self.urls = listing, aws_body, []

    def __call__(self, url: str, *, params: Mapping[str, str] | None = None, **_: object) -> bytes:
        self.urls.append(url)
        if params and params.get("list-type") == "2":
            return self.listing
        if "stpubdata" in url:
            return self.aws_body
        return BODY


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cache.time, "sleep", lambda _s: None)
    return tmp_path


def _sidecar(product: str) -> dict[str, str]:
    path = cache.cache_path(product, NAME)
    return json.loads(path.with_name(path.name + ".provenance.json").read_text(encoding="utf-8"))


def test_aws_copy_is_taken_from_the_listing_and_checked(
    data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = f"mast/hlsp/qlp/s0061/0000/0000/0068/4096/{NAME}"
    net = FakeNet(_listing(key, hashlib.md5(BODY, usedforsecurity=False).hexdigest()))
    monkeypatch.setattr(cache, "get", net)
    found = cache.fetch_mast_file("qlp", URI, NAME)
    assert found.path.read_bytes() == BODY
    assert found.source_url == f"https://stpubdata.s3.amazonaws.com/{key}"
    assert _sidecar("qlp")["mirror_of"].endswith(f"?uri={URI}")
    assert not any("mast.stsci.edu" in u for u in net.urls)
    assert str(data) in str(found.path)


@pytest.mark.parametrize(
    ("listing", "aws_body"),
    [
        (_listing("mast/hlsp/qlp/s0061/other.fits", "x"), BODY),  # key not listed
        (_listing(f"mast/hlsp/qlp/s0061/0000/0000/0068/4096/{NAME}", "0" * 32), b"corrupt"),
    ],
)
def test_missing_or_corrupt_aws_copy_falls_back_to_mast(
    data: Path, monkeypatch: pytest.MonkeyPatch, listing: bytes, aws_body: bytes
) -> None:
    net = FakeNet(listing, aws_body)
    monkeypatch.setattr(cache, "get", net)
    found = cache.fetch_mast_file("qlp", URI, NAME)
    assert found.path.read_bytes() == BODY
    assert "mast.stsci.edu" in found.source_url
    assert "mirror_of" not in _sidecar("qlp")
    assert not found.path.with_name(NAME + ".partial").exists()
    assert str(data) in str(found.path)


def test_listing_errors_fall_back_to_mast(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(url: str, **_: object) -> bytes:
        if "stpubdata" in url:
            raise EndpointError(url, 503, "unavailable")
        return BODY

    monkeypatch.setattr(cache, "get", failing)
    assert "mast.stsci.edu" in cache.fetch_mast_file("qlp", URI, NAME).source_url
    assert str(data)


def test_non_hlsp_uris_never_ask_the_bucket() -> None:
    assert cache.aws_object("mast:TESS/product/tess-s0001-1-1_lc.fits", "x.fits") is None


def _fits(path: Path, tic: int, sector: int, camera: int, ccd: int) -> str:
    header = fits.Header()
    header.update({"TICID": tic, "SECTOR": sector, "CAMERA": camera, "CCD": ccd})
    header["COMMENT"] = "synthetic test file"
    fits.PrimaryHDU(header=header).writeto(path)
    return str(path)


def _candidates() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": np.arange(40),
            "ra_deg": 0.0,
            "dec_deg": 0.0,
            "sector": 58,
            "obsid": [f"o{i}" for i in range(40)],
        }
    )


def test_header_lookup_matches_the_tesscut_lookup_in_find_stars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ccd_of(tic: int) -> int:
        return tic % 2 + 3

    files = {f"o{t}": _fits(tmp_path / f"f{t}.fits", t, 58, 2, ccd_of(t)) for t in range(40)}
    fetched: list[str] = []

    def fake_fetch(obsids: list[str], *_: object) -> dict[str, str]:
        fetched.extend(obsids)
        return {o: files[o] for o in obsids}

    monkeypatch.setattr(sample, "_fetch_obsids", fake_fetch)

    def tesscut(batch: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(
            {"tic_id": batch["tic_id"], "sector": 58, "camera": 2, "ccd": batch["tic_id"] % 2 + 3}
        )

    table = tmp_path / "lookup.parquet"

    def header(batch: pd.DataFrame) -> pd.DataFrame:
        return sample.header_ccds(batch, table, 0.0, 4)

    targets = {(58, 2, 3): 8, (58, 2, 4): 5}
    expected = find_stars(_candidates(), targets, tesscut, 1.5, 7)
    got = find_stars(_candidates(), targets, header, 1.5, 7)
    pd.testing.assert_frame_equal(got, expected)
    # Resumes from the table: a second run fetches nothing new.
    before = len(fetched)
    again = find_stars(_candidates(), targets, header, 1.5, 7)
    pd.testing.assert_frame_equal(again, expected)
    assert len(fetched) == before


def test_header_lookup_refuses_a_file_of_another_star(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrong = _fits(tmp_path / "w.fits", 999, 58, 2, 3)
    monkeypatch.setattr(sample, "_fetch_obsids", lambda obsids, *_: dict.fromkeys(obsids, wrong))
    with pytest.raises(ValueError, match="header TIC 999"):
        sample.header_ccds(_candidates().head(1), tmp_path / "t.parquet", 0.0)


def test_observations_without_a_file_get_no_ccd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sample, "_fetch_obsids", lambda *_: {})
    placed = sample.header_ccds(_candidates().head(3), tmp_path / "t.parquet", 0.0)
    assert (placed["ccd"] == -1).all()


@pytest.mark.network
def test_one_real_qlp_file_is_identical_on_aws_and_mast() -> None:
    from golge.endpoints import endpoint  # noqa: PLC0415
    from golge.net import get  # noqa: PLC0415

    found = cache.aws_object(URI, NAME)
    assert found is not None
    aws = get(found[0], timeout_s=60.0)
    mast = get(endpoint("mast", "download"), params={"uri": URI}, timeout_s=60.0)
    assert hashlib.sha256(aws).digest() == hashlib.sha256(mast).digest()


def test_mast_queries_are_retried_after_a_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []
    monkeypatch.setattr(net.time, "sleep", pauses.append)
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            msg = "https://mast"
            raise EndpointError(msg, 502, "Bad Gateway")
        return "rows"

    assert sample._with_retries(flaky) == "rows"  # noqa: SLF001
    assert calls["n"] == 3
    assert pauses == [30.0, 60.0]


def test_mast_query_client_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(net.time, "sleep", lambda _s: pytest.fail("no retry expected"))

    def missing() -> str:
        msg = "https://mast"
        raise EndpointError(msg, 404, "Not Found")

    with pytest.raises(EndpointError):
        sample._with_retries(missing)  # noqa: SLF001
