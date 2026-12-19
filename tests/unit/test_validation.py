"""Gate sample, injection-recovery and gate statistics (P3.1-P3.3), on tables made up here.

Every object, light curve and injection here is synthetic; no real gate
sample is selected or frozen.
"""

import json
import shutil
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
    campaign_rule = {**CFG["pool"], "ffi_only_required": True}
    pool = sample.components(_confirmed(), _tois(), exclude={9}, cfg=campaign_rule)
    by = dict(zip(pool["tic_id"], pool["component"], strict=True))
    # 2: P < 20 d; 3: Tmag > 16; 5: not FFI-only; 8: false positive; 9: development host.
    assert by == {1: "a", 4: "a", 6: "b", 7: "c"}


def test_the_gate_pool_does_not_require_ffi_only() -> None:
    assert CFG["pool"]["ffi_only_required"] is False
    pool = sample.components(_confirmed(), _tois(), exclude={9}, cfg=CFG["pool"])
    by = dict(zip(pool["tic_id"], pool["component"], strict=True))
    assert by == {1: "a", 4: "a", 5: "a", 6: "b", 7: "c"}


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
    with pytest.raises(sample.NotFrozenError):
        sample.freeze(_pool(), {**CFG, "provisional": True})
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


def _duo_injection() -> injection.Injection:
    return injection.Injection(7, "duo", 730.0, 2010.0, 0.05, 0.2, 0.3, (2010.0, 2740.0), *LD)


def test_recovery_matches_events_and_periods_within_tolerance() -> None:
    single = injection.Injection(7, "single", 300.0, 2010.0, 0.05, 0.2, 0.3, (2010.0,), *LD)
    row = {"kind": "single", "t0_2_btjd": None, "promotion": "single, promoted"}
    hit = pd.DataFrame([{**row, "t0_btjd": 2010.1}])
    miss = pd.DataFrame([{**row, "t0_btjd": 2011.0}])
    assert injection.recovered(single, hit, 0.5)
    assert not injection.recovered(single, miss, 0.5)
    periodic = injection.Injection(
        7, "periodic", 25.0, 2005.0, 0.05, 0.2, 0.2, (2005.0, 2730.0), *LD
    )
    found = pd.DataFrame(
        [
            {
                "kind": "periodic",
                "t0_btjd": 2030.0,
                "period_days": 25.0,
                "promotion": "periodic, promoted",
            }
        ]
    )
    assert injection.recovered(periodic, found, 0.5)


def test_only_promoted_tces_recover_an_injection() -> None:
    single = injection.Injection(7, "single", 300.0, 2010.0, 0.05, 0.2, 0.3, (2010.0,), *LD)
    row = {"kind": "single", "t0_btjd": 2010.0, "t0_2_btjd": None}
    unpromoted = pd.DataFrame([{**row, "promotion": "single, QLP, FAR target not met"}])
    assert not injection.recovered(single, unpromoted, 0.5)
    assert not injection.recovered(single, pd.DataFrame([row]), 0.5)  # no promotion recorded
    assert injection.recovered(
        single, pd.DataFrame([{**row, "promotion": "single, promoted"}]), 0.5
    )


def test_a_duo_is_recovered_only_by_a_promoted_duo_tce_on_both_epochs() -> None:
    inj = _duo_injection()
    one = pd.DataFrame(
        [{"kind": "single", "t0_btjd": 2010.1, "t0_2_btjd": None, "promotion": "single, promoted"}]
    )
    detail = injection.recovery_detail(inj, one, 0.5, 0.01)
    assert detail["any_event_found"]
    assert not detail["recovered"]
    assert detail["recovered_as"] == "single"
    aliases = [
        {"period_days": 365.0, "pruned": False},
        {"period_days": 730.0, "pruned": True},
    ]
    pair = {"kind": "duo", "t0_btjd": 2010.05, "t0_2_btjd": 2740.0, "promotion": "duo, promoted"}
    pruned = injection.recovery_detail(inj, pd.DataFrame([{**pair, "aliases": aliases}]), 0.5, 0.01)
    assert pruned["recovered"]
    assert not pruned["alias_contained"]  # the true period was pruned
    aliases[1]["pruned"] = False
    kept = injection.recovery_detail(inj, pd.DataFrame([{**pair, "aliases": aliases}]), 0.5, 0.01)
    assert kept["recovered"]
    assert kept["alias_contained"]
    other = {**pair, "t0_2_btjd": 2800.0, "aliases": aliases}
    assert not injection.recovery_detail(inj, pd.DataFrame([other]), 0.5, 0.01)["recovered"]


def _coverage(lc: StarLightCurve) -> injection.Coverage:
    return injection.Coverage(
        time=lc.time,
        cadence_days=lc.cadence_s / 86400.0,
        sector=lc.sector,
        season=np.where(lc.sector == 10, 0, 1),
    )


def test_duos_are_drawn_on_covered_cadences_of_different_seasons() -> None:
    lc = _lc()
    cover = _coverage(lc)
    cfg = {**CFG["injection"], "duo_per_star": 6}
    star = injection.Star(7, lc.time, 1.4, LD, cover)
    duos = injection.draw_duos(star, cfg, np.random.default_rng(5))
    assert len(duos) == 6
    for duo in duos:
        first, second = duo.data_epochs
        assert cover.sector_at(first) != cover.sector_at(second)
        gap = second - first
        assert gap / duo.period_days == pytest.approx(round(gap / duo.period_days))
        assert 20.0 <= duo.period_days <= 1000.0
        need = CFG["injection"]["duo_epoch_coverage"]
        assert injection.covered_epochs(duo, cover, need) == [first, second]
        assert duo.synthetic
    assert duos == injection.draw_duos(star, cfg, np.random.default_rng(5))
    one_season = injection.Coverage(cover.time, cover.cadence_days, cover.sector, 0 * cover.season)
    alone = injection.Star(7, lc.time, 1.4, LD, one_season)
    assert injection.draw_duos(alone, cfg, np.random.default_rng(5)) == []


def test_the_duo_rule_leaves_the_periodic_and_single_injections_unchanged(tmp_path: Path) -> None:
    lc = _lc()
    base = {"tic_id": 7, "variant": "observed", "seed": 1, "out_dir": str(tmp_path / "o")}
    stars = {7: injection.Star(7, lc.time, 1.4, LD, _coverage(lc))}
    small = {"periodic_per_star": 3, "duo_per_star": 2, "single_runs_per_star": 2}
    span = injection.build_jobs(
        [base], stars, {**CFG["injection"], **small, "duo_draw": "span"}, 3.0
    )
    data = injection.build_jobs(
        [base], stars, {**CFG["injection"], **small, "duo_draw": "data"}, 3.0
    )

    def kept(jobs: list[dict[str, object]]) -> dict[str, object]:
        return {
            str(j["variant"]): j["injections"]
            for j in jobs
            if str(j["variant"]).startswith(("inj-periodic-", "inj-single-"))
        }

    assert kept(span) == kept(data)
    assert len(kept(data)) == 3 + 2
    labels = [str(j["variant"]) for j in data]
    assert sum(v.startswith("inj-duoc-") for v in labels) == 2
    assert not any(v.startswith("inj-duo-") for v in labels)
    assert all(len(j["injections"][0]["data_epochs"]) == 2 for j in data if "duoc" in j["variant"])


def test_a_pinned_variant_keeps_its_search_hash(tmp_path: Path) -> None:
    from golge.campaign.consistency import pinned_search_hash  # noqa: PLC0415

    path = tmp_path / "run_overrides.toml"
    path.write_text(
        '[[pin]]\ncampaign = "injection"\nvariant_prefixes = ["observed", "inj-single-"]\n'
        'search_config_hash = "abc"\nreason = "test"\n'
        '[[pin]]\ncampaign = "injection"\nvariant_prefixes = ["inj-duoc-"]\n'
        'search_config_hash = "old"\nretired = "test"\nreason = "test"\n',
        encoding="utf-8",
    )
    assert pinned_search_hash("injection", "inj-single-02", path) == "abc"
    assert pinned_search_hash("injection", "inj-periodic-02", path) is None
    assert pinned_search_hash("injection", "inj-duoc-02", path) is None  # retired
    assert pinned_search_hash("gate", "observed", path) is None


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
    cfg = {
        **CFG["injection"],
        "periodic_per_star": 3,
        "duo_per_star": 2,
        "single_runs_per_star": 2,
        "duo_draw": "span",
    }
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
    hit = pd.DataFrame(
        [{"kind": "duo", "t0_btjd": 2010.05, "t0_2_btjd": 2740.0, "promotion": "duo, promoted"}]
    )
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


def test_export_refuses_without_a_passing_gate_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from golge.cli import app  # noqa: PLC0415

    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    result = CliRunner().invoke(app, ["export-candidates"])
    assert result.exit_code == 3
    assert "refusing to export" in result.output


def test_code_without_a_git_checkout_is_a_refusal_not_a_crash(tmp_path: Path) -> None:
    # Code unpacked from an archive (no .git): the state cannot be established.
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_text("unpacked", encoding="utf-8")
    with pytest.raises(gate.GateError, match="not a git checkout"):
        gate.tree_hash(tmp_path, "src")


def test_export_refuses_when_the_code_state_cannot_be_established(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner  # noqa: PLC0415

    from golge.cli import app  # noqa: PLC0415

    def no_checkout(*_args: object, **_kwargs: object) -> str:
        message = "the tree hash of src/ cannot be computed (not a git checkout)"
        raise gate.GateError(message)

    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(gate, "tree_hash", no_checkout)
    result = CliRunner().invoke(app, ["export-candidates"])
    assert result.exit_code == 3
    assert "refusing to export" in result.output


def test_an_archive_install_hashes_like_its_checkout(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    install = tmp_path / "unpacked"
    shutil.copytree(repo / "src", install / "src")
    shutil.copy(repo / ".gitignore", install / ".gitignore")
    (install / "src" / "cached.pyc").write_bytes(b"ignored, as in the checkout")
    (install / gate.ARCHIVE_COMMIT).write_text("commit=0\nshort=0\n", encoding="utf-8")
    assert not (install / ".git").exists()
    assert gate.tree_hash(install, "src") == gate.tree_hash(repo, "src")
    (install / "src" / "a.txt").write_text("edited after unpacking", encoding="utf-8")
    assert gate.tree_hash(install, "src") != gate.tree_hash(repo, "src")


def test_tree_hash_of_a_frozen_copy_uses_the_repository_git_dir(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    copy = tmp_path / "frozen"
    shutil.copytree(repo / "src", copy / "src")
    assert not (copy / ".git").exists()
    assert gate.tree_hash(copy, "src", repo / ".git") == gate.tree_hash(repo, "src")
    (copy / "src" / "a.txt").write_text("edited in the copy", encoding="utf-8")
    assert gate.tree_hash(copy, "src", repo / ".git") != gate.tree_hash(repo, "src")


def test_the_coverage_and_bias_tests_share_one_family_level() -> None:
    cfg = load_config("validation")["gate"]
    alpha, bias = gate.test_levels(cfg)
    m = gate.TESTS_PER_PARAMETER * len(cfg["parameters"])
    # Sidak: m independent tests at alpha pass together with 1 - family_alpha.
    assert (1.0 - alpha) ** m == pytest.approx(1.0 - float(cfg["family_alpha"]))
    assert m == 12
    assert alpha == pytest.approx(0.004265, abs=1e-6)
    assert bias == pytest.approx(2.858, abs=1e-3)
    # A mean of 2.5 standard errors failed the old bias limit of 2 and passes now.
    z = pd.Series(np.random.default_rng(5).normal(0.0, 1.0, 400))
    z = z - z.mean() + 2.5 / np.sqrt(z.size)
    table = gate.coverage(z, cfg)
    assert table["bias_passed"]
    assert table["bias_limit_sigma"] == bias
