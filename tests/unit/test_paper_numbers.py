"""Tests of the paper's numbers table and upper limit (paper/scripts). Synthetic values only."""

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "paper" / "scripts"))

import numbers_table  # noqa: E402
import rate_limit  # noqa: E402


def test_values_print_with_thin_separators_and_fixed_decimals() -> None:
    assert numbers_table.fmt(37666) == "37{,}666"
    assert numbers_table.fmt(0.18919, 2) == "0.19"
    assert numbers_table.fmt(1234.5, 1) == "1{,}234.5"
    assert numbers_table.plain(3630.68797, 3) == "3630.688"
    assert numbers_table.pct(0.5541) == "55.4"


def test_a_number_needs_a_letters_only_name_used_once() -> None:
    table = numbers_table.Table()
    assert table.add("starsSearched", 37666, "data:x.parquet") == "37{,}666"
    with pytest.raises(ValueError, match="letters only"):
        table.add("stars2", 1, "data:x.parquet")
    with pytest.raises(ValueError, match="duplicate"):
        table.add("starsSearched", 1, "data:x.parquet")
    name, value, printed, source = table.rows[0]
    assert (name, value, printed, source) == (
        "starsSearched",
        "37666",
        "37{,}666",
        "data:x.parquet",
    )


def test_configuration_values_are_read_by_their_key_path() -> None:
    data = {
        "single": {"snr_threshold": {"TESS-SPOC": 11.2, "QLP": 20.0}},
        "study": {"retention_hours": [2.0, 6.0, 40.0]},
    }
    assert numbers_table.config_value(data, "single.snr_threshold.TESS-SPOC") == 11.2
    assert numbers_table.config_value(data, "study.retention_hours.0") == 2.0
    assert numbers_table.config_value(data, "study.retention_hours.-1") == 40.0
    with pytest.raises(KeyError):
        numbers_table.config_value(data, "single.missing")


def test_the_transit_count_of_each_phase() -> None:
    # One window of 10 d: a 40 d orbit puts one transit in it for a quarter of phases.
    one = rate_limit.transit_counts([(0.0, 10.0)], 40.0)
    assert np.mean(one >= 1) == pytest.approx(0.25)
    assert one.max() == 1
    # Two windows a period apart: the same quarter of phases, now with two transits.
    two = rate_limit.transit_counts([(0.0, 10.0), (40.0, 50.0)], 40.0)
    assert np.mean(two >= 1) == pytest.approx(0.25)
    assert set(np.unique(two)) == {0, 2}
    # Half a period apart, they cover half of the phases once each.
    half = rate_limit.transit_counts([(0.0, 10.0), (20.0, 30.0)], 40.0)
    assert np.mean(half >= 1) == pytest.approx(0.5)
    assert half.max() == 1
    # A window longer than the period holds a transit at every phase, two at a quarter.
    long = rate_limit.transit_counts([(0.0, 50.0)], 40.0)
    assert long.min() == 1
    assert np.mean(long == 2) == pytest.approx(0.25)


def test_the_poisson_upper_limits() -> None:
    assert rate_limit.poisson_upper(0, 0.95) == pytest.approx(2.9957, abs=1e-4)
    assert rate_limit.poisson_upper(1, 0.95) == pytest.approx(4.7439, abs=1e-4)
    assert rate_limit.poisson_upper(2, 0.95) == pytest.approx(6.2958, abs=1e-4)


def test_dr4_helpers_give_textbook_values() -> None:
    import dr4_extra  # noqa: PLC0415 - imports the follow-up script

    # Jupiter around the Sun: K is about 12.5 m/s.
    k = dr4_extra.semi_amplitude(4332.6, 1.0, 9.546e-4)
    assert k == pytest.approx(0.01247, rel=0.01)
    # The Sun's reflex orbit from Jupiter, seen from 10 pc: about 0.50 mas.
    assert dr4_extra.photocentre_mas(4332.6, 1.0, 9.546e-4, 10.0) == pytest.approx(0.497, rel=0.01)
    # No signal: the expected p-value of a constant velocity is about one half.
    assert dr4_extra.expected_pvalue(0.0, 1.0, 50) == pytest.approx(0.47, abs=0.03)
    assert dr4_extra.expected_pvalue(5.0, 1.0, 50) < 1e-100
    # A circular orbit's true anomaly is its mean anomaly.
    mean = np.linspace(0.0, 6.0, 7)
    assert np.allclose(dr4_extra.true_anomaly(mean, 0.0) % (2 * np.pi), mean)


def test_the_rv_fit_finds_a_synthetic_eccentric_orbit() -> None:
    import dr4_extra  # noqa: PLC0415

    rng = np.random.default_rng(3)
    time = np.sort(rng.uniform(0.0, 600.0, 40))
    period, e, k, omega, tp = 95.0, 0.5, 20.0, np.radians(240.0), 30.0
    nu = dr4_extra.true_anomaly(2 * np.pi * (time - tp) / period, e)
    rv = -20.0 + k * (np.cos(omega + nu) + e * np.cos(omega)) + rng.normal(0.0, 1.0, time.size)
    fit = dr4_extra.rv_fit(time, rv, np.ones(time.size), 1000.0, 1.0)
    assert fit["period_days"] == pytest.approx(period, rel=0.02)
    assert fit["eccentricity"] == pytest.approx(e, abs=0.1)
    assert fit["semi_amplitude_kms"] == pytest.approx(k, rel=0.15)
