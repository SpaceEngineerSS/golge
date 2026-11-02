import pytest

from golge.data.tglc_bulk import check_script_order, find_url
from golge.data.tglc_lists import RangeReader, UnsortedListError

BASE = "https://archive.stsci.edu/hlsps/tglc"


def _line(ccd: str, gaia: str) -> str:
    groups = "00" + gaia[:14]
    path = (
        f"s0036/{ccd}/{groups[0:4]}/{groups[4:8]}/{groups[8:12]}/{groups[12:16]}/"
        f"hlsp_tglc_tess_ffi_gaiaid-{gaia}-s0036-{ccd}_tess_v1_llc.fits"
    )
    return f"curl -f --create-dirs --output '{path}' '{BASE}/{path}'"


# A small script in the official format, built for these tests.
IDS = sorted(str(10**17 + 977 * i) for i in range(300)) + sorted(
    str(4 * 10**18 + 991 * i) for i in range(300)
)
LINES = [_line(ccd, gaia) for ccd in ("cam1-ccd1", "cam2-ccd1") for gaia in sorted(IDS)]
SCRIPT = ("#!/bin/sh\n" + "\n".join(LINES) + "\n").encode()


def _reader(blob: bytes) -> RangeReader:
    def read(_url: str, start: int, end: int) -> bytes:
        return blob[start:end]

    return read


@pytest.mark.parametrize(
    ("ccd", "camera", "gaia"), [("cam1-ccd1", 1, IDS[5]), ("cam2-ccd1", 2, IDS[450])]
)
def test_finds_the_line_and_returns_its_url_verbatim(ccd: str, camera: int, gaia: str) -> None:
    hit = find_url(
        (36, camera, 1), int(gaia), size=len(SCRIPT), read=_reader(SCRIPT), chunk_bytes=1024
    )
    assert hit is not None
    assert f"gaiaid-{gaia}-s0036-{ccd}" in hit.url
    assert hit.url.startswith(BASE)


def test_absent_star_gives_none() -> None:
    hit = find_url((36, 1, 1), 123, size=len(SCRIPT), read=_reader(SCRIPT), chunk_bytes=1024)
    assert hit is None


def test_sorted_script_passes_the_order_check() -> None:
    check_script_order("s.sh", len(SCRIPT), _reader(SCRIPT), chunk_bytes=1024)


def test_rotated_script_fails_the_order_check() -> None:
    rotated = ("#!/bin/sh\n" + "\n".join(LINES[300:] + LINES[:300]) + "\n").encode()
    with pytest.raises(UnsortedListError):
        check_script_order("s.sh", len(rotated), _reader(rotated), chunk_bytes=1024)
