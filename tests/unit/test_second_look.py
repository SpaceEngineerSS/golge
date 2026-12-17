# ruff: noqa: RUF001 - the Turkish text of the report
"""The second look: its selection, neighbours, order, report and runner.

Every table and light curve here is synthetic.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge.campaign.second_look import (
    REQUIRED,
    conditions,
    funnel,
    neighbours,
    ordered,
    second_look_config,
    select,
    survives,
)
from golge.config import load_config

REPO = Path(__file__).resolve().parents[2]
TRIAGE = {k: dict(v) for k, v in load_config("exploratory")["triage"].items()}
CFG = second_look_config()
NAME = "campaign-981"  # no campaign of the queue has this number


def row(**changes: object) -> dict[str, Any]:
    """Return a triage row that is on the list: removed by the edge rule only, confirmed."""
    base: dict[str, Any] = {
        "tic_id": 1,
        "tce_id": "tic1-single-0",
        "kind": "single",
        "t0_btjd": 2010.0,
        "t0_2_btjd": np.nan,
        "duration_days": 0.2,
        "depth": 0.004,
        "snr": 12.0,
        "tmag": 12.5,
        "set_aside": False,
        "known_object": False,
        "cross_product_state": "covered",
        "cross_product_sigma": 8.0,
        "cross_product_sign": False,
        "flux_background_flag": False,
        "companion_radius_rjup": 0.6,
        "edge_days": 0.3,
        "triage_edge": True,
        "triage_bad_flux": False,
        "triage_repeating": False,
        "triage_stellar_depth": False,
        "triage_same_time": False,
        "triage_same_time_excess": False,
        "same_time_stars": 0,
        "same_time_expected": 0.4,
        "same_time_sigma": -0.6,
        "triage_overshoot": False,
        "triage_adjacent_brightening": False,
        "triage_background_excursion": True,
        "background_excursion_sigma": 9.0,
        "orbit_days_from_start": 0.3,
        "event_basis_state": "basis",
    }
    assert set(REQUIRED) <= set(base)
    return {**base, **changes}


def chosen(*rows: dict[str, Any]) -> pd.DataFrame:
    return select(pd.DataFrame(list(rows)), TRIAGE, CFG)


def test_an_event_removed_by_the_edge_rule_alone_and_confirmed_is_listed() -> None:
    out = chosen(row())
    assert bool(out["second_look"].iloc[0])
    assert out["second_look_group"].iloc[0] == "edge"
    assert out["edge_margin_days"].iloc[0] == pytest.approx(0.2)


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "periodic"},
        {"set_aside": True},
        {"known_object": True},
        {"cross_product_sigma": 4.9},
        {"cross_product_state": "not covered", "cross_product_sigma": np.nan},
        {"companion_radius_rjup": 2.1, "triage_stellar_depth": True},
        {"triage_overshoot": True},
        {"triage_adjacent_brightening": True},
        {"triage_repeating": True},
        {"triage_bad_flux": True},
        {"cross_product_sign": True},
        {"flux_background_flag": True},
        {"triage_edge": False},
    ],
)
def test_each_condition_alone_keeps_an_event_off_the_list(change: dict[str, Any]) -> None:
    assert not bool(chosen(row(**change))["second_look"].iloc[0])


def test_a_survivor_is_not_listed_and_a_rule_not_adopted_does_not_count() -> None:
    survivor = row(triage_edge=False)
    table = pd.DataFrame([survivor, row()])
    assert list(survives(table, TRIAGE)) == [True, False]
    # The background excursion is set on both rows and is not a rule in force.
    assert not TRIAGE["background_excursion"]["adopted"]
    assert list(select(table, TRIAGE, CFG)["second_look"]) == [False, True]


def test_a_star_without_a_tic_radius_is_not_judged_by_depth() -> None:
    assert bool(chosen(row(companion_radius_rjup=np.nan))["second_look"].iloc[0])


def test_the_same_time_excess_rule_is_read_from_its_columns_with_the_levels_in_force() -> None:
    # A table written before min_expected: the stale column says "set" below it.
    stale = row(
        triage_edge=False,
        triage_same_time_excess=True,
        same_time_stars=30,
        same_time_expected=10.0,
        same_time_sigma=6.3,
    )
    crowded = row(
        triage_edge=False,
        triage_same_time_excess=False,
        same_time_stars=131,
        same_time_expected=69.1,
        same_time_sigma=7.4,
    )
    both = row(triage_same_time=True)
    out = chosen(stale, crowded, both)
    assert list(out["second_look"]) == [False, True, True]
    assert list(out["second_look_group"]) == ["", "same time", "edge and same time"]


def test_a_table_read_back_from_csv_selects_the_same(tmp_path: Path) -> None:
    rows = [row(), row(triage_overshoot=True), row(flux_background_flag=None, set_aside=None)]
    path = tmp_path / "triage_tces.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    assert list(select(pd.read_csv(path), TRIAGE, CFG)["second_look"]) == [True, False, True]


def test_the_conditions_are_counted_in_their_written_order() -> None:
    table = pd.DataFrame([row(), row(kind="periodic"), row(cross_product_sigma=1.0)])
    steps = funnel(conditions(table, TRIAGE, CFG))
    assert [s["left"] for s in steps] == [2, 2, 1, 1, 1, 1, 1, 1]
    assert steps[2] == {"condition": "the second product confirms the event", "pass": 2, "left": 1}


def test_neighbours_are_other_stars_in_the_same_ccd_sector_within_the_time() -> None:
    here, there = (18, 1, 4), (18, 1, 3)
    places = [
        ("a", 1, here, 2010.0),
        ("b", 2, here, 2010.7),  # 17 h later on another star: a neighbour
        ("c", 3, here, 2012.0),  # two days later
        ("d", 4, there, 2010.1),  # another CCD
        ("e", 1, here, 2010.2),  # the same star's other TCE
    ]
    found = neighbours(places, 1.0)
    assert found == {"a": [2], "b": [1], "c": [], "d": [], "e": [2]}


def test_the_list_is_ordered_by_neighbour_then_group_then_dimming() -> None:
    table = chosen(
        row(tce_id="lonely-weak", cross_product_sigma=6.0),
        row(tce_id="lonely-strong", cross_product_sigma=30.0),
        row(tce_id="lonely-same-time", triage_edge=False, triage_same_time=True),
        row(tce_id="crowded", cross_product_sigma=99.0),
    )
    table["second_look_neighbours"] = [0, 0, 0, 2]
    assert list(ordered(table)["tce_id"]) == [
        "lonely-strong",
        "lonely-weak",
        "lonely-same-time",
        "crowded",
    ]


def test_the_levels_are_those_of_the_pre_registration() -> None:
    assert CFG["min_second_product_sigma"] == 5.0
    assert CFG["neighbour_days"] == 1.0
    assert CFG["max_figures"] == 40
    assert CFG["min_recovered_share"] == 0.20
    assert CFG["max_events_per_2000_stars"] == 40


def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "p3_second_look", REPO / "scripts" / "p3_second_look.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def campaign(data: Path, rows: list[dict[str, Any]]) -> Path:
    """Write a synthetic campaign: two-product light curves of each star and its triage table."""
    root = data / "campaigns" / NAME
    (root / "lightcurves").mkdir(parents=True)
    (root / "search" / "observed").mkdir(parents=True)
    (root / "LABEL.txt").write_text("synthetic, exploratory", encoding="utf-8")
    time = 2000.0 + np.arange(1200) * (1800.0 / 86400.0)
    for tic in sorted({int(r["tic_id"]) for r in rows}):
        rng = np.random.default_rng(tic)
        parts = [
            pd.DataFrame(
                {
                    "tic_id": tic,
                    "time_btjd": time,
                    "flux_norm": 1.0 + rng.normal(0.0, 1e-3, time.size),
                    "background": 100.0 + rng.normal(0.0, 0.2, time.size),
                    "quality": 0,
                    "sector": 18,
                    "camera": 1,
                    "ccd": 4,
                    "source_product": product,
                }
            )
            for product in ("TESS-SPOC", "QLP")
        ]
        pd.concat(parts, ignore_index=True).to_parquet(
            root / "lightcurves" / f"tic{tic}_points.parquet", index=False
        )
        pd.DataFrame(
            {
                "sector": [18, 18],
                "camera": [1, 1],
                "ccd": [4, 4],
                "source_product": ["TESS-SPOC", "QLP"],
            }
        ).to_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet", index=False)
        (root / "search" / "observed" / f"tic{tic}_summary.json").write_text("{}", encoding="utf-8")
    triage = data / "previews" / NAME / "triage"
    triage.mkdir(parents=True)
    pd.DataFrame(rows).to_csv(triage / "triage_tces.csv", index=False)
    return root


ROWS = [
    row(tic_id=11, tce_id="tic11-single-0", t0_btjd=2010.0, cross_product_sigma=9.0),
    row(tic_id=12, tce_id="tic12-single-0", t0_btjd=2010.7, cross_product_sigma=20.0),
    row(tic_id=13, tce_id="tic13-single-0", t0_btjd=2018.0, cross_product_sigma=7.0),
    row(tic_id=13, tce_id="tic13-single-1", t0_btjd=2021.0, triage_overshoot=True),
]


def test_the_report_lists_the_events_and_says_when_the_figure_cap_was_hit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GOLGE_PREVIEW_TAG", "abc1234")
    campaign(tmp_path, ROWS)
    before = (tmp_path / "previews" / NAME / "triage" / "triage_tces.csv").read_bytes()
    module = script()
    counts = module.second_look(NAME, {**CFG, "max_figures": 2})
    out = tmp_path / "previews" / f"{NAME}@abc1234" / "second_look"
    listed = pd.read_csv(out / "second_look.csv")
    # The star with no neighbour first; then the two neighbours, the stronger dimming first.
    assert list(listed["tic_id"]) == [13, 12, 11]
    assert list(listed["second_look_neighbours"]) == [0, 1, 1]
    assert list(listed["event_ccd_sectors"]) == ["s18-1-4"] * 3
    assert sorted(p.name for p in (out / "figures").iterdir()) == [
        "01_tic13_single.png",
        "02_tic12_single.png",
    ]
    assert counts["listed"] == 3
    assert counts["cap_hit"]
    assert counts["listed_without_a_figure"] == 1
    assert json.loads((out / "second_look.json").read_text(encoding="utf-8"))["cap_hit"]
    text = (out / "second_look.md").read_text(encoding="utf-8")
    assert "Şekil sınırı aşıldı" in text
    assert "1 TCE'nin şekli yok" in text
    # The triage report it read is untouched, and a finished second look is not written over.
    assert (tmp_path / "previews" / NAME / "triage" / "triage_tces.csv").read_bytes() == before
    with pytest.raises(SystemExit, match="finished second look"):
        module.second_look(NAME, CFG)


def test_a_table_without_the_current_columns_is_refused_with_the_command_to_write_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GOLGE_PREVIEW_TAG", "abc1234")
    old = [{k: v for k, v in r.items() if k != "triage_overshoot"} for r in ROWS]
    campaign(tmp_path, old)
    with pytest.raises(SystemExit, match=r"p3_campaign_retriage\.sh 981"):
        script().second_look(NAME, CFG)
    assert not (tmp_path / "previews" / f"{NAME}@abc1234").exists()


def _bash() -> str | None:
    found = shutil.which("bash")
    if found is None:
        return None
    try:
        probe = subprocess.run(  # noqa: S603 - the bash found on the path
            [found, "-c", "echo ok"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return found if probe.stdout.strip() == "ok" else None


BASH = _bash()


@pytest.mark.skipif(BASH is None, reason="no usable bash")
def test_the_runner_goes_on_after_a_failed_campaign_and_ends_with_a_plain_last_line(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    campaign(data, ROWS)
    environment = {
        **os.environ,
        "GOLGE_DATA_DIR": data.as_posix(),
        "GOLGE_ENV_FILE": (tmp_path / "no-such-file").as_posix(),
        "GOLGE_VENV": Path(sys.prefix).as_posix(),
    }
    assert BASH is not None
    result = subprocess.run(  # noqa: S603 - the script under test
        [BASH, (REPO / "scripts" / "p3_second_look.sh").as_posix(), "980-981"],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
        env=environment,
    )
    lines = result.stdout.strip().splitlines()
    assert result.returncode == 1, result.stdout + result.stderr
    assert any("campaign-980: NOT WRITTEN" in line and "going on" in line for line in lines)
    assert any("campaign-981: second look written" in line for line in lines)
    assert "### SECOND LOOK FINISHED" in lines[-1]
    assert "Written: campaigns 981. Not written: campaigns 980." in lines[-1]
    assert lines[-1].endswith("Nothing is running any more: the server can be stopped.")
    assert not (data / "campaigns" / "campaign-980").exists()
    written = list((data / "previews").glob(f"{NAME}@*/second_look/second_look.json"))
    assert len(written) == 1
    log = (data / "runs" / "p3_second_look.log").read_text(encoding="utf-8").splitlines()
    assert log[-1] == lines[-1]
