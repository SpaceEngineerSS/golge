import pytest

from golge.data.tglc_lists import RangeReader, UnsortedListError, check_sorted, contains

# A small list in the TGLC target-list format, built for these tests. IDs of
# different lengths, sorted as text the way the real lists are.
IDS = sorted((str(100000 + 7 * i) for i in range(1000)), key=str)
IDS = sorted(IDS + [str(10000 + 13 * i) for i in range(1000)])
ROWS = [f"{gaia_id},{5000 + i},10.0,-20.0" for i, gaia_id in enumerate(IDS)]
SORTED = ("#GAIADR3_ID,TIC_ID,RA,DEC\n" + "\n".join(ROWS) + "\n").encode()


def _reader(blob: bytes, calls: list[tuple[int, int]] | None = None) -> RangeReader:
    def read(_url: str, start: int, end: int) -> bytes:
        if calls is not None:
            calls.append((start, end))
        return blob[start:end]

    return read


@pytest.mark.parametrize("gaia_id", [100000, 100007, 100000 + 7 * 999, 10000, 10000 + 13 * 500])
def test_finds_present_ids(gaia_id: int) -> None:
    assert contains("list.csv", len(SORTED), gaia_id, _reader(SORTED), chunk_bytes=256)


@pytest.mark.parametrize("gaia_id", [99999, 100001, 10001, 999999, 1])
def test_rejects_absent_ids(gaia_id: int) -> None:
    assert not contains("list.csv", len(SORTED), gaia_id, _reader(SORTED), chunk_bytes=256)


def test_uses_few_reads() -> None:
    calls: list[tuple[int, int]] = []
    contains("list.csv", len(SORTED), 10000 + 13 * 777, _reader(SORTED, calls), chunk_bytes=256)
    assert len(calls) < 20


def test_sorted_list_passes_the_sample_check() -> None:
    check_sorted("list.csv", len(SORTED), _reader(SORTED), chunk_bytes=256)


def test_numeric_order_is_not_text_order() -> None:
    numeric = sorted(IDS, key=int)
    blob = (
        "#GAIADR3_ID,TIC_ID,RA,DEC\n" + "\n".join(f"{i},1,0,0" for i in numeric) + "\n"
    ).encode()
    with pytest.raises(UnsortedListError):
        check_sorted("list.csv", len(blob), _reader(blob), chunk_bytes=256)


def test_list_of_two_sorted_runs_is_detected() -> None:
    rotated = ROWS[1000:] + ROWS[:1000]
    blob = ("#GAIADR3_ID,TIC_ID,RA,DEC\n" + "\n".join(rotated) + "\n").encode()
    with pytest.raises(UnsortedListError):
        check_sorted("list.csv", len(blob), _reader(blob), chunk_bytes=256)
