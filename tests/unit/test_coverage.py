from datetime import date

import pandas as pd
import pytest

from golge.campaign.coverage import (
    add_tglc_target_lists,
    coverage_by_bin,
    coverage_by_sector,
    default_columns,
    multi_year_pairs,
)
from golge.campaign.select import SectorDates

EDGES = [10.0, 12.0, 16.0]


def _selected() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": [1, 2, 3],
            "tmag_bin": [0, 0, 1],
            "observed_sectors": [[1, 30], [1, 30], [20]],
            "sectors_qlp": [[1, 30], [], []],
            "sectors_tess_spoc": [[1], [], []],
            "sectors_tglc": [[], [1], []],
        }
    )


def test_fraction_and_medians_per_bin() -> None:
    table = coverage_by_bin(_selected(), EDGES, default_columns()).set_index(
        ["product", "tmag_bin"]
    )
    qlp_bright = table.loc[("QLP", "[10, 12)")]
    assert qlp_bright["n_stars"] == 2
    assert qlp_bright["fraction_with_lc"] == pytest.approx(0.5)
    assert qlp_bright["median_sectors_per_star"] == pytest.approx(1.0)
    assert qlp_bright["median_sectors_if_any"] == pytest.approx(2.0)
    assert table.loc[("QLP", "[12, 16]"), "fraction_with_lc"] == 0.0


def test_sector_fractions_use_observed_stars() -> None:
    table = coverage_by_sector(_selected(), EDGES, default_columns())
    row = table[(table["product"] == "QLP") & (table["sector"] == 30)].iloc[0]
    assert row["n_observed"] == 2
    assert row["n_with_lc"] == 1


def test_target_lists_extend_tglc() -> None:
    lists = pd.DataFrame(
        {"tic_id": [1, 2, 3], "sector": [30, 30, 20], "listed": [True, False, True]}
    )
    merged = add_tglc_target_lists(_selected(), lists)
    assert merged["sectors_tglc_all"].tolist() == [[30], [1], [20]]


def test_multi_year_pairs_need_two_sectors_a_year_apart() -> None:
    dates = SectorDates(
        start={1: date(2018, 7, 25), 20: date(2019, 12, 24), 30: date(2020, 9, 22)},
        stop={1: date(2018, 8, 22), 20: date(2020, 1, 21), 30: date(2020, 10, 21)},
    )
    table = multi_year_pairs(_selected(), EDGES, default_columns(), dates, 365.25)
    table = table.set_index(["product", "tmag_bin"])
    assert table.loc[("QLP", "[10, 12)"), "n_multi_year_pair"] == 1
    assert table.loc[("TGLC", "[10, 12)"), "n_multi_year_pair"] == 0
