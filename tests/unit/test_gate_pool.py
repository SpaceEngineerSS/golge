"""Gate pool construction (P3.1) from tables and checks made up here; no MAST query."""

import pandas as pd
import pytest

from golge.config import load_config
from golge.validation import pool

CFG = load_config("validation")
PRIORITY = ["TESS-SPOC", "QLP", "TGLC"]


def test_the_stitched_product_counts_sectors_in_priority_order() -> None:
    assert pool.stitched_product({"QLP": [1, 2, 3], "TESS-SPOC": [1]}, PRIORITY) == "QLP"
    assert pool.stitched_product({"QLP": [1, 2], "TESS-SPOC": [1, 2, 3]}, PRIORITY) == "TESS-SPOC"
    assert pool.stitched_product({}, PRIORITY) == "none"


def test_windows_group_sectors_into_seasons() -> None:
    spans = {1: (0.0, 27.0), 2: (28.0, 55.0), 30: (750.0, 777.0)}
    found, season_of = pool.windows([[1, 1, 1], [2, 1, 1], [30, 2, 2], [99, 1, 1]], spans, 60.0)
    assert found == [(0.0, 27.0), (28.0, 55.0), (750.0, 777.0)]
    assert season_of == {0.0: 0, 28.0: 0, 750.0: 1}


def _checks() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "tic_id": 1,
                "ffi_only": True,
                "observed_ccds": [[1, 1, 1], [30, 2, 2]],
                "product": "QLP",
            },
            {"tic_id": 2, "ffi_only": False, "observed_ccds": [[1, 1, 1]], "product": "QLP"},
            {"tic_id": 3, "ffi_only": True, "observed_ccds": [[2, 1, 1]], "product": "none"},
            {"tic_id": 6, "ffi_only": True, "observed_ccds": [[1, 1, 1]], "product": "TGLC"},
        ]
    )


def test_the_pool_takes_ffi_only_and_products_from_the_checks_and_marks_duo_cases() -> None:
    confirmed = pd.DataFrame(
        {
            "tic_id": [1, 2, 3],
            "period_days": [750.0, 40.0, 60.0],
            "t0_btjd": [10.0, 5.0, 5.0],
            "tmag": [12.0, 12.0, 12.0],
            "ffi_only": [False, True, True],
            "product": "unknown",
        }
    )
    tois = pd.DataFrame(
        {
            "tic_id": [6],
            "disposition": ["PC"],
            "period_days": [30.0],
            "tmag": [14.0],
            "ffi_only": [False],
            "product": "unknown",
        }
    )
    spans = {1: (0.0, 27.0), 2: (28.0, 55.0), 30: (750.0, 777.0)}
    campaign_rule = {**CFG, "pool": {**CFG["pool"], "ffi_only_required": True}}
    built = pool.build_pool((confirmed, tois), _checks(), set(), campaign_rule, spans)
    by = built.set_index("tic_id")
    # 2: not FFI-only per the checks; 3: no light-curve product.
    assert sorted(by.index) == [1, 6]
    gate = pool.build_pool((confirmed, tois), _checks(), set(), CFG, spans)
    assert sorted(gate["tic_id"]) == [1, 2, 6]  # the gate keeps 2, which had 2-min data
    assert by.loc[1, "component"] == "a"
    assert bool(by.loc[1, "duo_case"])  # transits at 10 and 760 d: two, in two seasons
    assert by.loc[6, "component"] == "c"
    assert not bool(by.loc[6, "duo_case"])
    assert by.loc[1, "observed_sectors"] == [1, 30]


def test_exofop_positions_convert_sexagesimal_hours() -> None:
    got = pool.exofop_positions(
        pd.DataFrame({"TIC ID": [5], "RA": ["06:00:00"], "Dec": ["-66:33:36"]})
    )
    assert got.loc[0, "ra_deg"] == pytest.approx(90.0)
    assert got.loc[0, "dec_deg"] == pytest.approx(-66.56)
