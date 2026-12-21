"""Tests of the validation gate's version 2 rules (golge.validation.gate_v2, gate_run.v2_result)."""

import math

import pandas as pd
import pytest

from golge.config import load_config
from golge.data.tglc_lists import lists_cover, needed_pairs, stored_urls
from golge.validation import gate_v2
from golge.validation.gate_run import object_label, v2_result

SEARCH = load_config("search")
VALIDATION = load_config("validation")
EXPECTED = VALIDATION["expected_snr"]
GATE = VALIDATION["gate"]


def test_calibration_is_the_two_named_terms() -> None:
    assert math.isclose(gate_v2.calibration(EXPECTED), math.sqrt(0.81) / 1.20)
    assert gate_v2.calibration({"snr_calibration": 1.0}) == 1.0


def epoch(t: float, product: str, season: int, snr: float) -> gate_v2.EpochSNR:
    return gate_v2.EpochSNR(t, 1, product, season, snr, uncotrended=False)


def test_a_spoc_epoch_above_the_single_threshold_is_single_detectable() -> None:
    # 11.2 / 0.75 = 14.9: an uncalibrated 15 passes, 14.5 does not.
    found = gate_v2.routes([epoch(1.0, "TESS-SPOC", 0, 15.0)], 0.75, SEARCH, EXPECTED)
    assert found["route"] == gate_v2.SINGLE
    assert found["detectable_epochs"] == [1.0]
    weak = gate_v2.routes([epoch(1.0, "TESS-SPOC", 0, 14.5)], 0.75, SEARCH, EXPECTED)
    assert weak["route"] == gate_v2.BELOW


def test_a_qlp_single_is_never_single_detectable() -> None:
    found = gate_v2.routes([epoch(1.0, "QLP", 0, 100.0)], 0.75, SEARCH, EXPECTED)
    assert found["route"] == gate_v2.BELOW


def test_two_qlp_epochs_in_two_seasons_are_duo_detectable_in_quadrature() -> None:
    # QLP duo threshold 15.4: 0.75 x hypot(15, 15) = 15.9 passes.
    pair = [epoch(1.0, "QLP", 0, 15.0), epoch(400.0, "QLP", 1, 15.0)]
    found = gate_v2.routes(pair, 0.75, SEARCH, EXPECTED)
    assert found["route"] == gate_v2.DUO
    assert found["detectable_epochs"] == [1.0, 400.0]
    one_season = [epoch(1.0, "QLP", 0, 15.0), epoch(20.0, "QLP", 0, 15.0)]
    assert gate_v2.routes(one_season, 0.75, SEARCH, EXPECTED)["route"] == gate_v2.PERIODIC_ONLY


def test_an_uncotrended_qlp_epoch_takes_the_uncotrended_duo_threshold() -> None:
    pair = [
        gate_v2.EpochSNR(1.0, 1, "QLP", 0, 15.0, uncotrended=True),
        epoch(400.0, "QLP", 1, 15.0),
    ]
    found = gate_v2.routes(pair, 0.75, SEARCH, EXPECTED)
    assert found["duo_threshold"] == 57.3
    assert found["route"] == gate_v2.BELOW


def test_three_epochs_without_a_single_route_are_periodic_only() -> None:
    three = [epoch(t, "QLP", s, 30.0) for t, s in ((1.0, 0), (30.0, 0), (400.0, 1))]
    assert gate_v2.routes(three, 0.75, SEARCH, EXPECTED)["route"] == gate_v2.PERIODIC_ONLY
    assert gate_v2.routes([], 0.75, SEARCH, EXPECTED)["route"] == gate_v2.NOT_COVERED


def test_covered_bins_and_scored_fits() -> None:
    assert [gate_v2.covered_bin(n) for n in (1, 2, 3, 7)] == ["1", "2", "3+", "3+"]
    assert gate_v2.scored_fit("single")
    assert gate_v2.scored_fit("duo")
    assert not gate_v2.scored_fit("periodic")


def test_a_lookup_for_other_stars_is_not_reused() -> None:
    needed = needed_pairs([1, 2], [[10, 60], [20]], 12, 55)
    assert needed == {(2, 20)}
    assert not lists_cover({(1, 13)}, needed)
    assert lists_cover({(2, 20), (1, 13)}, needed)
    assert stored_urls({"1": [["TGLC", "u"]]}, {1}) is None
    assert stored_urls({"stars": [1, 2], "urls": {}}, {1}) is None
    assert stored_urls({"stars": [1], "urls": {"1": [["TGLC", "u"]]}}, {1}) == {1: [("TGLC", "u")]}


def table(rows: list[dict[str, object]]) -> pd.DataFrame:
    base = {
        "name": "x",
        "recovered": True,
        "v2_route": "single",
        "v2_covered_bin": "1",
        "v2_expected_detectable": True,
        "v2_recovered": True,
        "v2_matched_kind": "single",
        "v2_duo_counted": False,
        "v2_duo_contained": False,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


def test_v2_scores_detection_without_the_shared_hosts_and_needs_the_duo_fallback() -> None:
    rows = table([{"name": f"o{i}", "v2_recovered": i != 0} for i in range(10)])
    shared = [i == 0 for i in range(10)]  # the one miss sits on a shared host
    with pytest.raises(ValueError, match="gate-duo-injection"):
        v2_result(rows, {}, [], shared, None, GATE)
    result = v2_result(rows, {}, [], shared, {"contained": [True] * 10}, GATE)
    assert result["detection"]["n"] == 9
    assert result["detection"]["recovered"] == 9
    assert result["duo_test_source"].startswith("injected duos")
    assert result["reported_not_scored"]["host_overlap"]["excluded_objects"] == ["o0"]
    assert result["reported_not_scored"]["host_overlap"]["objects_on_shared_hosts"] == 1


def test_v2_leaves_periodic_fits_out_of_coverage() -> None:
    rows = table(
        [
            {"name": "single", "v2_matched_kind": "single"},
            {"name": "periodic", "v2_matched_kind": "periodic"},
        ]
    )
    z = {0: {"radius_ratio": 0.1}, 1: {"radius_ratio": 50.0}}
    status = [(0, "fitted"), (1, "fitted")]
    result = v2_result(rows, z, status, [False, False], {"contained": [True] * 10}, GATE)
    assert result["coverage"]["radius_ratio"]["n"] == 1
    assert result["convergence"]["fit_jobs"] == 1
    periodic = result["reported_not_scored"]["periodic_fits"]
    assert periodic == [
        {
            "object": "periodic",
            "radius_ratio": 50.0,
            "period_status": gate_v2.PERIOD_NOT_VALIDATED,
        }
    ]


def test_toi_objects_are_labelled_by_their_toi() -> None:
    assert object_label({"name": "Kepler-47 d", "toi": float("nan"), "tic_id": 1}) == "Kepler-47 d"
    assert object_label({"name": None, "toi": 1260.03, "tic_id": 1}) == "TOI-1260.03"
    assert object_label({"name": None, "toi": float("nan"), "tic_id": 7}) == "TIC 7"


def test_detection_at_the_information_factors_uses_the_v2_match() -> None:
    # The stage-1 match says recovered, the version 2 match does not.
    rows = table([{"recovered": True, "v2_recovered": False, "v2_expected_detectable_at_1": True}])
    result = v2_result(rows, {}, [], [False], {"contained": [True] * 10}, GATE)
    assert result["reported_not_scored"]["detection_at_information_factors"]["1"]["recovered"] == 0


def test_the_period_test_is_not_applicable_and_does_not_fail_the_gate() -> None:
    # Single and duo fits carry no period: the period test has no case, and
    # under the 2026-12-21 amendment it is "not applicable", not failed.
    rows = table([{"name": f"o{i}"} for i in range(10)])
    z = {i: {"t0_btjd": 0.1, "radius_ratio": -0.2, "duration_days": 0.3} for i in range(10)}
    status = [(i, "fitted") for i in range(10)]
    result = v2_result(rows, z, status, [False] * 10, {"contained": [True] * 10}, GATE)
    assert GATE["not_applicable"] == ["period_days"]
    assert result["coverage"]["period_days"]["status"] == "not applicable"
    assert result["coverage"]["period_days"]["tested_by"].startswith("duo_containment")
    assert result["passed"]
    # The per-test level stays as computed for all four parameters.
    alpha = result["coverage"]["t0_btjd"]["alpha_per_test"]
    assert math.isclose(alpha, 1 - 0.95 ** (1 / (3 * len(GATE["parameters"]))))
