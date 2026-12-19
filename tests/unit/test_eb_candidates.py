"""The eclipsing-binary candidate selection, on synthetic triage rows built here."""

from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge.campaign import eb_candidates as eb
from golge.config import load_config

TRIAGE = {str(k): dict(v) for k, v in load_config("exploratory")["triage"].items()}
CFG = eb.eb_config()


def _row(**change: Any) -> dict[str, Any]:  # noqa: ANN401
    """Return one synthetic promoted TCE that passes every condition."""
    row: dict[str, Any] = {
        "synthetic": True,
        "tic_id": 1,
        "kind": "single",
        "t0_btjd": 2000.0,
        "t0_2_btjd": np.nan,
        "duration_days": 0.3,
        "depth": 0.05,
        "period_days": np.nan,
        "set_aside": False,
        "cross_product_state": "covered",
        "cross_product_sigma": 12.0,
        "cross_product_sign": False,
        "flux_background_flag": False,
        "companion_radius_rjup": 3.0,
        "triage_stellar_depth": True,
        "triage_edge": False,
        "triage_repeating": False,
        "triage_bad_flux": False,
        "triage_same_time": False,
        "same_time_stars": 0,
        "same_time_expected": 0.0,
        "same_time_sigma": 0.0,
        "triage_overshoot": False,
        "triage_adjacent_brightening": False,
        "known_object": False,
        "distinct_events_on_star": 1,
    }
    row.update(change)
    return row


def _table(*rows: dict[str, Any]) -> pd.DataFrame:
    from golge.campaign.explore import TRIAGE_REASONS  # noqa: PLC0415

    frame = pd.DataFrame(list(rows))
    for column, _ in TRIAGE_REASONS:
        if column not in frame:
            frame[column] = False
    return frame


def test_a_clean_deep_single_is_listed_and_known_objects_stay() -> None:
    table = _table(_row(), _row(tic_id=2, known_object=True))
    assert eb.conditions(table, TRIAGE, CFG).all(axis=1).tolist() == [True, True]


@pytest.mark.parametrize(
    ("change", "fails"),
    [
        ({"kind": "periodic", "period_days": 40.0}, "a single event or a duo"),
        (
            {"triage_stellar_depth": False, "companion_radius_rjup": 1.5},
            "the stellar-depth rule is set",
        ),
        ({"set_aside": True}, "the star is not set aside"),
        ({"cross_product_sigma": 4.9}, "the second product confirms the event"),
        ({"cross_product_state": "not covered"}, "the second product confirms the event"),
        ({"triage_overshoot": True}, "no adopted artefact rule"),
        ({"triage_adjacent_brightening": True}, "no adopted artefact rule"),
        ({"flux_background_flag": True}, "no other artefact rule"),
        ({"distinct_events_on_star": 5}, "repeating within a long-period binary"),
        ({"triage_edge": True}, "neither the edge rule nor a same-time rule"),
        ({"triage_same_time": True}, "neither the edge rule nor a same-time rule"),
    ],
)
def test_each_condition_removes_what_it_names(change: dict[str, Any], fails: str) -> None:
    passed = eb.conditions(_table(_row(**change)), TRIAGE, CFG)
    assert eb.first_failed(passed).tolist() == [fails]


def test_four_distinct_events_pass_but_a_short_periodic_tce_on_the_star_does_not() -> None:
    four = _table(_row(distinct_events_on_star=4, triage_repeating=True))
    assert eb.conditions(four, TRIAGE, CFG).all(axis=1).tolist() == [True]
    short = _table(_row(), _row(kind="periodic", period_days=3.2))
    long = _table(_row(), _row(kind="periodic", period_days=45.0))
    assert eb.conditions(short, TRIAGE, CFG).all(axis=1).tolist() == [False, False]
    assert eb.conditions(long, TRIAGE, CFG).all(axis=1).tolist()[0]


def test_the_distinct_events_are_recomputed_when_the_column_is_missing() -> None:
    rows = [_row(t0_btjd=t) for t in (2000.0, 2000.1, 2100.0, 2400.0)]
    with_column = _table(*[{**r, "distinct_events_on_star": 3} for r in rows])
    without = _table(*rows).drop(columns="distinct_events_on_star")
    assert eb.star_counts(without, 20.0).loc[1, "distinct_events_on_star"] == 3
    assert eb.star_counts(with_column, 20.0).loc[1, "distinct_events_on_star"] == 3


@pytest.mark.parametrize(
    ("vsx_type", "eclipsing"),
    [
        ("EA", True),
        ("EA/DM", True),
        ("EW:", True),
        ("ROT+EA", True),
        ("E|ELL", True),
        ("ESD", True),
        ("WWC/E", True),
        ("EP", False),
        ("ELL", False),
        ("ROT", False),
        ("DCEP", False),
        ("", False),
        (np.nan, False),
    ],
)
def test_vsx_eclipsing_types(vsx_type: object, eclipsing: bool) -> None:  # noqa: FBT001
    assert eb.is_eclipsing(vsx_type, CFG["vsx_eclipsing_types"]) is eclipsing


def test_period_classes() -> None:
    assert eb.period_class(3.0, 20.0) == eb.SHORT
    assert eb.period_class(20.0, 20.0) == eb.SHORT
    assert eb.period_class(120.0, 20.0) == eb.LONG
    assert eb.period_class(np.nan, 20.0) == eb.NO_PERIOD
    assert eb.period_class("", 20.0) == eb.NO_PERIOD


def test_why_a_known_binary_is_missed() -> None:
    empty = _table(_row()).iloc[0:0]
    assert eb.miss_reason(empty, eb.conditions(empty, TRIAGE, CFG)) == eb.NO_TCE
    for rows, reason in [
        (_table(_row()), ""),
        (_table(_row(set_aside=True)), eb.ASIDE),
        (_table(_row(kind="periodic", period_days=2.0)), eb.ONLY_PERIODIC),
        (
            _table(_row(triage_edge=True), _row(cross_product_sigma=1.0)),
            "neither the edge rule nor a same-time rule",
        ),
    ]:
        assert eb.miss_reason(rows, eb.conditions(rows, TRIAGE, CFG)) == reason


def test_an_empty_list_keeps_its_text_columns() -> None:
    columns = eb.known_columns([], [])
    assert columns.empty
    assert list(columns["known_kind"]) == []
    assert columns["known"].dtype == bool


def test_known_kinds() -> None:
    near = [
        {"vsx_name": "", "vsx_type": "", "vsx_period_days": np.nan, "vsx_eclipsing": False},
        {"vsx_name": "V1", "vsx_type": "EA", "vsx_period_days": 3.0, "vsx_eclipsing": True},
        {"vsx_name": "V2", "vsx_type": "ROT", "vsx_period_days": np.nan, "vsx_eclipsing": False},
        {"vsx_name": "", "vsx_type": "", "vsx_period_days": np.nan, "vsx_eclipsing": False},
    ]
    matches = [[], [], [], ["tess_ebs (within 42 arcsec)"]]
    columns = eb.known_columns(matches, near)
    assert list(columns["known_kind"]) == [
        "not known",
        "known eclipsing binary",
        "known object or variable",
        "known eclipsing binary",
    ]
    assert list(columns["known"]) == [False, True, True, True]


def test_the_ecliptic_band_column() -> None:
    frame = eb.ecliptic_columns(pd.Series([90.0, 90.0, np.nan]), pd.Series([23.4, 80.0, 0.0]), 20.0)
    assert frame["in_ecliptic_band"].tolist() == [True, False, False]
    assert abs(frame["ecl_lat_deg"].iloc[0]) < 1.0
