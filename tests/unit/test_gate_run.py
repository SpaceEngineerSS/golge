"""Gate evaluation of a fold (P3.3); light curves, TCEs and objects are synthetic, made up here."""

import numpy as np
import pandas as pd
import pytest

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.validation import evaluate, gate, gate_run

SEARCH = load_config("search")
VALIDATION = load_config("validation")


def _lc(product: str = "QLP", depth: float = 0.0) -> StarLightCurve:
    time = np.concatenate([np.arange(0, 27, 600 / 86400), np.arange(730, 757, 600 / 86400)])
    n = time.size
    rng = np.random.default_rng(3)
    flux = 1 + rng.normal(0, 1e-3, n)
    for mid in (10.0, 740.0):
        flux[np.abs(time - mid) < 0.125] -= depth
    return StarLightCurve(
        tic_id=7,
        time=time,
        flux=flux,
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.where(time < 100, 30, 60),
        product=np.full(n, product, dtype=object),
        cadence_s=np.full(n, 600.0),
        photometry={product: "test"},
        synthetic=True,
    )


def _obj(**extra: object) -> dict[str, object]:
    return {
        "tic_id": 7,
        "name": "synthetic b",
        "component": "a",
        "duo_case": True,
        "t0_btjd": 10.0,
        "period_days": 730.0,
        "duration_hours": 6.0,
        "depth": 0.004,
        **extra,
    }


def _duo_tce() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "tce_id": "t1",
                "kind": "duo",
                "t0_btjd": 10.01,
                "t0_2_btjd": 740.0,
                "promotion": "duo, promoted",
                "aliases": [{"period_days": 730.0, "pruned": False}],
            }
        ]
    )


def test_object_row_counts_matches_and_containment() -> None:
    row, matched = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": []}, (SEARCH, VALIDATION)
    )
    assert row["n_covered"] == 2
    assert row["product"] == "QLP"
    assert row["qlp_category"] == "QLP cotrended"
    assert row["threshold"] == 15.4
    assert row["expected_snr"] == pytest.approx(0.004 / 1e-3 * np.sqrt(36), rel=0.15)
    assert row["expected_detectable"]
    assert row["recovered"]
    assert row["duo_contained"]
    assert matched is not None
    assert matched["tce_id"] == "t1"


def test_a_duo_case_counts_only_with_two_detectable_epochs_in_two_seasons() -> None:
    summary = {"uncotrended_sectors": []}
    row, _ = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), summary, (SEARCH, VALIDATION)
    )
    assert row["epoch_seasons"] == [0, 1]
    assert row["epoch_detectable"] == [True, True]
    assert row["duo_recoverable"]
    # Too shallow: each epoch's expected SNR (about 3) is below the QLP duo threshold.
    shallow, _ = gate_run.object_row(
        _obj(depth=0.0005), _lc(depth=0.0005), _duo_tce(), summary, (SEARCH, VALIDATION)
    )
    assert shallow["n_covered"] == 2
    assert not shallow["duo_recoverable"]
    # One covered epoch only (the period puts the second outside the data).
    one, _ = gate_run.object_row(
        _obj(period_days=1000.0), _lc(depth=0.004), _duo_tce(), summary, (SEARCH, VALIDATION)
    )
    assert one["n_covered"] == 1
    assert not one["duo_recoverable"]
    # Two epochs in one season: not a duo for this test.
    close = {**VALIDATION, "duo_cases": {**VALIDATION["duo_cases"], "season_gap_days": 1000.0}}
    same, _ = gate_run.object_row(_obj(), _lc(depth=0.004), _duo_tce(), summary, (SEARCH, close))
    assert same["epoch_seasons"] == [0, 0]
    assert not same["duo_recoverable"]
    # An object not flagged as a duo case never counts.
    flagless, _ = gate_run.object_row(
        _obj(duo_case=False), _lc(depth=0.004), _duo_tce(), summary, (SEARCH, VALIDATION)
    )
    assert not flagless["duo_recoverable"]


def _duo_and_single_tces() -> pd.DataFrame:
    """A promoted duo and a promoted single on its first event, a hair nearer (TOI-4600 c)."""
    single = {
        "tce_id": "s1",
        "kind": "single",
        "t0_btjd": 10.0,
        "t0_2_btjd": None,
        "promotion": "single, promoted",
        "aliases": None,
    }
    duo = {
        "tce_id": "d1",
        "kind": "duo",
        "t0_btjd": 10.02,
        "t0_2_btjd": 740.02,
        "promotion": "duo, promoted",
        "aliases": [{"period_days": 730.0, "pruned": False}],
    }
    return pd.DataFrame([single, duo])


def test_a_duo_case_prefers_a_promoted_duo_on_both_epochs_to_a_nearer_single() -> None:
    summary = {"uncotrended_sectors": []}
    tces = _duo_and_single_tces()
    row, matched = gate_run.object_row(
        _obj(), _lc(depth=0.004), tces, summary, (SEARCH, VALIDATION)
    )
    assert VALIDATION["gate"]["duo_match_prefers_pair"] is True
    assert matched is not None
    assert row["matched_tce"] == "d1"
    assert row["duo_contained"]
    old_cfg = {**VALIDATION, "gate": {**VALIDATION["gate"], "duo_match_prefers_pair": False}}
    old, _ = gate_run.object_row(_obj(), _lc(depth=0.004), tces, summary, (SEARCH, old_cfg))
    assert old["matched_tce"] == "s1"  # the pre-registered nearest-event rule
    assert not old["duo_contained"]
    # Not a duo case: the nearest-event rule applies as before.
    plain, _ = gate_run.object_row(
        _obj(duo_case=False), _lc(depth=0.004), tces, summary, (SEARCH, VALIDATION)
    )
    assert plain["matched_tce"] == "s1"


def test_match_duo_needs_one_event_on_each_covered_epoch() -> None:
    tces = _duo_and_single_tces()
    pair = evaluate.match_duo([10.0, 740.0], tces, 0.25, 0.5)
    assert pair is not None
    assert pair["tce_id"] == "d1"
    assert evaluate.match_duo([10.0, 900.0], tces, 0.25, 0.5) is None  # second event off
    assert evaluate.match_duo([10.0], tces, 0.25, 0.5) is None
    assert evaluate.match_duo([10.0, 740.0], tces.iloc[:1], 0.25, 0.5) is None  # no duo TCE
    unpromoted = tces.assign(promotion="duo, QLP, FAR target not met")
    assert evaluate.match_duo([10.0, 740.0], unpromoted, 0.25, 0.5) is None


def test_a_periodic_match_records_its_period_ratio_as_an_alias() -> None:
    cfg = VALIDATION["gate"]
    obj = _obj(period_days=82.8191)  # TOI-4504 c's archive period; the TCE is synthetic
    alias = {"kind": "periodic", "period_days": 124.0112}  # ratio 1.497, as found on fold 1
    assert gate_run.matched_ratio(obj, alias, cfg) == "3/2"
    assert gate_run.matched_ratio(obj, {**alias, "period_days": 82.82}, cfg) == "1/1"
    assert gate_run.matched_ratio(obj, {"kind": "duo"}, cfg) is None
    off = {**cfg, "periodic_match_by_period": False}
    assert gate_run.periodic_rule(obj, off) is None
    assert gate_run.matched_ratio(obj, alias, off) is None


def _duo_table() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "qlp_category": ["no QLP"] * 4,
            "expected_detectable": [True] * 4,
            "recovered": [True] * 4,
            "duo_case": [True, True, True, False],
            "duo_recoverable": [True, False, False, False],
            "duo_contained": [True, False, False, False],
        }
    )


def test_the_duo_denominator_is_switchable_and_the_old_rule_reachable() -> None:
    cfg = VALIDATION["gate"]
    assert cfg["duo_denominator"] == "recoverable"
    table = _duo_table()
    assert len(gate_run.duo_rows(table, cfg)) == 1
    assert len(gate_run.duo_rows(table, {**cfg, "duo_denominator": "flagged"})) == 3
    with pytest.raises(ValueError, match="duo_recoverable"):
        gate_run.duo_rows(table.drop(columns="duo_recoverable"), cfg)
    with pytest.raises(ValueError, match="unknown"):
        gate_run.duo_rows(table, {**cfg, "duo_denominator": "all"})


def test_below_the_minimum_the_duo_test_is_a_limitation_and_leaves_the_verdict() -> None:
    cfg = VALIDATION["gate"]
    assert cfg["duo_min_cases"] == 10
    few = gate.duo_containment([False, True, False], cfg)
    assert few["status"] == "limitation"
    assert few["n"] == 3
    enough = gate.duo_containment([False] * 10, cfg)
    assert enough["status"] == "failed"
    assert gate.duo_containment([True] * 10, cfg)["status"] == "passed"
    # The code before 2026-12-02 had no minimum: duo_min_cases = 0.
    old = {**cfg, "duo_min_cases": 0}
    assert gate.duo_containment([False, True, False], old)["status"] == "failed"
    assert gate.duo_containment([], old)["status"] == "failed"
    rng = np.random.default_rng(6)
    z = {p: pd.Series(rng.normal(0, 1, 300)) for p in cfg["parameters"]}
    assert gate.evaluate([True] * 20, z, [False, False, True], cfg)["passed"]
    assert not gate.evaluate([True] * 20, z, [False, False, True], old)["passed"]


def test_the_snr_calibration_applies_before_the_detectability_cut() -> None:
    plain, _ = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": []}, (SEARCH, VALIDATION)
    )
    scaled_cfg = {
        **VALIDATION,
        "expected_snr": {**VALIDATION["expected_snr"], "snr_calibration": 0.5},
    }
    scaled, _ = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": []}, (SEARCH, scaled_cfg)
    )
    assert plain["snr_calibration"] == 1.0
    assert scaled["expected_snr"] == pytest.approx(0.5 * plain["expected_snr"])
    assert plain["expected_detectable"]  # about 24 >= 15.4
    assert not scaled["expected_detectable"]  # about 12 < 15.4


def test_uncotrended_sectors_raise_the_expected_threshold() -> None:
    row, _ = gate_run.object_row(
        _obj(),
        _lc(depth=0.004),
        _duo_tce(),
        {"uncotrended_sectors": [30, 60]},
        (SEARCH, VALIDATION),
    )
    assert row["qlp_category"] == "QLP uncotrended"
    assert row["threshold"] == 57.3
    assert not row["expected_detectable"]  # about 24 < 57.3
    mixed, _ = gate_run.object_row(
        _obj(), _lc(depth=0.004), _duo_tce(), {"uncotrended_sectors": [60]}, (SEARCH, VALIDATION)
    )
    assert mixed["qlp_category"] == "QLP mixed"
    assert mixed["threshold"] == 15.4
    other, _ = gate_run.object_row(
        _obj(), _lc("TESS-SPOC"), pd.DataFrame(), {"uncotrended_sectors": []}, (SEARCH, VALIDATION)
    )
    assert other["qlp_category"] == "no QLP"
    assert not other["recovered"]
    assert not other["duo_contained"]


def test_fit_events_cover_each_epoch_in_the_data() -> None:
    time = np.arange(0.0, 100.0, 0.1)
    assert gate_run.fit_events({"kind": "periodic", "t0_btjd": 5.0, "period_days": 30.0}, time) == [
        5.0,
        35.0,
        65.0,
        95.0,
    ]
    assert gate_run.fit_events({"kind": "duo", "t0_btjd": 5.0, "t0_2_btjd": 80.0}, time) == [
        5.0,
        80.0,
    ]
    assert gate_run.fit_events({"kind": "single", "t0_btjd": 5.0, "t0_2_btjd": None}, time) == [5.0]


def test_split_statistics_by_category_is_detection_only() -> None:
    rows = pd.DataFrame(
        {
            "qlp_category": ["no QLP", "no QLP", "QLP cotrended", "QLP uncotrended"],
            "expected_detectable": [True, True, True, False],
            "recovered": [True, False, True, False],
        }
    )
    split = gate_run.split_statistics(rows, gate.detection, VALIDATION["gate"])
    assert split["no QLP"]["detection"]["fraction"] == 0.5
    assert split["QLP cotrended"]["detection"]["n"] == 1
    assert split["QLP uncotrended"]["detection"]["n"] == 0


def test_split_gate_gives_every_statistic_per_category() -> None:
    rows = pd.DataFrame(
        {
            "qlp_category": ["no QLP", "no QLP", "QLP cotrended", "QLP mixed"],
            "expected_detectable": [True, True, True, False],
            "recovered": [True, False, True, False],
            "duo_case": [False, True, True, False],
            "duo_recoverable": [False, True, True, False],
            "duo_contained": [False, True, False, False],
        }
    )
    cfg = VALIDATION["gate"]
    parameter = next(iter(cfg["parameters"]))
    split = gate_run.split_gate(rows, {0: {parameter: 0.5}, 2: {parameter: -3.0}}, cfg)
    assert set(split) == {"no QLP", "QLP cotrended", "QLP mixed"}
    assert split["no QLP"]["detection"]["fraction"] == 0.5
    assert split["no QLP"]["n_fitted"] == 1
    assert split["no QLP"]["coverage"][parameter]["n"] == 1
    assert split["no QLP"]["duo_containment"]["fraction"] == 1.0
    assert split["QLP cotrended"]["coverage"][parameter]["mean_z"] == -3.0
    assert split["QLP mixed"]["detection"]["n"] == 0
    assert split["QLP mixed"]["coverage"][parameter]["n"] == 0


def _gate_rows() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "qlp_category": ["no QLP", "no QLP", "QLP cotrended", "QLP mixed"],
            "expected_detectable": [True, True, True, False],
            "recovered": [True, False, True, False],
            "duo_case": [False, True, True, False],
            "duo_recoverable": [False, True, True, False],
            "duo_contained": [False, True, False, False],
        }
    )


def test_subset_gate_leaves_the_excluded_objects_out_of_every_statistic() -> None:
    cfg = VALIDATION["gate"]
    parameter = next(iter(cfg["parameters"]))
    z = {0: {parameter: 0.5}, 2: {parameter: -3.0}}
    status = [(0, "fitted"), (1, "not converged"), (2, "fitted")]
    clean = gate_run.subset_gate(_gate_rows(), z, status, [True, False, True, True], cfg)
    assert clean["n_objects"] == 3
    assert clean["n_fitted"] == 2
    assert clean["detection"]["n"] == 2
    assert clean["detection"]["fraction"] == 1.0
    assert clean["duo_containment"]["n"] == 1
    assert clean["convergence"]["fit_jobs"] == 2
    assert clean["convergence"]["not_converged"] == 0
    assert set(clean["split_by_qlp_cotrending_information_only"]) == {
        "no QLP",
        "QLP cotrended",
        "QLP mixed",
    }
    assert clean["split_by_qlp_cotrending_information_only"]["no QLP"]["n_objects"] == 1
    assert clean["verdict"] in {"passed", "failed", "inconclusive"}


def test_subset_gate_of_every_object_is_the_whole_gate() -> None:
    cfg = VALIDATION["gate"]
    parameter = next(iter(cfg["parameters"]))
    rows = _gate_rows()
    z = {0: {parameter: 0.5}, 2: {parameter: -3.0}}
    whole = gate_run.subset_gate(rows, z, [(0, "fitted"), (2, "fitted")], [True] * 4, cfg)
    detectable = rows[rows["expected_detectable"]]
    direct = gate.evaluate(
        list(detectable["recovered"]),
        {
            p: pd.Series([v[p] for v in z.values() if p in v], dtype=float)
            for p in cfg["parameters"]
        },
        list(rows[rows["duo_case"]]["duo_contained"]),
        cfg,
    )
    assert whole["detection"] == direct["detection"]
    assert whole["duo_containment"] == direct["duo_containment"]
    assert whole["coverage"][parameter]["n"] == direct["coverage"][parameter]["n"]
    assert whole["passed"] == direct["passed"]
    # Compared as text: empty categories hold NaN, which never equals itself.
    split = gate_run.split_gate(rows, z, cfg)
    assert str(whole["split_by_qlp_cotrending_information_only"]) == str(split)


def test_the_gate_passes_only_if_both_computations_pass() -> None:
    assert gate_run.joint_verdict("passed", "passed") == "passed"
    assert gate_run.joint_verdict("failed", "failed") == "failed"
    assert gate_run.joint_verdict("passed", "failed") == "inconclusive"
    assert gate_run.joint_verdict("failed", "passed") == "inconclusive"
    assert gate_run.joint_verdict("passed", "inconclusive") == "inconclusive"
    assert gate_run.joint_verdict("inconclusive", "inconclusive") == "inconclusive"
