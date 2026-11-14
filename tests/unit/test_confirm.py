"""ADR 0005 confirmatory test: sampling, retention gate and acceptance, on tables made up here.

Retention tables here are synthetic (labelled), as the injections they stand for.
"""

import numpy as np
import pandas as pd
import pytest

from golge.campaign import runner
from golge.campaign.runner import NIGHT_MODE_ENV, WORKER_PEAK_ENV, worker_plan
from golge.config import load_config
from golge.cotrend.confirm import (
    draw_test_stars,
    duo_gate,
    eligible_test_rows,
    fields_markdown,
    paired_losses,
    retention_gate,
    retention_verdict,
    selection_table,
    single_gate,
    split_roles,
    verdict,
)

YEAR_OF = {61: 2023, 62: 2023, 87: 2025, 88: 2025}
CFG = {**load_config("cotrend")["confirm"], "lookup_factor": 1.0}


def _candidates() -> pd.DataFrame:
    rows = [
        {
            "tic_id": tic,
            "ra_deg": float(tic),
            "dec_deg": -60.0,
            "sector": sector,
            "obsid": f"o{tic}-{sector}",
            "field": "south_cvz",
        }
        for tic in range(1, 41)
        for sector in ((61, 87) if tic <= 30 else (61, 62))
    ]
    return pd.DataFrame(rows)


def test_eligible_test_stars_need_two_years_and_are_not_excluded() -> None:
    listed = {"south_cvz": [(61, 4, 2), (62, 4, 2), (87, 4, 2)]}
    rows = eligible_test_rows(_candidates(), listed, YEAR_OF, {3, 4}, 2)
    stars = set(rows["tic_id"])
    assert stars == set(range(1, 31)) - {3, 4}
    assert set(rows["sector"]) == {61, 87}


def _lookup(rows: pd.DataFrame) -> pd.DataFrame:
    # Stars 1-10 are faint (Tmag 12.5), 11-30 bright (Tmag 11); every 5th star
    # lies on another CCD in Sector 87, so it has only one year on the listed CCD.
    ccd = [
        3 if (t % 5 == 0 and s == 87) else 2
        for t, s in zip(rows["tic_id"], rows["sector"], strict=True)
    ]
    return pd.DataFrame(
        {
            "tic_id": rows["tic_id"].to_numpy(),
            "sector": rows["sector"].to_numpy(),
            "camera": 4,
            "ccd": ccd,
            "tmag": np.where(rows["tic_id"].to_numpy() <= 10, 12.5, 11.0),
        }
    )


def test_test_stars_fill_each_tmag_bin_with_two_year_stars_only() -> None:
    listed = {"south_cvz": [(61, 4, 2), (87, 4, 2)]}
    eligible = eligible_test_rows(_candidates(), listed, YEAR_OF, set(), 2)
    field = {"name": "south_cvz", "index": 0, "ccd_sectors": listed["south_cvz"], "n": 8}
    drawn = draw_test_stars(eligible, field, _lookup, YEAR_OF, CFG)
    stars = drawn.groupby("tic_id")["tmag_bin"].first()
    assert (stars == 0).sum() == 4
    assert (stars == 1).sum() == 4
    assert not any(t % 5 == 0 for t in stars.index)
    assert drawn.groupby("tic_id")["sector"].nunique().min() == 2
    again = draw_test_stars(eligible, field, _lookup, YEAR_OF, CFG)
    pd.testing.assert_frame_equal(drawn, again)


def test_a_short_field_takes_every_eligible_star() -> None:
    listed = {"south_cvz": [(61, 4, 2), (87, 4, 2)]}
    eligible = eligible_test_rows(_candidates(), listed, YEAR_OF, set(), 2)
    field = {"name": "south_cvz", "index": 0, "ccd_sectors": listed["south_cvz"], "n": 40}
    drawn = draw_test_stars(eligible, field, _lookup, YEAR_OF, CFG)
    assert drawn["tic_id"].nunique() == 24  # 30 two-year stars, 6 of them on another CCD


def selection_table_lists_only_the_listed_placements() -> None:
    listed = {"south_cvz": [(61, 4, 2), (87, 4, 2)]}
    eligible = eligible_test_rows(_candidates(), listed, YEAR_OF, set(), 2)
    field = {"name": "south_cvz", "index": 0, "ccd_sectors": listed["south_cvz"], "n": 4}
    selection = selection_table(
        draw_test_stars(eligible, field, _lookup, YEAR_OF, CFG), _candidates()
    )
    assert len(selection) == 4
    for row in selection.to_dict("records"):
        assert row["observed_sectors"] == [61, 87]
        assert row["observed_ccds"] == [[61, 4, 2], [87, 4, 2]]
        assert row["group"] == "south_cvz"


def test_split_roles_draws_the_retention_stars_per_ccd_sector() -> None:
    chosen = pd.DataFrame(
        {"tic_id": range(20), "sector": [61] * 12 + [87] * 8, "camera": 4, "ccd": 2}
    )
    roles = split_roles(chosen, 5, 1)
    counts = roles.groupby(["sector", "role"]).size()
    assert counts[(61, "retention")] == 5
    assert counts[(87, "retention")] == 5
    assert counts[(61, "basis")] == 7
    assert counts[(87, "basis")] == 3
    pd.testing.assert_frame_equal(roles, split_roles(chosen, 5, 1))


def _retention(losses: dict[float, list[float]]) -> pd.DataFrame:
    rows = []
    for hours, values in losses.items():
        for loss in values:
            rows += [
                {"arm": "none", "duration_hours": hours, "retained": 1.0, "synthetic": True},
                {
                    "arm": "unmasked",
                    "duration_hours": hours,
                    "retained": 1.0 - loss,
                    "synthetic": True,
                },
                {"arm": "masked", "duration_hours": hours, "retained": 1.0, "synthetic": True},
            ]
    return pd.DataFrame(rows)


def test_retention_is_judged_per_ccd_sector_on_the_median_paired_loss() -> None:
    ok = retention_verdict(
        paired_losses(_retention({2.0: [0.0, 0.01, 0.02], 40.0: [0.04, 0.049, 0.3]})), 0.05
    )
    assert ok["passed"]
    assert ok["median_loss"]["40"] == pytest.approx(0.049)
    bad = retention_verdict(paired_losses(_retention({40.0: [0.06, 0.07, 0.0]})), 0.05)
    assert not bad["passed"]
    empty = retention_verdict(paired_losses(_retention({})), 0.05)
    assert not empty["passed"]
    assert not empty["measurable"]


def _report(rows: list[tuple[bool, bool, bool]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "sector": 60 + i,
                "camera": 4,
                "ccd": 2,
                "enough_stars": e,
                "retention_measurable": m,
                "retention_passed": p,
            }
            for i, (e, m, p) in enumerate(rows)
        ]
    )


def test_not_measurable_ccd_sectors_count_on_neither_side_of_the_failure_limit() -> None:
    cfg = load_config("cotrend")["confirm"]
    # 3 measured (1 failed, a third) and 3 not measurable: passes.
    rows = [(True, True, True)] * 2 + [(True, True, False)] + [(True, False, False)] * 3
    gate = retention_gate(_report(rows), cfg)
    assert gate["tested"] == 3
    assert gate["failed_fraction"] == pytest.approx(1 / 3)
    assert gate["passed"]
    assert not gate["inconclusive"]
    assert len(gate["not_measurable"]) == 3
    # Two of three measured failing: fails.
    rows = [(True, True, True)] + [(True, True, False)] * 2
    assert not retention_gate(_report(rows), cfg)["passed"]


def test_more_than_half_not_measurable_is_inconclusive() -> None:
    cfg = load_config("cotrend")["confirm"]
    rows = [(True, True, True)] * 3 + [(True, False, False)] * 4
    gate = retention_gate(_report(rows), cfg)
    assert gate["inconclusive"]
    assert not gate["passed"]


def test_paired_losses_refuse_rows_out_of_order() -> None:
    table = _retention({2.0: [0.0]}).iloc[[1, 0, 2]]
    with pytest.raises(ValueError, match="triples"):
        paired_losses(table)


def _rate(rate: float, lo: float, hi: float) -> dict[str, float]:
    return {"rate": rate, "boot_lo": lo, "boot_hi": hi}


def test_single_gate_needs_non_overlapping_intervals() -> None:
    off = _rate(3.0, 1.3, 5.4)
    assert single_gate(off, _rate(0.2, 0.0, 0.4), 0.01) == "pass"
    assert single_gate(off, _rate(1.0, 0.3, 1.5), 0.01) == "fail"


def test_a_stratum_with_nothing_to_remove_is_inconclusive() -> None:
    assert single_gate(_rate(0.5, 0.0, 1.2), _rate(0.4, 0.0, 1.0), 0.01) == "inconclusive"
    assert single_gate(_rate(0.008, 0.002, 0.02), _rate(0.1, 0.05, 0.2), 0.01) == "inconclusive"


def test_duo_gate_is_not_significantly_worse() -> None:
    assert duo_gate(_rate(0.0, 0.0, 0.0), _rate(0.0, 0.0, 0.0))
    assert duo_gate(_rate(0.3, 0.01, 0.6), _rate(0.5, 0.1, 0.9))
    assert not duo_gate(_rate(0.3, 0.01, 0.6), _rate(0.7, 0.2, 1.1))
    assert not duo_gate(_rate(0.0, 0.0, 0.0), _rate(0.01, 0.0, 0.03))


@pytest.mark.parametrize(
    ("retention_ok", "singles", "duos", "expected"),
    [
        (True, {"all": "pass", "outside": "pass"}, {12.0: True, 20.0: True}, "pass"),
        (True, {"all": "pass", "outside": "inconclusive"}, {12.0: True, 20.0: True}, "pass"),
        (
            True,
            {"all": "inconclusive", "outside": "inconclusive"},
            {12.0: True, 20.0: True},
            "inconclusive",
        ),
        (True, {"all": "pass", "outside": "fail"}, {12.0: True, 20.0: True}, "fail"),
        (True, {"all": "pass", "outside": "pass"}, {12.0: False, 20.0: True}, "fail"),
        (False, {"all": "pass", "outside": "pass"}, {12.0: True, 20.0: True}, "fail"),
        (
            True,
            {"all": "inconclusive", "outside": "inconclusive"},
            {12.0: False, 20.0: True},
            "fail",
        ),
    ],
)
def test_verdict_follows_the_preregistered_rules(
    retention_ok: bool,  # noqa: FBT001
    singles: dict[str, str],
    duos: dict[float, bool],
    expected: str,
) -> None:
    assert verdict(retention_ok=retention_ok, singles=singles, duos=duos) == expected


def test_six_workers_only_with_a_measured_peak_that_fits(monkeypatch: pytest.MonkeyPatch) -> None:
    night = {
        "enabled": False,
        "workers": 4,
        "max_workers": 6,
        "start_min_free_gb": 8.0,
        "floor_free_gb": 3.0,
    }
    cfg = {"workers": 2, "night_mode": night}
    monkeypatch.setenv(NIGHT_MODE_ENV, "1")
    monkeypatch.setattr(runner, "free_memory_gb", lambda: 12.0)
    monkeypatch.delenv(WORKER_PEAK_ENV, raising=False)
    assert worker_plan(cfg).workers == 4
    monkeypatch.setenv(WORKER_PEAK_ENV, "1.5")
    assert worker_plan(cfg).workers == 6
    monkeypatch.setenv(WORKER_PEAK_ENV, "1.6")
    assert worker_plan(cfg).workers == 4
    monkeypatch.delenv(NIGHT_MODE_ENV)
    assert worker_plan(cfg).workers == 2
    assert load_config("runtime")["campaign"]["night_mode"]["max_workers"] == 6


def test_fields_markdown_lists_every_field_and_marks_reused_ccd_sectors() -> None:
    report = {
        "queried_utc": "2026-11-14T01:00:00+00:00",
        "n_ccd_sectors": 3,
        "fields": [
            {
                "name": "south_cvz",
                "ra_deg": 90.0,
                "dec_deg": -66.6,
                "ccd_sectors": [[61, 4, 2], [88, 4, 2]],
                "tiers": {"61-4-2": {"pilot": True, "stage1_or_b": True}},
                "qlp_stars": {"61-4-2": 1000},
            },
            {"name": "field1", "ra_deg": 10.0, "dec_deg": 20.0, "ccd_sectors": [[5, 1, 1]]},
        ],
        "draws": [{"draw": 0, "rejected": "not observed in both eras"}, {"draw": 1}],
    }
    text = fields_markdown(report, "ab" * 32)
    assert "61-4-2 (pilot) (stage 1/B)" in text
    assert "88-4-2" in text
    assert "| field1 | 10.0000, 20.0000 | 5-1-1 |" in text
    assert "1 not observed in both eras" in text
    assert "ab" * 32 in text
