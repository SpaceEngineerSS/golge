"""The stage-2 vetting script (scripts/p4_vetting.py) on synthetic answers. No network."""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge.net import EndpointError
from golge.vetting import shape

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import p4_vetting as vetting  # noqa: E402 - the scripts directory is added above

CFG = vetting.stage1.cfg_vetting()
CADENCE = 200.0 / 86400.0
TIC = 11
SYNTHETIC = True


def _tables(**more: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    return {**{name: [] for name in vetting.part_b.A5_TABLES}, **more}


def _taken(
    tables: dict[str, list[dict[str, Any]]] | None = None,
    **answers: Any,  # noqa: ANN401 - a catalogue's answer
) -> dict[str, dict[str, Any]]:
    """Return a complete synthetic snapshot of one star (DR3 source 100, DR4 source 200)."""
    key = str(TIC)
    tables = tables or _tables()
    given: dict[str, Any] = {
        "tic": {
            key: {
                "row": {"ID": TIC, "ra": 10.0, "dec": 0.0, "mass": 1.0, "rad": 1.0},
                "cone": [[TIC, 10.0, 0.0], [12, 10.0 + 20 / 3600, 0.0]],
            }
        },
        "gaia_dr3_sources": {
            key: {
                "sources": [
                    {
                        "source_id": s,
                        "ra": 10.0 + a / 3600,
                        "dec": 0.0,
                        "phot_g_mean_mag": g,
                        "ruwe": 1.0,
                        "non_single_star": 0,
                        "phot_variable_flag": "NOT_AVAILABLE",
                        "separation_arcsec": a,
                    }
                    for s, a, g in ((100, 0.0, 11.0), (101, 20.0, 19.5), (102, 90.0, 19.0))
                ],
                "target": 100,
                "matched_by": "synthetic",
            }
        },
        "gaia_dr3_vari_summary": {key: []},
        "gaia_dr3_binarity": {
            "match": {"100": 100},
            "tables": {n: r for n, r in tables.items() if n.startswith("dr3")},
        },
        "gaia_dr4_binarity": {
            "match": {"100": 200},
            "tables": {n: r for n, r in tables.items() if n.startswith("dr4")},
        },
        "vsx": {key: {"rows": [], "source_url": "synthetic", "table": ""}},
        "simbad": {key: {"objects": [], "paths": {}, "source_url": "synthetic"}},
        "known_tables": {"matches": {key: []}, "tables": [], "sha256": {}},
    }
    given |= answers
    return {
        name: {
            "catalogue": name,
            "query": "synthetic",
            "complete": True,
            "retrieved_utc": "2026-12-29T00:00:00+00:00",
            "sha256": vetting.digest(answer),
            "answer": answer,
        }
        for name, answer in given.items()
    }


# --- the event ---------------------------------------------------------------


def _triage(previews: Path, name: str, rows: list[dict[str, Any]]) -> Path:
    path = previews / name / "triage2" / "triage2_tces.csv"
    path.parent.mkdir(parents=True)
    base = {
        "kind": "single",
        "t0_btjd": 5.0,
        "t0_2_btjd": None,
        "duration_days": 0.15,
        "depth": 0.01,
        "known_object": False,
        "known_matches": "",
    }
    pd.DataFrame([{**base, **r} for r in rows]).to_csv(path, index=False)
    return path


def test_the_event_is_the_best_survivor_of_the_newest_stage_2_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    previews = tmp_path / "previews"
    rows = [
        {"tic_id": TIC, "tce_id": "a", "snr": 30.0, "survives": False},
        {"tic_id": TIC, "tce_id": "b", "snr": 9.0, "survives": True},
        {"tic_id": TIC, "tce_id": "c", "snr": 12.0, "survives": True},
        {"tic_id": 12, "tce_id": "d", "snr": 9.0, "survives": False},
        {"tic_id": 13, "tce_id": "e", "snr": 9.0, "survives": False, "known_object": True},
    ]
    path = _triage(previews, "campaign-21", rows)
    stage1 = previews / "campaign-22" / "triage" / "triage_tces.csv"
    stage1.parent.mkdir(parents=True)
    pd.DataFrame(rows).to_csv(stage1, index=False)  # a stage-1 table is never read
    tce, table = vetting.find_tce(TIC)
    assert (tce["tce_id"], table) == ("c", path)
    assert tce["other_surviving_tces"] == ["b"]
    assert vetting.stage1.campaign_of(table) == "campaign-21"
    assert not vetting.find_tce(12)[0]["survives_triage"]
    with pytest.raises(SystemExit, match="known object"):
        vetting.find_tce(13)
    with pytest.raises(SystemExit, match="no stage-2 triage table"):
        vetting.find_tce(99)


# --- A4 ----------------------------------------------------------------------


def _shape(
    monkeypatch: pytest.MonkeyPatch, keep: Callable[[np.ndarray], np.ndarray], radius: list[float]
) -> tuple[str, str, dict[str, Any]]:
    time = np.arange(4.0, 6.0, CADENCE)
    time = time[keep(time)]
    points = pd.DataFrame(
        {
            "time_btjd": time,
            "flux_norm": 1.0 + 1e-4 * np.sin(1e4 * time),
            "quality": 0,
            "sector": 1,
            "source_product": "QLP",
            "cadence_s": 200.0,
            "synthetic": SYNTHETIC,
        }
    )
    low, middle, high = radius
    fitted = shape.ShapeResult(
        percentiles={"radius_rjup": [low, middle, high], "t12_over_t14": [0.1, 0.1, 0.1]},
        grazing_probability=0.0,
        radius_rjup_p2_5=low,
        log_evidence=0.0,
        ncall=1,
        model_time=time,
        model_flux=np.ones_like(time),
        radius_rjup_p97_5=high,
    )
    monkeypatch.setattr(vetting.shape, "fit", lambda *_a, **_k: fitted)
    star = vetting.stage1.Star(TIC, {}, {"duration_days": 0.1}, "", "", points, {1: "QLP"}, "")
    event = vetting.stage1.Event(1, 5.0, 1, "QLP")
    result, reason, numbers, _, _ = vetting.shape_test(
        star, event, shape.Star(1, 0.1, 1, 0.1, 0.4, 0.2, 0.1), CFG
    )
    return result, reason, numbers


def test_t3_v2_needs_a_radius_within_a_factor_of_three(monkeypatch: pytest.MonkeyPatch) -> None:
    whole = lambda t: np.ones(len(t), bool)  # noqa: E731 - the whole window
    assert _shape(monkeypatch, whole, [0.5, 1.0, 1.5])[0] == "PASS"  # exactly 3
    result, reason, numbers = _shape(monkeypatch, whole, [0.5, 1.0, 1.51])
    assert result == "INCONCLUSIVE"
    assert "factor 3" in reason
    assert numbers["stage1_result"] == "PASS"
    assert _shape(monkeypatch, whole, [2.1, 3.0, 4.0])[0] == "FAIL"
    # No TIC radius: the radius is not a number, and stage 1 passed it.
    assert _shape(monkeypatch, whole, [float("nan")] * 3)[0] == "INCONCLUSIVE"


def test_t3_v2_judges_no_fit_without_data_on_both_sides(monkeypatch: pytest.MonkeyPatch) -> None:
    after_only = lambda t: t > 4.97  # noqa: E731 - TIC 284992028's case: a gap before the event
    result, reason, numbers = _shape(monkeypatch, after_only, [2.1, 3.0, 4.0])
    assert result == "INCONCLUSIVE"  # a FAIL is not judged either
    assert "both sides" in reason
    assert numbers["coverage"]["before_cadences"] == 0
    assert numbers["coverage"]["after_ok"]
    # A quarter of the expected cadences on a side is enough, less is not.
    span = 3.0 * 0.1
    enough = lambda t: (t > 4.9 - 0.27 * span) | (t > 4.9)  # noqa: E731
    short = lambda t: (t > 4.9 - 0.23 * span) | (t > 4.9)  # noqa: E731
    assert _shape(monkeypatch, enough, [0.5, 1.0, 1.4])[0] == "PASS"
    assert _shape(monkeypatch, short, [0.5, 1.0, 1.4])[0] == "INCONCLUSIVE"


# --- A5 ----------------------------------------------------------------------


def _orbit(**more: Any) -> dict[str, Any]:  # noqa: ANN401 - any column
    """Return a synthetic circular SB1 orbit whose primary conjunctions are at BTJD 5 + 10 n."""
    return {
        "source_id": 200,
        "solution_type": "SB1",
        "period": 10.0,
        "period_error": 1e-5,
        "t_periastron": 5.0 - vetting.part_b.DR4_REF_BTJD,
        "t_periastron_error": 0.01,
        "eccentricity": 0.0,
        "eccentricity_error": 0.0,
        "arg_periastron": 90.0,
        "arg_periastron_error": 0.0,
        "semi_amplitude_primary": 30.0,
        "semi_amplitude_primary_error": 0.1,
        **more,
    }


QUIET = {"source_id": 100, "ruwe": 1.0, "rv_nb_transits": None}


def test_t7_fails_on_a_stellar_orbit_with_a_conjunction_at_either_event() -> None:
    taken = _taken(_tables(dr3_source=[QUIET], dr4_orbit=[_orbit()]))
    assert vetting.binarity(TIC, [2005.0], taken)[0] == "FAIL"
    assert vetting.binarity(TIC, [2007.5], taken)[0] == "INCONCLUSIVE"
    # The worst event of a duo decides.
    assert vetting.binarity(TIC, [2007.5, 2005.0], taken)[0] == "FAIL"
    # A companion below 0.08 solar masses does not fail.
    light = _taken(_tables(dr3_source=[QUIET], dr4_orbit=[_orbit(semi_amplitude_primary=2.0)]))
    result, _, numbers = vetting.binarity(TIC, [2005.0], light)
    assert result == "INCONCLUSIVE"
    assert numbers["orbits"][0]["min_companion_msun"] < 0.08


def test_t7_fails_on_an_sb2_or_a_dr4_eclipsing_entry() -> None:
    sb2 = _taken(_tables(dr3_source=[QUIET], dr4_orbit=[_orbit(solution_type="SB2")]))
    assert vetting.binarity(TIC, [2007.5], sb2)[0] == "FAIL"
    eclipsing = _taken(_tables(dr3_source=[QUIET], dr4_eb=[{"source_id": 200}]))
    assert vetting.binarity(TIC, [2007.5], eclipsing)[0] == "FAIL"
    # Another star's entry is not the target's.
    other = _taken(_tables(dr3_source=[QUIET], dr4_eb=[{"source_id": 999}]))
    assert vetting.binarity(TIC, [2007.5], other)[0] == "PASS"


def test_t7_inconclusive_conditions_and_their_edges() -> None:
    def judged(**rows: Any) -> tuple[str, str]:  # noqa: ANN401 - table rows
        return vetting.binarity(TIC, [2005.0], _taken(_tables(**rows)))[:2]

    assert judged(dr3_source=[QUIET]) == ("PASS", "astrometry only")
    assert judged(dr3_source=[{**QUIET, "ruwe": 1.4}])[0] == "PASS"
    assert judged(dr3_source=[{**QUIET, "ruwe": 1.41}])[0] == "INCONCLUSIVE"
    # The larger RUWE of the two releases counts.
    assert judged(dr3_source=[QUIET], dr4_source=[{"source_id": 200, "ruwe": 2.0}])[0] != "PASS"
    accelerated = {"source_id": 200, "solution_type": "Acceleration7"}
    assert judged(dr3_source=[QUIET], dr4_acceleration=[accelerated])[0] == "INCONCLUSIVE"
    noisy = {"rv_nb_transits": 10, "rv_chisq_pvalue": 0.01, "rv_renormalised_gof": 4.1}
    assert judged(dr3_source=[{**QUIET, **noisy}])[0] == "INCONCLUSIVE"
    for quiet in ({"rv_nb_transits": 9}, {"rv_chisq_pvalue": 0.011}, {"rv_renormalised_gof": 4.0}):
        assert judged(dr3_source=[{**QUIET, **noisy, **quiet}])[0] == "PASS"
    # DR3 variable, DR4 not: the worst release decides.
    steady = {"source_id": 200, "rv_nb_transits": 40, "rv_chisq_pvalue": 0.5}
    both = judged(dr3_source=[{**QUIET, **noisy}], dr4_rvs=[{**steady, "rv_renormalised_gof": 0.0}])
    assert both[0] == "INCONCLUSIVE"


def test_t7_without_a_dr4_match_says_so() -> None:
    tables = _tables(dr3_source=[QUIET])
    dr4 = {"match": {}, "tables": {n: [] for n in tables if n.startswith("dr4")}}
    result, reason, numbers = vetting.binarity(TIC, [2005.0], _taken(tables, gaia_dr4_binarity=dr4))
    assert result == "PASS"
    assert "no DR4 match" in reason
    assert numbers["dr4_source_id"] is None


# --- the verdict -------------------------------------------------------------


def test_the_verdict_needs_t7_and_a_complete_snapshot() -> None:
    passed = dict.fromkeys(("T1", "T2", "T3", "T6", "T7"), "PASS")
    assert vetting.decide(passed) == ("candidate", [])
    assert vetting.decide({**passed, "T2": "INCONCLUSIVE"})[0] == "candidate"
    assert vetting.decide({**passed, "T7": "INCONCLUSIVE"}) == ("TCE, vetting inconclusive", ["T7"])
    assert vetting.decide({**passed, "T7": "FAIL"}) == ("not a candidate (binary)", ["T7"])
    assert vetting.decide({**passed, "T3": "FAIL"}) == ("not a candidate", ["T3"])
    # Withheld, whatever the other tests say.
    withheld = vetting.decide({**passed, "T1": "FAIL", "T6": "NOT RUN", "T7": "NOT RUN"})
    assert withheld == (vetting.WITHHELD, ["T6", "T7"])
    with pytest.raises(ValueError, match="T7"):
        vetting.decide({k: v for k, v in passed.items() if k != "T7"})


# --- A6 ----------------------------------------------------------------------


def _services(monkeypatch: pytest.MonkeyPatch, blocked: str = "", heals: bool = False) -> list[str]:  # noqa: FBT001, FBT002
    """Replace every service by a synthetic answer; ``blocked`` never answers, or once only."""
    calls: list[str] = []

    def service(name: str, answer: Any) -> Callable[..., Any]:  # noqa: ANN401 - an answer
        def ask(*_a: Any, **_k: Any) -> Any:  # noqa: ANN401 - as the service
            calls.append(name)
            if name == blocked and not (heals and calls.count(name) > 1):
                raise EndpointError(name, 503, "blocked")
            return answer

        return ask

    good = _taken()
    key = str(TIC)
    for name, function in (
        ("tic", "ask_tic"),
        ("gaia_dr3_sources", "ask_gaia"),
        ("vsx", "ask_vsx"),
        ("simbad", "ask_simbad"),
    ):
        monkeypatch.setattr(vetting, function, service(name, good[name]["answer"][key]))
    vari = pd.DataFrame(columns=["source_id", "in_vari_eclipsing_binary"])
    monkeypatch.setattr(vetting.stage1, "gaia_variability", service("vari", vari))
    binary = {
        r: service(f"binarity {r}", good[f"gaia_{r}_binarity"]["answer"]) for r in ("dr3", "dr4")
    }
    monkeypatch.setattr(vetting, "ask_binarity", lambda r, _s, _k: binary[r]())
    known = {"matches": {key: []}, "tables": [], "sha256": {}}
    monkeypatch.setattr(vetting, "ask_known", service("known", known))
    return calls


def test_every_catalogue_is_asked_once_and_a_blocked_one_again_after_an_hour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _services(monkeypatch)
    waits: list[float] = []
    taken = vetting.take_snapshot([TIC], CFG, waits.append)
    assert all(e["complete"] for e in taken.values())
    assert waits == []
    assert len(calls) == len(set(calls)) == len(taken) == 8

    calls = _services(monkeypatch, "simbad")
    taken = vetting.take_snapshot([TIC], CFG, waits.append)
    assert [n for n, e in taken.items() if not e["complete"]] == ["simbad"]
    assert calls.count("simbad") == 2
    assert [w for w in waits if w] == [3600.0]

    _services(monkeypatch, "simbad", heals=True)
    assert all(e["complete"] for e in vetting.take_snapshot([TIC], CFG, waits.append).values())


def test_what_needs_a_missing_catalogue_is_not_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _services(monkeypatch, "gaia_dr3_sources")
    taken = vetting.take_snapshot([TIC], CFG, lambda _s: None)
    missing = {n for n, e in taken.items() if not e["complete"]}
    assert missing == {
        "gaia_dr3_sources",
        "gaia_dr3_vari_summary",
        "gaia_dr3_binarity",
        "gaia_dr4_binarity",
    }
    assert "vari" not in calls
    assert taken["gaia_dr4_binarity"]["error"].startswith("not asked")


def test_the_second_round_asks_only_for_the_stars_without_an_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _services(monkeypatch)
    row = _taken()["tic"]["answer"][str(TIC)]
    asked: list[int] = []
    blocked = ("tic", 503, "blocked once")

    def flaky(tic: int, _cfg: Any) -> Any:  # noqa: ANN401 - as ask_tic
        asked.append(tic)
        if tic == 22 and asked.count(22) == 1:
            raise EndpointError(*blocked)
        return row

    monkeypatch.setattr(vetting, "ask_tic", flaky)
    # A star that fails does not keep the next one from being asked.
    asked.clear()
    vetting.take_snapshot([22, TIC], CFG, lambda _s: None)
    assert asked == [22, TIC, 22]


def test_a_gaia_table_that_fails_is_asked_again_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    failure = EndpointError("gaia", 503, "blocked once")

    def rows(_url: str, table: str, _columns: str, ids: list[int]) -> list[dict[str, Any]]:
        asked.append(table)
        if table == "gaiadr4.nss_masses" and asked.count(table) == 1:
            raise failure
        return [{"source_id": ids[0]}]

    monkeypatch.setattr(vetting, "match_dr4", lambda sources: {str(sources[0]): 200})
    monkeypatch.setattr(vetting.part_b, "gaia_rows", rows)
    kept: dict[str, Any] = {}
    with pytest.raises(EndpointError):
        vetting.ask_binarity("dr4", [100], kept)
    assert len(asked) == 6  # every DR4 table was asked once
    answer = vetting.ask_binarity("dr4", [100], kept)
    assert asked[6:] == ["gaiadr4.nss_masses"]
    assert answer["match"] == {"100": 200}
    assert set(answer["tables"]) == {n for n in vetting.part_b.A5_TABLES if n.startswith("dr4")}


def test_a_later_run_keeps_the_complete_catalogues_of_the_same_stars(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    _services(monkeypatch, "simbad")
    assert not vetting.write_snapshot(
        "1", [TIC], vetting.take_snapshot([TIC], CFG, lambda _s: None)
    )
    calls = _services(monkeypatch)
    assert vetting.earlier_answers([TIC, 12]) == {}  # other stars: everything is asked
    kept = vetting.earlier_answers([TIC])
    assert len(kept) == 7
    taken = vetting.take_snapshot([TIC], CFG, lambda _s: None, kept)
    assert calls == ["simbad"]
    assert vetting.write_snapshot("2", [TIC], taken)
    # A complete snapshot is not carried into another run.
    assert vetting.earlier_answers([TIC]) == {}


def test_a_changed_snapshot_file_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    taken = _taken()
    assert vetting.write_snapshot("run", [TIC], taken)
    assert vetting.read_snapshot("run") == taken
    path = vetting.run_dir("run") / "snapshot" / "vsx.json"
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["answer"][str(TIC)] = [{"Name": "changed"}]
    path.write_text(json.dumps(entry), encoding="utf-8")
    with pytest.raises(SystemExit, match=r"vsx\.json"):
        vetting.read_snapshot("run")


def test_t6_makes_the_same_entries_as_stage_1(monkeypatch: pytest.MonkeyPatch) -> None:
    # The same answers through p3_vetting's live path and through the snapshot.
    key = str(TIC)
    vsx = [
        {"OID": "1", "Name": "A", "RAJ2000": "10.0", "DEJ2000": "0.0", "Type": "EA:", "Period": "3"},
        {"OID": "2", "Name": "B", "RAJ2000": f"{10 + 20 / 3600}", "DEJ2000": "0", "Type": "ROT",
         "Period": "9"},
        {"OID": "3", "Name": "C", "RAJ2000": "", "DEJ2000": "", "Type": "EB", "Period": "1"},
    ]  # fmt: skip
    vari = [
        {"source_id": 100, "in_vari_eclipsing_binary": False, "in_vari_rotation_modulation": True},
        {"source_id": 101, "in_vari_eclipsing_binary": True, "in_vari_rotation_modulation": False},
    ]
    objects = [
        {"main_id": "S1", "otype": "EB?", "ra": 10.0, "dec": 0.0},
        {"main_id": "S2", "otype": "*", "ra": 10.0 + 20 / 3600, "dec": 0.0},
    ]
    paths = {"EB?": "* > ** > EB*", "*": "*"}
    known = ["tess_ebs (within 42 arcsec)", "exofop_toi (TIC)"]
    taken = _taken(
        vsx={key: {"rows": vsx, "source_url": "x", "table": ""}},
        gaia_dr3_vari_summary={key: vari},
        simbad={key: {"objects": objects, "paths": paths, "source_url": "x"}},
        known_tables={"matches": {key: known}, "tables": [], "sha256": {}},
    )
    s1 = vetting.stage1
    monkeypatch.setattr(s1.eb_script, "known_matches", lambda *_a: ([known], []))
    monkeypatch.setattr(s1, "vsx_cone", lambda *_a: (pd.DataFrame(vsx), {}))
    monkeypatch.setattr(s1, "gaia_variability", lambda _i: pd.DataFrame(vari))
    monkeypatch.setattr(s1, "simbad_cone", lambda *_a: (pd.DataFrame(objects), paths, "x"))
    gaia, target, _ = vetting.gaia_frame(TIC, taken)
    star = SimpleNamespace(tic=TIC, row=taken["tic"]["answer"][key]["row"])
    stars = [tuple(s) for s in taken["tic"]["answer"][key]["cone"]]
    live, unreached, _ = s1.catalogue_entries(star, gaia, target, stars, CFG)
    ours = vetting.snapshot_entries(TIC, taken, CFG)
    assert unreached == []
    assert len(ours) == 8
    assert [repr(e) for e in ours] == [repr(e) for e in live]


# --- one star, from end to end -----------------------------------------------


def _vet_star(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Prepare a synthetic star with its tests replaced by passing ones; return their calls."""
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    row = {"tic_id": TIC, "tce_id": "a", "snr": 9.0, "survives": True}
    _triage(tmp_path / "previews", "campaign-21", [row])
    points = pd.DataFrame({"time_btjd": [5.0], "sector": [1], "source_product": ["QLP"]})
    segments = pd.DataFrame({"sector": [1], "source_product": ["QLP"]})
    monkeypatch.setattr(
        vetting.stage1, "load_lightcurves", lambda *_a: (points, segments, "synthetic")
    )
    monkeypatch.setattr(vetting, "choose_products", lambda *_a: {1: "QLP"})
    calls: list[str] = []

    def tests(*_a: Any) -> dict[str, Any]:  # noqa: ANN401 - as pixel_and_shape_tests
        calls.append("tests")
        results = {"T1": "PASS", "T2": "PASS", "T3": "PASS"}
        rows = [{"test": t, "event": "1", "result": r, "reason": ""} for t, r in results.items()]
        flags = {"gaia_dr3_source_id": 100, "ruwe": 1.0}
        return {"results": results, "rows": rows, "gaia_target": flags}

    monkeypatch.setattr(vetting, "pixel_and_shape_tests", tests)
    return calls


def test_a_withheld_verdict_is_decided_by_a_later_run_without_new_fits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _vet_star(monkeypatch, tmp_path)
    good = _taken(_tables(dr3_source=[QUIET]))
    blocked = {
        **good,
        "simbad": {"catalogue": "simbad", "complete": False, "retrieved_utc": "x", "error": "down"},
    }
    assert not vetting.write_snapshot("one", [TIC], blocked)
    first = vetting.vet(TIC, "one", CFG)
    out = tmp_path / "previews" / "vetting2" / str(TIC)
    assert first["verdict"] == vetting.WITHHELD
    assert (first["results"]["T6"], first["results"]["T7"]) == ("NOT RUN", "NOT RUN")
    assert "simbad" in first["tests"][-1]["reason"]
    assert (out / "withheld.json").is_file()
    assert not (out / "vetting.json").exists()

    vetting.write_snapshot("two", [TIC], good)
    second = vetting.vet(TIC, "two", CFG)
    assert second["verdict"] == "candidate"
    assert calls == ["tests"]
    assert "exploratory, validation incomplete" in (out / "vetting.md").read_text(encoding="utf-8")
    assert "2026-12-29" in second["note"]
    # A finished star is not vetted again, even against another snapshot.
    assert vetting.vet(TIC, "no such run", CFG)["written_utc"] == second["written_utc"]


def test_without_the_star_catalogues_no_test_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _vet_star(monkeypatch, tmp_path)
    _services(monkeypatch, "tic")
    taken = vetting.take_snapshot([TIC], CFG, lambda _s: None)
    vetting.write_snapshot("one", [TIC], taken)
    summary = vetting.vet(TIC, "one", CFG)
    assert set(summary["results"].values()) == {"NOT RUN"}
    assert summary["verdict"] == vetting.WITHHELD
    assert calls == []


def test_vsx_answers_are_read_and_an_error_page_is_not_an_empty_cone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = {"ra": 10.0, "dec": -1.0}
    header = "OID\tName\tRAJ2000\tDEJ2000\tType\tPeriod\n"
    answers = {
        "rows": f"#INFO\n{header}\t\tdeg\tdeg\t\td\n---\t---\t---\t---\t---\t---\n"
        " 1\tV* A \t10.0\t-1.0\tEA\t 3.2\n",
        "empty": "#\n#INFO no rows\n",
        "error": "<html>Service unavailable</html>\n",
    }
    for name, expected in (("rows", ["V* A"]), ("empty", [])):
        body = answers[name].encode()
        monkeypatch.setattr(vetting, "get", lambda *_a, _b=body, **_k: _b)
        answer = vetting.ask_vsx(row, 42.0)
        assert [r["Name"] for r in answer["rows"]] == expected
        assert answer["source_url"] == vetting.endpoint("vizier", "asu_tsv")
    monkeypatch.setattr(vetting, "get", lambda *_a, **_k: answers["error"].encode())
    with pytest.raises(ValueError, match="not the VSX table"):
        vetting.ask_vsx(row, 42.0)


def test_the_second_vsx_mirror_is_asked_only_when_the_first_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row, first = {"ra": 10.0, "dec": -1.0}, vetting.endpoint("vizier", "asu_tsv")
    asked: list[tuple[str, dict[str, str]]] = []

    def served(broken: set[str]) -> Callable[..., bytes]:
        def get(url: str, *, params: dict[str, str], **_k: object) -> bytes:
            asked.append((url, params))
            if url in broken:
                raise EndpointError(url, None, "Exceeded 30 redirects.")
            return b"#\n#Name: B/vsx/vsx\n#Title: Variable stars (Version 2026-10-18)\n"

        return get

    monkeypatch.setattr(vetting, "get", served(set()))
    assert vetting.ask_vsx(row, 42.0)["source_url"] == first
    assert [url for url, _ in asked] == [first]

    asked.clear()
    monkeypatch.setattr(vetting, "get", served({first}))
    answer = vetting.ask_vsx(row, 42.0)
    assert answer["source_url"] == vetting.VSX_SECOND_MIRROR
    assert answer["table"] == "Title: Variable stars (Version 2026-10-18)"
    assert [url for url, _ in asked] == [first, vetting.VSX_SECOND_MIRROR]
    assert asked[0][1] == asked[1][1]

    monkeypatch.setattr(vetting, "get", served({first, vetting.VSX_SECOND_MIRROR}))
    with pytest.raises(EndpointError):
        vetting.ask_vsx(row, 42.0)


def test_the_gaia_dr2_identifier_keeps_every_digit(monkeypatch: pytest.MonkeyPatch) -> None:
    dr2 = 6153800123456789123  # not a multiple of 512: a float would change it
    asked: list[int] = []

    def match(_catalog: Any, ids: list[int]) -> Any:  # noqa: ANN401 - as match_dr2_to_dr3
        asked.extend(ids)
        return pd.DataFrame({"dr3_source_id": [101]})

    sources = pd.DataFrame(_taken()["gaia_dr3_sources"]["answer"][str(TIC)]["sources"])
    monkeypatch.setattr(vetting.stage1, "gaia_cone", lambda *_a: sources)
    monkeypatch.setattr(vetting, "match_dr2_to_dr3", match)
    found = vetting.ask_gaia({"ra": 10.0, "dec": 0.0, "GAIA": str(dr2)}, CFG)
    assert asked == [dr2]
    assert found["target"] == 101
    assert vetting.ask_gaia({"ra": 10.0, "dec": 0.0, "GAIA": None}, CFG)["target"] == 100
