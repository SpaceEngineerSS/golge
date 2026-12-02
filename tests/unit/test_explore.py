"""The exploratory campaign's target draw and indexed header lookup (synthetic tables)."""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from golge.campaign.explore import (
    campaign_config,
    companion_radius_rjup,
    distinct_events,
    draw,
    edge_distance,
    evaluate,
    event_flags,
    event_triage,
    header_lookup,
    novelty_columns,
    placements,
    ring_points,
    set_aside,
    triage_reasons,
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


def _synthetic_points(
    *,
    spoc_dip: float,
    qlp_change: float,
    background_rise: float,
    seed: int = 7,
) -> pd.DataFrame:
    """Return labelled synthetic points: one sector, two products, an event at t = 10.

    ``spoc_dip`` is the depth in TESS-SPOC, ``qlp_change`` the change in QLP
    (negative: a dip) and ``background_rise`` the relative rise of the
    TESS-SPOC background, all with the same triangular profile of 0.3 d.
    """
    rng = np.random.default_rng(seed)
    time = np.arange(0.0, 20.0, 1.0 / 144.0)
    profile = np.clip(1.0 - np.abs(time - 10.0) / 0.15, 0.0, None)
    rows = []
    for product, change in (("TESS-SPOC", -spoc_dip), ("QLP", qlp_change)):
        flux = 1.0 + change * profile + rng.normal(0.0, 0.0015, time.size)
        background = 800.0 * (1.0 + background_rise * profile) + rng.normal(0.0, 3.0, time.size)
        if product == "QLP":
            background = rng.normal(0.0, 50.0, time.size)
        rows.append(
            pd.DataFrame(
                {
                    "time_btjd": time,
                    "flux_norm": flux,
                    "background": background,
                    "quality": 0,
                    "sector": 31,
                    "source_product": product,
                    "synthetic": True,
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def test_a_dip_in_both_products_with_a_quiet_background_is_not_flagged() -> None:
    cfg = campaign_config()["flags"]
    points = _synthetic_points(spoc_dip=0.06, qlp_change=-0.055, background_rise=0.0)
    flags = event_flags(points, {31: "TESS-SPOC"}, [10.0], 0.25, cfg)
    assert flags["cross_product_state"] == "covered"
    assert not flags["cross_product_sign"]
    assert flags["cross_product_sigma"] > cfg["cross_product_sign"]["min_sigma"]
    assert flags["flux_background_state"] == "measured"
    assert not flags["flux_background_flag"]


def test_a_background_artefact_like_tic_168702787_sets_both_flags() -> None:
    # The followed-up case, as labelled synthetic data: a 1.9 % dip in
    # TESS-SPOC that mirrors a 5 % rise of its background, and a 1.7 %
    # brightening in QLP at the same time.
    cfg = campaign_config()["flags"]
    points = _synthetic_points(spoc_dip=0.019, qlp_change=0.017, background_rise=0.05)
    flags = event_flags(points, {31: "TESS-SPOC"}, [10.0], 0.25, cfg)
    assert flags["cross_product_sign"]
    assert flags["cross_product_sigma"] < 0
    assert flags["flux_background_flag"]
    assert (
        flags["flux_background_correlation"]
        < -cfg["flux_background_correlation"]["min_abs_correlation"]
    )


def test_a_dip_the_second_product_does_not_show_sets_only_the_sign_flag() -> None:
    cfg = campaign_config()["flags"]
    points = _synthetic_points(spoc_dip=0.02, qlp_change=0.0, background_rise=0.0)
    flags = event_flags(points, {31: "TESS-SPOC"}, [10.0], 0.25, cfg)
    assert flags["cross_product_sign"]
    assert not flags["flux_background_flag"]


def test_an_event_with_one_product_or_no_data_is_not_flagged() -> None:
    cfg = campaign_config()["flags"]
    points = _synthetic_points(spoc_dip=0.02, qlp_change=0.017, background_rise=0.05)
    alone = points[points["source_product"] == "TESS-SPOC"]
    flags = event_flags(alone, {31: "TESS-SPOC"}, [10.0], 0.25, cfg)
    assert flags["cross_product_state"] == "not covered"
    assert not flags["cross_product_sign"]
    assert flags["flux_background_flag"]
    gap = event_flags(points, {31: "TESS-SPOC"}, [40.0], 0.25, cfg)
    assert gap["cross_product_state"] == "not covered"
    assert gap["flux_background_state"] == "not measured"
    assert not gap["cross_product_sign"]
    assert not gap["flux_background_flag"]


def test_a_duo_is_flagged_when_either_event_is() -> None:
    cfg = campaign_config()["flags"]
    good = _synthetic_points(spoc_dip=0.06, qlp_change=-0.055, background_rise=0.0)
    bad = _synthetic_points(spoc_dip=0.019, qlp_change=0.017, background_rise=0.05, seed=8)
    bad = bad.assign(time_btjd=bad["time_btjd"] + 700.0, sector=58)
    points = pd.concat([good, bad], ignore_index=True)
    chosen = {31: "TESS-SPOC", 58: "TESS-SPOC"}
    flags = event_flags(points, chosen, [10.0, 710.0], 0.25, cfg)
    assert flags["cross_product_sign"]
    assert flags["flux_background_flag"]
    assert not event_flags(points, chosen, [10.0], 0.25, cfg)["cross_product_sign"]


def test_edge_distance_counts_sector_ends_and_gaps() -> None:
    time = np.concatenate([np.arange(0.0, 10.0, 0.02), np.arange(12.0, 20.0, 0.02)])
    assert edge_distance(time, 5.0, 0.5) == pytest.approx(4.98, abs=0.03)
    assert edge_distance(time, 0.3, 0.5) == pytest.approx(0.3, abs=0.03)
    assert edge_distance(time, 12.4, 0.5) == pytest.approx(0.4, abs=0.03)
    assert edge_distance(time, 19.9, 0.5) == pytest.approx(0.08, abs=0.03)
    assert edge_distance(time, 11.0, 0.5) == 0.0
    assert edge_distance(time, 25.0, 0.5) == 0.0
    assert edge_distance(np.array([]), 5.0, 0.5) == 0.0


def test_triage_flags_an_event_at_an_edge_and_a_segment_whose_flux_reaches_zero() -> None:
    cfg = campaign_config()["triage"]
    points = _synthetic_points(spoc_dip=0.02, qlp_change=-0.02, background_rise=0.0)
    chosen = {31: "TESS-SPOC"}
    middle = event_triage(points, chosen, [10.0], 0.25, cfg)
    assert not middle["triage_edge"]
    assert not middle["triage_bad_flux"]
    assert middle["edge_days"] == pytest.approx(10.0, abs=0.05)
    assert event_triage(points, chosen, [0.6], 0.25, cfg)["triage_edge"]
    assert event_triage(points, chosen, [19.5], 0.25, cfg)["triage_edge"]
    assert event_triage(points, chosen, [10.0, 19.5], 0.25, cfg)["triage_edge"]
    assert event_triage(points, chosen, [40.0], 0.25, cfg)["triage_edge"]
    gap = points[(points["time_btjd"] < 9.0) | (points["time_btjd"] > 9.8)]
    assert event_triage(gap, chosen, [10.0], 0.25, cfg)["triage_edge"]
    # Like TIC 54233891 (labelled synthetic): the searched product's flux runs down to zero.
    broken = points.copy()
    ramp = (broken["source_product"] == "TESS-SPOC") & (broken["time_btjd"] > 15.0)
    broken.loc[ramp, "flux_norm"] = np.linspace(1.0, 0.001, int(ramp.sum()))
    assert event_triage(broken, chosen, [10.0], 0.25, cfg)["triage_bad_flux"]
    assert not event_triage(broken, {31: "QLP"}, [10.0], 0.25, cfg)["triage_bad_flux"]


def test_companion_radius_and_distinct_events() -> None:
    assert companion_radius_rjup(0.01, 1.0) == pytest.approx(0.97318)
    assert (
        companion_radius_rjup(0.063, 1.134)
        > campaign_config()["triage"]["depth"]["max_radius_rjup"]
    )
    assert np.isnan(companion_radius_rjup(0.01, float("nan")))
    assert np.isnan(companion_radius_rjup(-0.01, 1.0))
    assert distinct_events([10.0], 0.3) == 1
    assert distinct_events([10.0, 710.0, 10.1, float("nan")], 0.3) == 2
    assert distinct_events([2518.3, 2541.6, 3240.0, 2541.7], 0.3) == 3


def test_triage_reasons_list_every_rule_that_is_set() -> None:
    assert triage_reasons({"triage_edge": False, "set_aside": False}) == []
    row = {"triage_edge": True, "cross_product_sign": True, "triage_stellar_depth": False}
    assert triage_reasons(row) == ["edge", "second product shows no dimming"]
