import pytest

from golge.data.tglc_lists import RangeReader, UnsortedListError, check_sorted, contains

# A small sorted list in the TGLC target-list format, built for these tests.
ROWS = [f"{100000 + 7 * i},{5000 + i},10.0,-20.0" for i in range(2000)]
SORTED = ("#GAIADR3_ID,TIC_ID,RA,DEC\n" + "\n".join(ROWS) + "\n").encode()


def _reader(blob: bytes, calls: list[tuple[int, int]] | None = None) -> RangeReader:
    def read(_url: str, start: int, end: int) -> bytes:
        if calls is not None:
            calls.append((start, end))
        return blob[start:end]

    return read


@pytest.mark.parametrize("gaia_id", [100000, 100007, 100000 + 7 * 1234, 100000 + 7 * 1999])
def test_finds_present_ids(gaia_id: int) -> None:
    assert contains("list.csv", len(SORTED), gaia_id, _reader(SORTED), chunk_bytes=256)


@pytest.mark.parametrize("gaia_id", [99999, 100001, 100000 + 7 * 1234 + 3, 999999])
def test_rejects_absent_ids(gaia_id: int) -> None:
    assert not contains("list.csv", len(SORTED), gaia_id, _reader(SORTED), chunk_bytes=256)


def test_uses_few_reads() -> None:
    calls: list[tuple[int, int]] = []
    contains("list.csv", len(SORTED), 100000 + 7 * 777, _reader(SORTED, calls), chunk_bytes=256)
    assert len(calls) < 20


def test_sorted_list_passes_the_sample_check() -> None:
    check_sorted("list.csv", len(SORTED), _reader(SORTED), chunk_bytes=256)


def test_list_of_two_sorted_runs_is_detected() -> None:
    rotated = ROWS[1000:] + ROWS[:1000]
    blob = ("#GAIADR3_ID,TIC_ID,RA,DEC\n" + "\n".join(rotated) + "\n").encode()
    with pytest.raises(UnsortedListError):
        check_sorted("list.csv", len(blob), _reader(blob), chunk_bytes=256)
