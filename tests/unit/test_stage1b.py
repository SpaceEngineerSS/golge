"""Extended minimum-N study (ADR 0004, B), on tables and light curves built here."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from golge.campaign import runner
from golge.campaign.runner import NIGHT_MODE_ENV, worker_plan
from golge.config import load_config
from golge.cotrend.basis import residual_matrix
from golge.cotrend.sample import extend_sample, placed_candidates, thin
from golge.cotrend.stage2 import extended_outcome, ladder_shape
from golge.cotrend.study import ladder, study_config

RNG = np.random.default_rng(5)
TIME = np.arange(0, 13, 1800 / 86400)


def _matrix(n: int) -> np.ndarray:
    trend = 2e-3 * np.sin(2 * np.pi * TIME / 3.1)
    flux = 1 + RNG.normal(0, 1, (n, 1)) * trend + RNG.normal(0, 1e-3, (n, TIME.size))
    return residual_matrix(list(flux))


@pytest.mark.parametrize(("n_build", "rungs"), [(30, {5, 10, 20}), (27, {5, 10})])
def test_ladder_uses_only_rungs_up_to_two_thirds_of_the_build(
    n_build: int, rungs: set[int]
) -> None:
    cfg = {**load_config("cotrend")["study"], "ladder": [5, 10, 20], "draws": 2, "pairs": 20}
    steps = ladder(TIME, _matrix(n_build), _matrix(12), ("pca", 1), cfg)
    assert set(steps["n_stars"]) == rungs | {n_build}


def test_stage1_rungs_are_unchanged_and_b_reaches_320_with_540_stars() -> None:
    one, b = study_config("1"), study_config("b")
    top_one = float(one["max_rung_fraction"]) * (300 - int(one["held_out"]))
    assert max(one["ladder"]) <= top_one
    cap = int(load_config("cotrend")["stage1b"]["cap_per_ccd_sector"])
    assert max(b["ladder"]) <= float(b["max_rung_fraction"]) * (cap - int(b["held_out"]))
    assert b["beta_tolerance"] == one["beta_tolerance"]
    assert b["correlation_tolerance"] == one["correlation_tolerance"]
    with pytest.raises(ValueError, match="stage"):
        study_config("c")


def test_extended_thinning_contains_the_stage1_thinning() -> None:
    candidates = pd.DataFrame({"tic_id": np.arange(5000), "sector": 1})
    small, large = thin(candidates, 500, {3, 4}, 7), thin(candidates, 1000, {3, 4}, 7)
    assert set(small["tic_id"]) <= set(large["tic_id"])
    assert len(set(large["tic_id"])) == 1000


def _current() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": [1, 2, 3, 10],
            "sector": [60, 60, 60, 61],
            "camera": [4, 4, 4, 4],
            "ccd": [2, 2, 2, 2],
            "obsid": ["a", "b", "c", "d"],
            "path": ["p1", "p2", "p3", "p4"],
        }
    )


def test_extend_sample_keeps_stage1_and_adds_placed_stars_of_the_same_ccd_sector() -> None:
    candidates = pd.DataFrame(
        {
            "tic_id": [1, 4, 5, 6, 7, 8, 11],
            "sector": [60, 60, 60, 60, 60, 60, 61],
            "obsid": ["a", "e", "f", "g", "h", "i", "j"],
        }
    )
    placements = pd.DataFrame(
        {
            "tic_id": [1, 4, 5, 6, 7, 8, 11],
            "sector": [60, 60, 60, 60, 60, 60, 61],
            "camera": [4, 4, 4, 4, 3, -1, 4],
            "ccd": [2, 2, 2, 2, 2, -1, 2],
        }
    )
    placed = placed_candidates(candidates, placements)
    assert 8 not in set(placed["tic_id"])
    out = extend_sample(_current(), placed, 5, 1)
    assert "path" not in out
    s60 = out[out["sector"] == 60]
    assert {1, 2, 3} <= set(s60["tic_id"])
    assert len(s60) == 5
    assert set(s60["tic_id"]) <= {1, 2, 3, 4, 5, 6}  # 7 is on camera 3, 8 has no light curve
    assert sorted(out[out["sector"] == 61]["tic_id"]) == [10, 11]
    assert not out.duplicated(["tic_id", "sector"]).any()
    pd.testing.assert_frame_equal(out, extend_sample(_current(), placed, 5, 1))


def _steps(betas: dict[int, float], corr_top: float) -> pd.DataFrame:
    rows = [{"n_stars": 480, "draw": -1, "held_out_correlation": 0.10, "held_out_beta": 1.90}]
    for n, b in betas.items():
        corr = corr_top if n == max(betas) else 0.2
        rows += [
            {"n_stars": n, "draw": d, "held_out_correlation": corr, "held_out_beta": b}
            for d in range(3)
        ]
    return pd.DataFrame(rows)


def test_ladder_shape_reads_flat_beta_and_the_correlation_at_the_top() -> None:
    cfg = load_config("cotrend")["study"]
    flat = ladder_shape(_steps({80: 2.10, 160: 2.08, 320: 2.05}, 0.11), cfg, 80)
    assert flat["beta_flat"] is True
    assert flat["correlation_ok"] is True
    assert flat["largest_rung"] == 320
    falling = ladder_shape(_steps({80: 2.40, 160: 2.20, 320: 2.05}, 0.11), cfg, 80)
    assert falling["beta_flat"] is False
    assert ladder_shape(_steps({160: 2.1, 320: 2.0}, 0.11), cfg, 80)["beta_flat"] is None
    assert ladder_shape(_steps({80: 2.1, 320: 2.0}, 0.15), cfg, 80)["correlation_ok"] is False


def _report(*, accepted: bool, retention_ok: bool, minimum_ok: bool) -> dict[str, object]:
    return {
        "accepted": accepted,
        "retention_ok": retention_ok,
        "minimum_stars_ok": minimum_ok,
        "minimum_stars_per_ccd_sector": {"60-4-2": None, "61-4-2": 160},
    }


@pytest.mark.parametrize(
    ("betas", "corr", "flags", "outcome"),
    [
        ({80: 2.1, 320: 2.05}, 0.11, (True, True, True), 1),
        ({80: 2.1, 320: 2.05}, 0.11, (False, True, False), 2),
        ({80: 2.4, 320: 2.05}, 0.11, (False, True, False), 3),
        ({80: 2.1, 320: 2.05}, 0.15, (False, True, False), 3),
        ({80: 2.1, 320: 2.05}, 0.11, (False, False, False), 3),
    ],
)
def test_extended_outcome_follows_the_preregistered_rules(
    tmp_path: Path,
    betas: dict[int, float],
    corr: float,
    flags: tuple[bool, bool, bool],
    outcome: int,
) -> None:
    _steps(betas, corr).to_parquet(tmp_path / "ccd6042_ladder.parquet")
    accepted, retention_ok, minimum_ok = flags
    cfg = load_config("cotrend")
    result = extended_outcome(
        _report(accepted=accepted, retention_ok=retention_ok, minimum_ok=minimum_ok),
        tmp_path,
        cfg["study"],
        cfg["stage1b"],
    )
    assert result["outcome"] == outcome
    assert (result["adopt_min_stars"] is not None) == (outcome == 2)


def test_night_mode_from_the_environment_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "free_memory_gb", lambda: 10.0)
    night = {"enabled": False, "workers": 4, "start_min_free_gb": 8.0, "floor_free_gb": 3.0}
    monkeypatch.delenv(NIGHT_MODE_ENV, raising=False)
    assert worker_plan({"workers": 2, "night_mode": night}) == (2, None)
    monkeypatch.setenv(NIGHT_MODE_ENV, "1")
    assert worker_plan({"workers": 2, "night_mode": night}) == (4, (2, 3.0))
    monkeypatch.setenv(NIGHT_MODE_ENV, "0")
    assert worker_plan({"workers": 2, "night_mode": night}) == (2, None)
    assert load_config("runtime")["campaign"]["night_mode"]["enabled"] is False
