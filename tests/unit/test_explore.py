"""The exploratory campaign's target draw and indexed header lookup (synthetic tables)."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from golge.campaign.explore import (
    campaign_config,
    draw,
    evaluate,
    header_lookup,
    novelty_columns,
    placements,
    ring_points,
    set_aside,
)
from golge.campaign.select import SectorDates

DATES = SectorDates(
    {4: date(2018, 10, 19), 5: date(2018, 11, 15), 31: date(2020, 10, 22)},
    {4: date(2018, 11, 14), 5: date(2018, 12, 11), 31: date(2020, 11, 18)},
)
FILTER = {
    "obj_type": "STAR",
    "exclude_dispositions": ["ARTIFACT"],
    "exclude_lumclass": ["GIANT"],
    "flag_missing_lumclass": "check",
}


def _tic(rows: list[tuple[int, str, str | None, str | None]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ID": t,
                "ra": 60.0,
                "dec": -30.0,
                "Tmag": 12.0,
                "Teff": 5000.0,
                "objType": kind,
                "lumclass": lum,
                "disposition": disp,
            }
            for t, kind, lum, disp in rows
        ]
    )


def test_each_star_gets_the_first_failing_test_as_its_reason() -> None:
    tic = _tic(
        [
            (1, "STAR", "DWARF", None),
            (2, "EXTENDED", "DWARF", None),
            (3, "STAR", "GIANT", None),
            (4, "STAR", "DWARF", None),
            (5, "STAR", "DWARF", None),
            (6, "STAR", "DWARF", None),
            (7, "STAR", "DWARF", None),
            (8, "STAR", None, "ARTIFACT"),
            (9, "STAR", None, None),
        ]
    )
    out = evaluate(
        tic,
        tic_filter=FILTER,
        short={4: [109]},
        excluded={5},
        sectors={1: [4, 31], 3: [4, 31], 4: [4, 31], 5: [4, 31], 7: [4, 5], 9: [5, 31]},
        dates=DATES,
        min_days=365.25,
    ).set_index("tic_id")
    assert out["reason"].to_dict() == {
        1: "",
        2: "not a usable TIC star",
        3: "excluded luminosity class",
        4: "not FFI-only",
        5: "held out (validation, basis or retention star)",
        6: "no QLP or TESS-SPOC light curve",
        7: "light curves in one season only",
        8: "not a usable TIC star",
        9: "",
    }
    assert out.loc[9, "flag"] == "check"
    assert not out.loc[4, "ffi_only"]


def test_the_draw_takes_n_eligible_stars_whatever_the_table_order() -> None:
    table = pd.DataFrame({"tic_id": range(1, 21), "reason": ["", "x"] * 10})
    first = draw(table, 4, 7)
    assert int(first.sum()) == 4
    assert set(table.loc[first, "tic_id"]) <= set(range(1, 21, 2))
    shuffled = table.sample(frac=1.0, random_state=1)
    assert set(shuffled.loc[draw(shuffled, 4, 7), "tic_id"]) == set(table.loc[first, "tic_id"])
    assert int(draw(table, 50, 7).sum()) == 10


def test_placements_come_from_the_segment_headers() -> None:
    segments = pd.DataFrame(
        {"sector": [31, 4, 4], "camera": [2, 2, 2], "ccd": [2, 2, 2], "source_product": "QLP"}
    )
    assert placements(segments) == [[4, 2, 2], [31, 2, 2]]


def test_ring_points_start_at_the_centre() -> None:
    points = ring_points(60.0, -30.0, 4.0, 8)
    assert points[0] == (60.0, -30.0)
    assert len(points) == 9
    assert points[1][1] == pytest.approx(-26.0, abs=1e-6)


def test_header_lookup_resumes_and_refuses_a_header_of_another_star(tmp_path: Path) -> None:
    rows = pd.DataFrame({"tic_id": [1, 2], "sector": [4, 4], "obsid": ["u1", "u2"]})
    calls: list[str] = []

    def fetch(url: str) -> str:
        calls.append(url)
        if url == "u2":
            raise OSError
        return url

    def read(path: str) -> tuple[int, int, int, int, float]:
        return (int(path[1:]), 4, 2, 2, 12.0)

    path = tmp_path / "lookup.parquet"
    out = header_lookup(rows, path, fetch, read, 2)
    assert out.to_dict("records") == [
        {"tic_id": 1, "sector": 4, "camera": 2, "ccd": 2},
        {"tic_id": 2, "sector": 4, "camera": -1, "ccd": -1},
    ]
    calls.clear()
    assert len(header_lookup(rows, path, fetch, read, 2)) == 2
    assert calls == []
    wrong = pd.DataFrame({"tic_id": [3], "sector": [4], "obsid": ["u9"]})
    with pytest.raises(ValueError, match="header TIC 9"):
        header_lookup(wrong, path, fetch, read, 1)


def test_stars_over_the_tce_cap_are_set_aside() -> None:
    assert set_aside({1: 20, 2: 21, 3: 0}, 20) == {2}


def test_the_campaign_is_named_by_the_argument_the_environment_or_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOLGE_CAMPAIGN", raising=False)
    assert campaign_config()["campaign"]["name"] == "campaign-1"
    monkeypatch.setenv("GOLGE_CAMPAIGN", "campaign-2")
    second = campaign_config()
    assert second["campaign"]["name"] == "campaign-2"
    assert (second["field"]["ra"], second["field"]["dec"]) == (120.0, 20.0)
    assert second["campaign"]["label"] == "exploratory, validation incomplete"
    assert campaign_config("campaign-1")["field"]["ra"] == 60.0
    with pytest.raises(KeyError):
        campaign_config("campaign-9")


def test_novelty_tags_of_an_event_and_its_star() -> None:
    used = [4, 5, 31]
    inside = novelty_columns([4, 31], [4], used, in_hawthorn=False)
    assert inside == {
        "event_outside_hawthorn_sectors": False,
        "star_has_tess_spoc": True,
        "star_in_hawthorn_sample": True,
    }
    outside = novelty_columns([44, 71], [44], used, in_hawthorn=False)
    assert outside == {
        "event_outside_hawthorn_sectors": True,
        "star_has_tess_spoc": True,
        "star_in_hawthorn_sample": False,
    }
    assert novelty_columns([44], [], used, in_hawthorn=True)["star_in_hawthorn_sample"]
    assert not novelty_columns([44], [], used, in_hawthorn=False)["star_has_tess_spoc"]
