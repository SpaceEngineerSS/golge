"""Gate evaluation (P3.3) on light curves and TCE tables made up here; every light curve is synthetic."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.validation import evaluate

SEARCH = load_config("search")
EXPECTED = load_config("validation")["expected_snr"]


def _lc(sigma: float = 1e-3) -> StarLightCurve:
    time = np.concatenate([np.arange(0, 27, 600 / 86400), np.arange(730, 757, 600 / 86400)])
    n = time.size
    rng = np.random.default_rng(1)
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=1 + rng.normal(0, sigma, n),
        flux_err=np.full(n, sigma),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.where(time < 100, 30, 60),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 600.0),
        photometry={"QLP": "test"},
        synthetic=True,
    )


def test_covered_epochs_need_data_across_the_transit() -> None:
    lc = _lc()
    assert evaluate.covered_epochs(lc, 10.0, 360.0, 0.25, 0.5) == pytest.approx([10.0, 730.0])
    assert evaluate.covered_epochs(lc, 10.0, 730.0, 0.25, 0.5) == pytest.approx([10.0, 740.0])
    assert evaluate.covered_epochs(lc, 30.0, 1000.0, 0.25, 0.5) == []


def test_point_sigma_recovers_white_noise() -> None:
    sigma, cadence = evaluate.point_sigma(_lc(2e-3), 10.0, 5.0)
    assert sigma == pytest.approx(2e-3, rel=0.1)
    assert cadence == 600.0


def test_promotion_threshold_follows_the_two_tier_rule() -> None:
    assert evaluate.promotion_threshold("TESS-SPOC", 1, SEARCH, EXPECTED) == 11.2
    assert evaluate.promotion_threshold("TGLC", 1, SEARCH, EXPECTED) == 30.4
    assert evaluate.promotion_threshold("QLP", 1, SEARCH, EXPECTED) is None
    assert evaluate.promotion_threshold("QLP", 2, SEARCH, EXPECTED) == 15.4


def test_expected_snr_scales_with_root_points() -> None:
    one = evaluate.expected_snr(1e-3, 0.25, 1e-3, 600.0, 1.0)
    assert one == pytest.approx(6.0)


def test_the_snr_calibration_scales_the_expected_snr_and_defaults_to_none() -> None:
    assert EXPECTED["snr_calibration"] == 1.0  # the pre-registered rule
    assert evaluate.expected_snr(1e-3, 0.25, 1e-3, 600.0, 0.5) == pytest.approx(3.0)


def _tces() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "kind": "single",
                "t0_btjd": 10.05,
                "t0_2_btjd": None,
                "promotion": "single, promoted",
            },
            {
                "kind": "single",
                "t0_btjd": 400.0,
                "t0_2_btjd": None,
                "promotion": "single, QLP, FAR target not met",
            },
            {
                "kind": "duo",
                "t0_btjd": 9.0,
                "t0_2_btjd": 740.0,
                "promotion": "duo, promoted",
                "aliases": [
                    {"period_days": 730.0, "pruned": False},
                    {"period_days": 365.0, "pruned": True},
                ],
            },
        ]
    )


def test_match_takes_promoted_tces_only_within_the_tolerance() -> None:
    got = evaluate.match([10.0, 740.0], _tces(), 0.25, 0.5)
    assert got is not None
    assert got["kind"] == "duo"  # its second event is exact
    assert evaluate.match([400.0], _tces(), 0.25, 0.5) is None  # unpromoted QLP single
    assert evaluate.match([600.0], _tces(), 0.25, 0.5) is None


ARCHIVE_P = 28.17232  # TOI-2095 c's archive period; the rest of this case is synthetic


def _periodic_tce(period: float, t0: float) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "kind": "periodic",
                "t0_btjd": t0,
                "t0_2_btjd": None,
                "period_days": period,
                "promotion": "periodic, promoted",
            }
        ]
    )


def _rule() -> evaluate.PeriodRule:
    gate_cfg = load_config("validation")["gate"]
    return evaluate.PeriodRule(
        ARCHIVE_P,
        tuple((int(n), int(d)) for n, d in gate_cfg["periodic_period_ratios"]),
        float(gate_cfg["periodic_period_rel_tolerance"]),
    )


def test_a_periodic_tce_of_another_period_no_longer_matches() -> None:
    # Covered epochs of the object; a TCE at 17.66 d (the sibling) lands on the first.
    epochs = [10.0 + n * ARCHIVE_P for n in (0, 13, 26)]
    sibling = _periodic_tce(17.66483, 10.01 - 17.66483 * 3)
    assert evaluate.match(epochs, sibling, 0.25, 0.5) is not None  # the pre-registered rule
    assert evaluate.match(epochs, sibling, 0.25, 0.5, _rule()) is None
    assert evaluate.period_ratio(17.66483, _rule()) is None  # 0.627, 6 % from 2/3


def test_a_periodic_tce_at_the_period_or_a_small_ratio_matches_on_two_epochs() -> None:
    epochs = [10.0 + n * ARCHIVE_P for n in (0, 12, 24)]
    same = _periodic_tce(ARCHIVE_P * 1.0001, 10.02)
    assert evaluate.match(epochs, same, 0.25, 0.5, _rule()) is not None
    assert evaluate.period_ratio(ARCHIVE_P * 1.0001, _rule()) == (1, 1)
    alias = _periodic_tce(1.5 * ARCHIVE_P, 10.02)  # on epochs 0, 12 and 24 (every 3/2)
    assert evaluate.match(epochs, alias, 0.25, 0.5, _rule()) is not None
    assert evaluate.period_ratio(1.497 * ARCHIVE_P, _rule()) == (3, 2)  # TOI-4504 c's ratio
    # The right period on one covered epoch only, of two: not matched.
    off = [10.0, 10.0 + 5 * ARCHIVE_P + 1.0]
    assert evaluate.match(off, same, 0.25, 0.5) is not None
    assert evaluate.match(off, same, 0.25, 0.5, _rule()) is None
    # One covered epoch: one event on it suffices.
    assert evaluate.match([10.0], same, 0.25, 0.5, _rule()) is not None


def test_alias_containment_uses_surviving_aliases() -> None:
    duo = _tces().iloc[2].to_dict()
    assert evaluate.alias_contains(duo, 731.0, 0.01)
    assert not evaluate.alias_contains(duo, 365.0, 0.01)


def test_z_rows_propagate_the_mid_time_and_skip_ttv_objects() -> None:
    obj = {
        "t0_btjd": 10.0,
        "t0_err_days": 0.001,
        "period_days": 365.0,
        "period_err_days": 0.001,
        "radius_ratio": 0.05,
        "radius_ratio_err": 0.001,
        "duration_hours": 6.0,
        "duration_err_hours": 0.1,
        "ttv_flag": False,
    }
    fit = {
        "values": {"t0_btjd": 740.004, "radius_ratio": 0.051, "duration_days": 0.25},
        "errors": {"t0_btjd": 0.003, "radius_ratio": 0.001, "duration_days": 0.01},
    }
    z = evaluate.z_rows(obj, fit)
    lit_sigma = np.hypot(0.001, 2 * 0.001)
    assert z["t0_btjd"] == pytest.approx(0.004 / np.hypot(0.003, lit_sigma))
    assert z["radius_ratio"] == pytest.approx(0.001 / np.hypot(0.001, 0.001))
    assert "period_days" not in z
    assert "t0_btjd" not in evaluate.z_rows({**obj, "ttv_flag": True}, fit)


def test_uncotrended_qlp_objects_take_the_uncotrended_duo_threshold() -> None:
    assert evaluate.promotion_threshold("QLP", 2, SEARCH, EXPECTED, uncotrended=True) == 57.3
    assert evaluate.promotion_threshold("QLP", 2, SEARCH, EXPECTED, uncotrended=False) == 15.4
    assert evaluate.promotion_threshold("TGLC", 1, SEARCH, EXPECTED, uncotrended=True) == 30.4
