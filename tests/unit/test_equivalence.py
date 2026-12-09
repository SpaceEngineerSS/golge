"""The column-by-column comparison of two platforms' tables, on synthetic tables built here."""

import math

import numpy as np
import pandas as pd

from golge.config import load_config
from golge.validation.equivalence import compare_tables, nested_difference

CFG = {
    "max_z": 0.01,
    "rtol": 1e-6,
    "atol": 1e-9,
    "uncertainty_of": {"t0_btjd": "t0_err_days", "depth": "depth_err"},
}


def _table() -> pd.DataFrame:
    """Return a synthetic TCE-like table of three rows."""
    return pd.DataFrame(
        {
            "tic_id": [1, 1, 2],
            "kind": ["single", "duo", "single"],
            "synthetic": [True, True, True],
            "t0_btjd": [2500.123456, 2600.5, 3000.25],
            "t0_err_days": [0.004, 0.002, 0.010],
            "depth": [0.005, 0.010, np.nan],
            "depth_err": [0.0005, 0.0010, np.nan],
            "snr": [12.5, 30.0, 11.3],
            "aliases": [[1.0, 2.0], [], [3.5]],
            "promotion": [{"rule": "snr", "level": 11.2}, {"rule": "duo", "level": 20.0}, None],
            "run_id": ["a", "a", "a"],
        }
    )


def _verdict(rows: list[dict[str, object]]) -> dict[str, bool]:
    return {str(r["column"]): bool(r["ok"]) for r in rows}


def test_a_table_equals_itself_and_ignores_the_run_columns() -> None:
    ref = _table()
    other = _table().assign(run_id="b")
    rows = compare_tables(ref, other, CFG, ignore=["run_id"])
    assert all(r["ok"] for r in rows)
    assert "run_id" not in _verdict(rows)
    assert all(float(r["largest"]) == 0.0 for r in rows)


def test_a_time_is_compared_in_units_of_its_uncertainty() -> None:
    ref = _table()
    # 0.005 sigma of a 0.004 d error: inside; 0.05 sigma: outside.
    inside = _table()
    inside.loc[0, "t0_btjd"] += 0.005 * 0.004
    outside = _table()
    outside.loc[0, "t0_btjd"] += 0.05 * 0.004
    assert _verdict(compare_tables(ref, inside, CFG))["t0_btjd"]
    rows = compare_tables(ref, outside, CFG)
    assert not _verdict(rows)["t0_btjd"]
    worst = next(r for r in rows if r["column"] == "t0_btjd")
    assert math.isclose(float(worst["largest"]), 0.05, rel_tol=1e-3)
    assert worst["differing"] == 1


def test_other_numbers_use_the_general_tolerance_and_missing_values_must_match() -> None:
    ref = _table()
    near = _table()
    near.loc[1, "snr"] *= 1 + 1e-8
    far = _table()
    far.loc[1, "snr"] *= 1 + 1e-4
    gap = _table()
    gap.loc[0, "depth"] = np.nan
    assert _verdict(compare_tables(ref, near, CFG))["snr"]
    assert not _verdict(compare_tables(ref, far, CFG))["snr"]
    assert not _verdict(compare_tables(ref, gap, CFG))["depth"]


def test_text_integers_and_nested_values() -> None:
    ref = _table()
    kind = _table()
    kind.loc[1, "kind"] = "single"
    alias = _table()
    alias.at[0, "aliases"] = [1.0, 2.0000001]  # noqa: PD008 - a list into one cell
    alias_far = _table()
    alias_far.at[0, "aliases"] = [1.0, 2.1]  # noqa: PD008 - a list into one cell
    shorter = _table()
    shorter.at[0, "aliases"] = [1.0]  # noqa: PD008 - a list into one cell
    assert not _verdict(compare_tables(ref, kind, CFG))["kind"]
    assert _verdict(compare_tables(ref, alias, CFG))["aliases"]
    assert not _verdict(compare_tables(ref, alias_far, CFG))["aliases"]
    assert not _verdict(compare_tables(ref, shorter, CFG))["aliases"]
    assert nested_difference({"a": [1, "x"]}, {"a": [1, "x"]}, 1e-6, 1e-9) == 0.0
    assert nested_difference({"a": 1}, {"b": 1}, 1e-6, 1e-9) == math.inf
    assert nested_difference(None, float("nan"), 1e-6, 1e-9) == 0.0


def test_another_number_of_rows_or_columns_fails_the_table() -> None:
    ref = _table()
    rows = compare_tables(ref, _table().iloc[:2], CFG)
    assert len(rows) == 1
    assert not rows[0]["ok"]
    assert not compare_tables(ref, _table().drop(columns=["snr"]), CFG)[0]["ok"]


def test_the_configured_stars_and_limits_are_usable() -> None:
    cfg = load_config("equivalence")
    assert len(set(cfg["stars"]["tic_ids"])) == 10
    assert set(cfg["compare"]["verdict_tables"]) == {"tces"}
    assert 0 < float(cfg["tolerance"]["max_z"]) < 1
    assert set(cfg["tolerance"]["uncertainty_of"]) >= {"t0_btjd", "period_days", "depth"}
