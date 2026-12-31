"""The planet recovery of campaigns 21 to 108 (scripts/p4_planet_recovery.py; docs/reports/p4-planet-recovery.md)."""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import p4_planet_recovery as planets
from golge.validation.injection import Coverage

ROW = {"tic_id": 7, "radius_rsun": 1.0, "mass_msun": 1.0, "u1": 0.4, "u2": 0.2}


def cadences(start: float, stop: float) -> Coverage:
    """Return unbroken 10-minute cadences."""
    when = np.arange(start, stop, 600.0 / 86400.0)
    same = np.zeros(len(when), dtype=int)
    return Coverage(when, np.full(len(when), 600.0 / 86400.0), same, same)


def test_a_star_of_two_campaigns_counts_once_in_the_first() -> None:
    pool = [("campaign-100", 5), ("campaign-21", 5), ("campaign-22", 6)]
    drawn = planets.draw_stars(pool, 10, 1)
    assert sorted(drawn) == [("campaign-21", 5), ("campaign-22", 6)]
    assert planets.draw_stars(pool, 10, 1) == drawn


def test_the_planet_has_a_covered_transit() -> None:
    injection, facts = planets.draw_planet(ROW, (0.0, 25.0), cadences(0.0, 25.0), 0.7)
    assert injection is not None
    assert injection.data_epochs
    assert set(injection.data_epochs) <= set(injection.epochs)
    assert facts["covered_transits"] == len(injection.data_epochs)
    assert planets.RADIUS_RJUP[0] <= facts["radius_rjup"] <= planets.RADIUS_RJUP[1]
    # Unbroken data of 25 d: the covered share is the mean of min(25 / P, 1).
    log = math.log(500.0 / 10.0)
    expected = (math.log(2.5) + 25.0 * (1 / 25.0 - 1 / 500.0)) / log
    assert facts["covered_share"] == pytest.approx(expected, abs=0.07)
    # The Sun and a year: R / a = 0.00465.
    year = facts["transit_probability"] * (facts["period_days"] / 365.25) ** (2 / 3)
    assert year == pytest.approx(0.00465, rel=0.01)


def test_no_data_gives_no_planet() -> None:
    injection, facts = planets.draw_planet(ROW, (0.0, 25.0), cadences(0.0, 0.01), 0.7)
    assert injection is None
    assert facts["covered_share"] == 0.0


def test_a_perfect_search_is_worth_its_transiting_planets() -> None:
    rng = np.random.default_rng(3)
    n = 40_000
    table = pd.DataFrame(
        {
            "kept": True,
            "radius_rjup": np.exp(rng.uniform(*np.log(planets.RADIUS_RJUP), n)),
            "period_days": np.exp(rng.uniform(*np.log(planets.PERIOD_DAYS), n)),
            "covered_share": 0.5,
            "transit_probability": 0.01,
        }
    )
    for radius in planets.LIMIT_BINS:
        for period in planets.LIMIT_PERIODS:
            worth = 1000 * planets.star_worth(table, radius, period).mean()
            assert worth == pytest.approx(1000 * 0.5 * 0.01, rel=0.05)
    table["kept"] = False
    assert planets.star_worth(table, (0.6, 1.2), (10.0, 500.0)).sum() == 0


def test_only_the_columns_that_name_the_run_may_differ() -> None:
    ours = pd.DataFrame({"tce_id": ["a"], "snr": [9.5], "run_id": ["x"], "config_hash": ["1"]})
    theirs = ours.assign(run_id="y", config_hash="2")
    assert planets.table_differences(ours, theirs) == ""
    assert planets.table_differences(ours, theirs.assign(snr=9.6)) == "columns snr"
    assert "not 0" in planets.table_differences(ours, theirs.iloc[:0])
