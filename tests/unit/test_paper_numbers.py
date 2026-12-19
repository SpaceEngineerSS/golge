"""Tests of the paper's numbers table and upper limit (paper/scripts). Synthetic values only."""

import sys
from pathlib import Path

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


def test_the_covered_share_of_phases() -> None:
    # One window of 10 d: a 40 d orbit puts a transit in it for a quarter of phases.
    assert rate_limit.covered_share([(0.0, 10.0)], 40.0) == pytest.approx(0.25)
    # Two windows a period apart cover the same phases once.
    assert rate_limit.covered_share([(0.0, 10.0), (40.0, 50.0)], 40.0) == pytest.approx(0.25)
    # Half a period apart, they cover half of the phases.
    assert rate_limit.covered_share([(0.0, 10.0), (20.0, 30.0)], 40.0) == pytest.approx(0.5)
    # A window longer than the period covers every phase.
    assert rate_limit.covered_share([(0.0, 50.0)], 40.0) == 1.0


def test_the_poisson_upper_limits() -> None:
    assert rate_limit.poisson_upper(0, 0.95) == pytest.approx(2.9957, abs=1e-4)
    assert rate_limit.poisson_upper(1, 0.95) == pytest.approx(4.7439, abs=1e-4)
