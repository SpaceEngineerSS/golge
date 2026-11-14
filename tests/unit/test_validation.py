"""Gate sample, injection-recovery and gate statistics (P3.1-P3.3), on tables made up here.

Every object, light curve and injection here is synthetic; no real gate
sample is selected or frozen.
"""

import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.validation import gate, injection, sample

CFG = load_config("validation")
LD = (0.42, 0.21)


def _confirmed() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": [1, 2, 3, 4, 5],
            "name": ["a b", "c b", "d b", "e b", "f b"],
            "period_days": [30.0, 15.0, 45.0, 400.0, 60.0],
            "tmag": [12.0, 12.0, 17.0, 14.0, 11.0],
            "ffi_only": [True, True, True, True, False],
            "product": ["QLP", "QLP", "TGLC", "TGLC", "QLP"],
        }
    )


def _tois() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": [1, 6, 7, 8, 9],
            "toi": [100.01, 101.01, 102.01, 103.01, 104.01],
            "disposition": ["CP", "KP", "PC", "FP", "CP"],
            "period_days": [30.0, 50.0, 25.0, 70.0, 80.0],
            "tmag": [12.0, 13.0, 15.0, 12.0, 12.0],
            "ffi_only": [True, True, True, True, True],
            "product": ["QLP", "QLP", "TGLC", "QLP", "QLP"],
        }
    )


def test_components_keep_the_niche_and_drop_development_hosts() -> None:
    pool = sample.components(_confirmed(), _tois(), exclude={9}, cfg=CFG["pool"])
    by = dict(zip(pool["tic_id"], pool["component"], strict=True))
    # 2: P < 20 d; 3: Tmag > 16; 5: not FFI-only; 8: false positive; 9: development host.
    assert by == {1: "a", 4: "a", 6: "b", 7: "c"}


def test_duo_cases_need_exactly_two_transits_in_different_seasons() -> None:
    windows = [(0.0, 27.0), (365.0, 392.0), (730.0, 757.0)]
    season = {0.0: 0, 365.0: 1, 730.0: 2}
    two = {"t0_btjd": 10.0, "period_days": 365.0 * 2}
    assert sample.duo_case(two, windows, season)
    three = {"t0_btjd": 10.0, "period_days": 365.0}
    assert not sample.duo_case(three, windows, season)
    same_season = {"t0_btjd": 5.0, "period_days": 20.0}
    assert sample.predicted_transits(5.0, 20.0, [(0.0, 27.0)]) == [5.0, 25.0]
    assert not sample.duo_case(same_season, [(0.0, 27.0)], {0.0: 0})


def test_expected_snr_scales_with_depth_and_root_points() -> None:
    one = sample.expected_snr(0.001, 2.0, 0.001, 200.0)
    assert one == pytest.approx(6.0)
    assert sample.expected_snr(0.002, 8.0, 0.001, 200.0) == pytest.approx(4 * one)


def _pool(n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "tic_id": np.arange(n),
            "component": rng.choice(["a", "b", "c"], n),
            "tmag": rng.uniform(10, 16, n),
            "product": rng.choice(["QLP", "TGLC"], n),
            "period_days": rng.uniform(20, 500, n),
        }
    )


def test_folds_are_disjoint_balanced_and_independent_of_row_order() -> None:
    pool = _pool()
    assigned = sample.folds(pool, CFG["folds"])
    assert set(assigned) == {0, 1, 2}
    counts = assigned.value_counts()
    assert counts.max() - counts.min() <= 8  # dealt per stratum
    shuffled = pool.sample(frac=1.0, random_state=3)
    again = sample.folds(shuffled, CFG["folds"])
    assert (again.sort_index() == assigned.sort_index()).all()


def test_freeze_refuses_while_provisional_and_hashes_each_fold() -> None:
    assert CFG["provisional"] is True
    with pytest.raises(sample.NotFrozenError):
        sample.freeze(_pool(), CFG)
    frozen = sample.freeze(_pool(), {**CFG, "provisional": False})
    assert sorted(frozen["folds"]) == [0, 1, 2]
    assert sum(len(f["rows"]) for f in frozen["folds"].values()) == 120
    rows = frozen["folds"][0]["rows"]
    assert sample.fold_hash(rows) == frozen["folds"][0]["sha256"]
    assert sample.fold_hash(rows.iloc[::-1]) == frozen["folds"][0]["sha256"]
    changed = rows.copy()
    changed.loc[changed.index[0], "period_days"] += 1.0
    assert sample.fold_hash(changed) != frozen["folds"][0]["sha256"]


def _lc() -> StarLightCurve:
    time = 2000.0 + np.concatenate([np.arange(0, 27, 0.0208), np.arange(730, 757, 0.0208)])
    n = time.size
    return StarLightCurve(
        tic_id=7,
        time=time,
        flux=np.ones(n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.where(time < 2500, 10, 37),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 1800.0),
        photometry={"QLP": "test"},
        synthetic=False,
    )


def test_grids_follow_the_data_and_injections_are_labelled_synthetic() -> None:
    lc = _lc()
    rng = np.random.default_rng(2)
    cfg = {**CFG["injection"], "periodic_per_star": 5, "duo_per_star": 5}
    grid = injection.draw_grid(injection.Star(7, lc.time, 1.4, LD), cfg, rng)
    assert sum(g.mode == "periodic" for g in grid) == 5
    assert sum(g.mode == "duo" for g in grid) == 5
    assert all(len(g.epochs) == 2 for g in grid if g.mode == "duo")
    assert all(len(g.epochs) >= 3 for g in grid if g.mode == "periodic")
    assert all(g.synthetic for g in grid)
    assert all(20.0 <= g.period_days <= 1000.0 for g in grid)
    injected = injection.inject(lc, grid[:1])
    assert injected.synthetic
    assert np.nanmin(injected.flux) < 1.0
    assert not lc.synthetic


def test_single_runs_keep_their_events_apart() -> None:
    lc = _lc()
    cfg = {**CFG["injection"], "single_runs_per_star": 2, "single_events_per_run": 4}
    runs = injection.single_runs(
        injection.Star(7, lc.time, 1.4, LD), cfg, 3.0, np.random.default_rng(4)
    )
    assert len(runs) == 2
    for run in runs:
        times = sorted(i.t0_btjd for i in run)
        assert len(times) == 4
        assert np.all(np.diff(times) > 3.0)


def test_duration_follows_density_and_impact() -> None:
    sun = injection.duration_days(365.25, 0.01, 0.0, 1.41)
    assert sun == pytest.approx(0.54, rel=0.05)  # an Earth-Sun transit lasts about 13 h
    assert injection.duration_days(365.25, 0.01, 0.9, 1.41) < sun
    assert np.isnan(injection.duration_days(365.25, 0.01, 1.2, 1.41))


def test_recovery_matches_events_and_periods_within_tolerance() -> None:
    inj = injection.Injection(7, "duo", 730.0, 2010.0, 0.05, 0.2, 0.3, (2010.0, 2740.0), *LD)
    hit = pd.DataFrame([{"kind": "single", "t0_btjd": 2010.1, "t0_2_btjd": None}])
    miss = pd.DataFrame([{"kind": "single", "t0_btjd": 2011.0, "t0_2_btjd": None}])
    assert injection.recovered(inj, hit, 0.5)
    assert not injection.recovered(inj, miss, 0.5)
    periodic = injection.Injection(
        7, "periodic", 25.0, 2005.0, 0.05, 0.2, 0.2, (2005.0, 2730.0), *LD
    )
    found = pd.DataFrame([{"kind": "periodic", "t0_btjd": 2030.0, "period_days": 25.0}])
    assert injection.recovered(periodic, found, 0.5)


def test_completeness_reports_clopper_pearson_intervals() -> None:
    results = pd.DataFrame(
        {"mode": ["duo"] * 10 + ["single"] * 4, "recovered": [True] * 8 + [False] * 2 + [True] * 4}
    )
    table = injection.completeness(results, ["mode"])
    duo = table[table["mode"] == "duo"].iloc[0]
    assert duo["fraction"] == pytest.approx(0.8)
    assert duo["lo"] < 0.8 < duo["hi"]
    single = table[table["mode"] == "single"].iloc[0]
    assert single["hi"] == 1.0
    assert table["synthetic"].all()


def test_coverage_accepts_calibrated_z_and_rejects_underestimated_errors() -> None:
    rng = np.random.default_rng(5)
    good = pd.Series(rng.normal(0, 1, 400))
    assert gate.coverage(good, CFG["gate"])["passed"]
    too_small = pd.Series(rng.normal(0, 2, 400))
    assert not gate.coverage(too_small, CFG["gate"])["passed"]
    biased = pd.Series(rng.normal(0.5, 1, 400))
    result = gate.coverage(biased, CFG["gate"])
    assert not result["bias_passed"]


def test_z_scores_combine_both_uncertainties() -> None:
    z = gate.z_scores(pd.Series([1.0]), pd.Series([3.0]), pd.Series([0.0]), pd.Series([4.0]))
    assert z.iloc[0] == pytest.approx(0.2)


def test_evaluate_needs_every_part() -> None:
    rng = np.random.default_rng(6)
    z = {p: pd.Series(rng.normal(0, 1, 300)) for p in CFG["gate"]["parameters"]}
    ok = gate.evaluate([True] * 95 + [False] * 5, z, [True] * 19 + [False], CFG["gate"])
    assert ok["passed"]
    low = gate.evaluate([True] * 50 + [False] * 50, z, [True] * 20, CFG["gate"])
    assert not low["passed"]
    assert not low["detection"]["passed"]


def _git_env() -> dict[str, str]:
    """Return the environment without GIT_* variables (a hook exports GIT_DIR)."""
    import os  # noqa: PLC0415

    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _repo(tmp_path: Path, name: str = "repo") -> Path:
    import shutil  # noqa: PLC0415
    import subprocess  # noqa: PLC0415

    repo = tmp_path / name
    for sub in ("src", "configs"):
        (repo / sub).mkdir(parents=True)
        (repo / sub / "a.txt").write_text(f"{name} {sub}", encoding="utf-8")
    git = shutil.which("git")
    assert git is not None
    subprocess.run([git, "init", "-q"], cwd=repo, check=True, env=_git_env())  # noqa: S603
    return repo


def test_tree_hash_ignores_an_inherited_git_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, other = _repo(tmp_path), _repo(tmp_path, "other")
    before = (other / ".git" / "config").read_text(encoding="utf-8")
    alone = gate.tree_hash(repo, "src")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))
    assert gate.tree_hash(repo, "src") == alone
    assert (other / ".git" / "config").read_text(encoding="utf-8") == before
    assert not (other / ".git" / "index").exists()


def test_export_needs_a_passing_record_for_the_current_state(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    record = tmp_path / "gate_record.json"
    attempts = tmp_path / "gate_attempts.jsonl"
    current = gate.state(repo, "cfg", "fold0")
    with pytest.raises(gate.GateError, match="no gate record"):
        gate.require_gate(record, current)
    number = gate.log_attempt(attempts, 0, current)
    gate.write_record(record, current, 0, number, {"passed": False})
    with pytest.raises(gate.GateError, match="did not pass"):
        gate.require_gate(record, current)
    gate.write_record(record, current, 0, number, {"passed": True})
    gate.require_gate(record, current)
    (repo / "src" / "a.txt").write_text("changed code", encoding="utf-8")
    with pytest.raises(gate.GateError, match="src_tree"):
        gate.require_gate(record, gate.state(repo, "cfg", "fold0"))
    with pytest.raises(gate.GateError, match="config_hash"):
        gate.require_gate(record, {**current, "config_hash": "other"})
    with pytest.raises(gate.GateError, match="fold_sha256"):
        gate.require_gate(record, {**current, "fold_sha256": "fold1"})


def test_a_changed_state_cannot_reuse_a_fold(tmp_path: Path) -> None:
    attempts = tmp_path / "gate_attempts.jsonl"
    first = {"config_hash": "a", "src_tree": "s", "configs_tree": "c", "fold_sha256": "f0"}
    assert gate.log_attempt(attempts, 0, first) == 1
    assert gate.log_attempt(attempts, 0, first) == 2  # same state may resume
    with pytest.raises(gate.GateError, match="next fold"):
        gate.log_attempt(attempts, 0, {**first, "config_hash": "b"})
    assert gate.log_attempt(attempts, 1, {**first, "config_hash": "b"}) == 3
    logged = [json.loads(line) for line in attempts.read_text(encoding="utf-8").splitlines()]
    assert [e["fold"] for e in logged] == [0, 0, 1]


def test_injection_jobs_search_as_observed_with_labelled_synthetic_signals(tmp_path: Path) -> None:
    lc = _lc()
    cfg = {**CFG["injection"], "periodic_per_star": 3, "duo_per_star": 2, "single_runs_per_star": 2}
    base = {
        "tic_id": 7,
        "variant": "observed",
        "seed": 1,
        "out_dir": str(tmp_path / "search" / "observed"),
    }
    stars = {7: injection.Star(7, lc.time, 1.4, LD)}
    jobs = injection.build_jobs([base], stars, cfg, 3.0)
    assert len(jobs) == 3 + 2 + 2
    assert len({j["variant"] for j in jobs}) == len(jobs)
    assert all(j["search_variant"] == "observed" and j["step"] == "injection" for j in jobs)
    assert all(j["synthetic"] and all(i["synthetic"] for i in j["injections"]) for j in jobs)
    assert all(Path(j["out_dir"]).parent == tmp_path / "search" / "injection" for j in jobs)
    assert jobs == injection.build_jobs([base], stars, cfg, 3.0)
    injected = injection.apply_job_injections(lc, jobs[0])
    assert injected.synthetic
    assert np.nanmin(injected.flux) < 1.0
    assert injection.apply_job_injections(lc, base) is lc


def test_recovery_table_marks_each_injection() -> None:
    inj = injection.Injection(7, "duo", 730.0, 2010.0, 0.05, 0.2, 0.3, (2010.0, 2740.0), *LD)
    job = {"injections": [{**asdict(inj), "epochs": list(inj.epochs)}]}
    hit = pd.DataFrame([{"kind": "duo", "t0_btjd": 2010.05, "t0_2_btjd": 2740.0}])
    table = injection.recovery([job], lambda _job: hit, 0.5)
    assert table["recovered"].tolist() == [True]
    assert table["synthetic"].all()
    empty = injection.recovery([job], lambda _job: hit.iloc[0:0], 0.5)
    assert empty["recovered"].tolist() == [False]


def test_single_run_gap_covers_window_and_mask() -> None:
    detrend_cfg = load_config("detrend")
    gap = injection.min_gap_days(CFG["injection"], detrend_cfg, 1.5)
    expected = 2.0 * (
        float(detrend_cfg["window"]["cap_days"])
        + float(detrend_cfg["masked"]["width_factor"]) * 1.5
    )
    assert gap == pytest.approx(expected)


def test_export_refuses_while_the_gate_sample_is_not_frozen() -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from golge.cli import app  # noqa: PLC0415

    result = CliRunner().invoke(app, ["export-candidates"])
    assert result.exit_code == 3
    assert "not frozen" in result.output


def test_archive_and_exofop_rows_become_pool_rows() -> None:
    archive = pd.DataFrame(
        {
            "tic_id": ["TIC 11", "TIC 12", "TIC 13"],
            "pl_name": ["x b", "y b", "z b"],
            "tran_flag": [1, 1, 0],
            "pl_orbper": [40.0, 300.0, 50.0],
            "pl_orbpererr1": [0.001, 0.02, 0.1],
            "pl_orbpererr2": [-0.003, -0.02, -0.1],
            "pl_tranmid": [2459000.5, 2458500.0, 2459100.0],
            "pl_tranmiderr1": [0.002, 0.01, 0.01],
            "pl_tranmiderr2": [-0.002, -0.01, -0.01],
            "pl_trandep": [0.5, 0.1, 0.2],
            "pl_trandur": [5.0, 9.0, 4.0],
            "pl_trandurerr1": [0.1, 0.2, 0.1],
            "pl_trandurerr2": [-0.1, -0.2, -0.1],
            "pl_ratror": [0.07, 0.03, 0.04],
            "pl_ratrorerr1": [0.001, 0.002, 0.001],
            "pl_ratrorerr2": [-0.001, -0.002, -0.001],
            "sy_tmag": [12.0, 14.5, 11.0],
            "ttv_flag": [0, 1, 0],
        }
    )
    confirmed = sample.confirmed_from_archive(archive, {11: True})
    assert confirmed["tic_id"].tolist() == [11, 12]
    first = confirmed.iloc[0]
    assert first["t0_btjd"] == pytest.approx(2000.5)
    assert first["period_err_days"] == pytest.approx(0.002)
    assert first["depth"] == pytest.approx(0.005)
    assert bool(first["ffi_only"])
    assert not bool(confirmed.iloc[1]["ffi_only"])
    assert bool(confirmed.iloc[1]["ttv_flag"])
    exofop = pd.DataFrame(
        {
            "TIC ID": [11, 21],
            "TOI": [100.01, 200.01],
            "TFOPWG Disposition": ["CP", " PC"],
            "Period (days)": [40.0, 25.0],
            "TESS Mag": [12.0, 13.0],
        }
    )
    tois = sample.tois_from_exofop(exofop, {21: True})
    assert tois["disposition"].tolist() == ["CP", "PC"]
    pool = sample.components(confirmed, tois, exclude=set(), cfg=CFG["pool"])
    assert dict(zip(pool["tic_id"], pool["component"], strict=True)) == {11: "a", 21: "c"}
