from datetime import date

import pandas as pd
import pytest

from golge.campaign.select import (
    SectorDates,
    StarFacts,
    attach_dr3_matches,
    baseline_days,
    has_new_baseline,
    novelty_tags,
    tmag_bin,
)
from golge.config import load_config

# Sector dates for these tests: one sector per year, 28 days long.
DATES = SectorDates(
    start={n: date(2018 + n, 1, 1) for n in range(1, 6)},
    stop={n: date(2018 + n, 1, 29) for n in range(1, 6)},
)


@pytest.mark.parametrize(
    ("tmag", "expected"),
    [(10.0, 0), (11.99, 0), (12.0, 1), (13.5, 2), (15.9, 4), (16.0, 4), (9.9, None), (16.1, None)],
)
def test_tmag_bin(tmag: float, expected: int | None) -> None:
    assert tmag_bin(tmag, [10.0, 12.0, 13.5, 14.5, 15.5, 16.0]) == expected


def test_baseline_uses_first_and_last_regular_sector() -> None:
    assert baseline_days([1, 3], DATES) == pytest.approx(731.0)
    assert baseline_days([2], DATES) == 0.0
    assert baseline_days([1, 99], DATES) == 0.0


def test_new_baseline_ignores_pairs_inside_used_set() -> None:
    assert not has_new_baseline([1, 2], {1, 2}, DATES, 365.0)
    assert has_new_baseline([1, 2, 4], {1, 2}, DATES, 365.0)
    assert not has_new_baseline([4], set(), DATES, 365.0)


def _facts(**overrides: object) -> StarFacts:
    fields: dict[str, object] = {
        "tmag": 14.0,
        "teff_k": 4200.0,
        "lumclass": "DWARF",
        "lc_sectors": [1, 2, 60],
        "tess_spoc_sectors": [],
        "in_hawthorn": False,
    }
    fields.update(overrides)
    return StarFacts(**fields)  # type: ignore[arg-type]


def test_novelty_tags_with_repository_config() -> None:
    selection = load_config("selection")
    tags = novelty_tags(_facts(), DATES, selection)
    assert tags == {
        "faint": True,
        "km_dwarf": True,
        "new_baseline": False,
        "outside_prior_samples": True,
    }


def test_hot_or_giant_stars_are_not_km_dwarfs() -> None:
    selection = load_config("selection")
    assert not novelty_tags(_facts(teff_k=5900.0), DATES, selection)["km_dwarf"]
    assert not novelty_tags(_facts(lumclass="GIANT"), DATES, selection)["km_dwarf"]
    assert not novelty_tags(_facts(teff_k=None), DATES, selection)["km_dwarf"]


def test_tess_spoc_in_hawthorn_sectors_means_inside_prior_sample() -> None:
    selection = load_config("selection")
    assert not novelty_tags(_facts(tess_spoc_sectors=[5]), DATES, selection)[
        "outside_prior_samples"
    ]
    assert not novelty_tags(_facts(in_hawthorn=True), DATES, selection)["outside_prior_samples"]


def test_dr3_ids_keep_all_nineteen_digits() -> None:
    # Real Gaia IDs from the pilot; float64 would round both of them.
    # Built as Int64 directly: a plain list with None would itself become float64.
    dr2 = pd.array([5411827812816596992, 4680248784693077504, None], dtype="Int64")
    evaluated = pd.DataFrame({"tic_id": [1, 2, 3], "gaia_dr2_id": dr2})
    matches = pd.DataFrame(
        {
            "dr2_source_id": [5411827812816596992, 4680248784693077504],
            "dr3_source_id": [5411827812816596993, 4680248784693077505],
            "angular_distance": [1.5, 2.5],
            "magnitude_difference": [0.01, 0.02],
            "n_candidates": [1, 2],
        }
    )
    merged = attach_dr3_matches(evaluated, matches).set_index("tic_id")
    assert str(merged["gaia_dr3_id"].dtype) == "Int64"
    assert int(merged.loc[1, "gaia_dr3_id"]) == 5411827812816596993
    assert int(merged.loc[2, "gaia_dr3_id"]) == 4680248784693077505
    assert pd.isna(merged.loc[3, "gaia_dr3_id"])


def test_new_baseline_needs_light_curves_in_both_sectors() -> None:
    selection = load_config("selection")
    # Sectors 1 and 27 are both in the configured Hawthorn set; 60 is outside it.
    dates = SectorDates(
        start={1: date(2019, 1, 1), 27: date(2021, 1, 1), 60: date(2023, 1, 1)},
        stop={1: date(2019, 1, 29), 27: date(2021, 1, 29), 60: date(2023, 1, 29)},
    )
    assert novelty_tags(_facts(lc_sectors=[1, 60]), dates, selection)["new_baseline"]
    assert not novelty_tags(_facts(lc_sectors=[60]), dates, selection)["new_baseline"]
    assert not novelty_tags(_facts(lc_sectors=[1, 27]), dates, selection)["new_baseline"]
