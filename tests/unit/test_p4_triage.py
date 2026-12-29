"""The stage-2 triage script (scripts/p4_campaign_triage.py) on synthetic tables."""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge.campaign import explore
from golge.config import load_config

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import p4_campaign_triage as triage2  # noqa: E402 - the scripts directory is added above

CFG = explore.campaign_config("campaign-1")["triage"]
CADENCE = 200.0 / 86400.0
SYNTHETIC = True


def _points(gaps: list[tuple[float, float]], end: float = 26.0) -> pd.DataFrame:
    """Return a flat synthetic sector with the given (start, end) gaps."""
    time = np.arange(0.0, end, CADENCE)
    for start, stop in gaps:
        time = time[(time <= start) | (time >= stop)]
    return pd.DataFrame(
        {
            "time_btjd": time,
            "flux_norm": 1.0,
            "quality": 0,
            "sector": 1,
            "source_product": "TESS-SPOC",
            "synthetic": SYNTHETIC,
        }
    )


def _tce(tic: int, t0: float, **more: Any) -> dict[str, Any]:  # noqa: ANN401 - any column
    """Return a synthetic promoted TCE that every stage-1 rule passes."""
    row: dict[str, Any] = {
        "tic_id": tic,
        "tce_id": f"{tic}-{t0}",
        "kind": "single",
        "snr": 10.0,
        "t0_btjd": t0,
        "t0_2_btjd": np.nan,
        "t0_err_days": 0.01,
        "depth": 0.008,
        "depth_err": 0.0004,
        "duration_days": 0.14,
        "known_matches": "",
        "known_object": False,
        "set_aside": False,
        "edge_days": 1.0,
    }
    row |= {column: False for column, _ in explore.active_reasons(CFG)}
    return {**row, **more}


def _with_stage1(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Return the table with the stage-1 reasons and verdict, as the stage-1 triage writes them."""
    table = pd.DataFrame(rows)
    reasons = explore.active_reasons(CFG)
    table["triage_reasons"] = [
        "; ".join(explore.triage_reasons(r, reasons)) for r in table.to_dict("records")
    ]
    table["survives"] = (table["triage_reasons"] == "") & ~table["known_object"]
    return table


def _judge(
    monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, Any]], points: pd.DataFrame
) -> pd.DataFrame:
    monkeypatch.setattr(triage2.stage1, "load_star", lambda _root, _tic: (points, {1: "TESS-SPOC"}))
    table = _with_stage1(rows)
    joined = table.join(triage2.edge_columns(Path(), table, CFG["edge"]))
    return triage2.verdicts(joined, CFG)


def test_a1_sets_an_event_near_a_short_gap_and_says_which_edge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    points = _points([(10.0, 10.21), (20.0, 20.09)])
    margin = float(CFG["edge"]["edge_days"]) + 0.5 * 0.14
    out = _judge(
        monkeypatch,
        [
            _tce(1, 10.21 + margin - 0.01),  # just inside the margin of a 0.21-d gap
            _tce(2, 10.21 + margin + 0.01),  # just outside it
            _tce(3, 20.3),  # beside a gap of 0.09 d, which is not one
            _tce(4, 0.2, triage_edge=True),  # at the sector's start: stage 1 sets it too
        ],
        points,
    )
    assert out["triage_edge"].tolist() == [True, False, False, True]
    assert out["edge_kind"].tolist() == ["short gap", "", "", "orbit"]
    assert out["stage1_triage_edge"].tolist() == [False, False, False, True]
    assert out["stage2_verdict"].tolist() == ["removed", "survives", "survives", "removed"]
    # The reported distance is A1's, the stage-1 one is kept.
    assert out.loc[0, "edge_days"] == pytest.approx(margin - 0.01, abs=2 * CADENCE)
    assert out.loc[0, "stage1_edge_days"] == 1.0


def test_a_duo_is_set_when_either_event_is_at_a_short_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    points = _points([(15.0, 15.21)])
    out = _judge(monkeypatch, [_tce(1, 5.0, kind="duo", t0_2_btjd=15.3)], points)
    assert out.loc[0, "edge_kind"] == "short gap"
    assert out.loc[0, "stage2_verdict"] == "removed"


def test_an_event_without_data_is_set_as_in_stage_1(monkeypatch: pytest.MonkeyPatch) -> None:
    out = _judge(monkeypatch, [_tce(1, 40.0, triage_edge=True)], _points([]))
    assert out.loc[0, "edge_days"] == 0.0
    assert out.loc[0, "edge_kind"] == "orbit"


def test_a_stage_1_edge_column_that_a1_does_not_reproduce_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(SystemExit, match="differs from the stage-1"):
        _judge(monkeypatch, [_tce(1, 5.0, triage_edge=True)], _points([]))


def test_a3_a_known_object_passes_through_every_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"known_object": True, "known_matches": "exofop_ctoi (TIC)"}
    out = _judge(
        monkeypatch,
        [
            _tce(1, 5.0, **known),
            _tce(2, 6.0, **known, triage_repeating=True),
            _tce(3, 7.0),
            _tce(4, 10.4),
        ],
        _points([(10.0, 10.21)]),
    )
    assert out["stage1_verdict"].tolist() == [
        "known object, not judged",
        "known object, not judged",
        "survives",
        "survives",
    ]
    assert out["stage2_verdict"].tolist() == [
        "survives, known object",
        "removed",
        "survives",
        "removed",
    ]
    # Never a new survivor, and counted apart.
    assert out["survives"].tolist() == [False, False, True, False]
    assert out["survives_known"].tolist() == [True, False, False, False]
    changed = triage2.differences(out)
    assert changed["tic_id"].tolist() == [1, 2, 4]
    assert changed["verdict_differs"].all()
    assert changed["why"].str.startswith("A3").tolist() == [True, True, False]
    assert changed["why"].iloc[2].startswith("A1: 0.1")


def test_a_changed_reason_is_listed_even_when_the_verdict_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = _judge(
        monkeypatch, [_tce(1, 10.4, triage_bad_flux=True), _tce(2, 5.0)], _points([(10.0, 10.21)])
    )
    changed = triage2.differences(out)
    assert changed["tic_id"].tolist() == [1]
    assert not changed["verdict_differs"].any()
    assert changed["stage1_triage_reasons"].tolist() == ["bad flux"]
    assert changed["triage_reasons"].tolist() == ["bad flux; edge"]


def _repeats(monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, Any]]) -> pd.DataFrame:
    points = _points([(6.0, 14.0)])
    monkeypatch.setattr(triage2.stage1, "load_star", lambda _root, _tic: (points, {1: "TESS-SPOC"}))
    return triage2.repeating_table(Path(), pd.DataFrame(rows))


def test_a2_lists_three_events_of_one_period_and_changes_no_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Epochs every 5 d; the one at 10 d falls into the gap.
    events = [_tce(1, t, triage_repeating=True) for t in (5.0, 15.0, 20.0)]
    out = _repeats(monkeypatch, events)
    # The epoch at 25 d is covered and holds no event.
    assert out[["consistent", "fails"]].to_numpy().tolist() == [[False, "missed epoch"]]
    out = _repeats(monkeypatch, [*events, _tce(1, 25.0, triage_repeating=True)])
    assert out["consistent"].tolist() == [True]
    assert out.loc[0, "period_days"] == pytest.approx(5.0)
    assert out.loc[0, "distinct_events"] == 4
    judged = _judge(monkeypatch, events, _points([]))
    assert set(judged["stage2_verdict"]) == {"removed"}
    assert set(judged["triage_reasons"]) == {"repeating events"}


def test_a2_does_not_apply_to_two_events_or_beside_a_periodic_tce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    two = [_tce(1, 5.0), _tce(1, 15.0)]
    assert _repeats(monkeypatch, two).empty
    periodic = [*two, _tce(1, 20.0), _tce(1, 2.0, kind="periodic")]
    assert _repeats(monkeypatch, periodic).empty


def test_a2_reads_a_star_that_matches_a_known_object(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"known_object": True, "known_matches": "exofop_ctoi (TIC)"}
    out = _repeats(monkeypatch, [_tce(1, t, **known) for t in (5.0, 15.0, 20.0, 25.0)])
    assert out["known_matches"].tolist() == ["exofop_ctoi (TIC)"]


def _known_tables(directory: Path) -> None:
    frames = {
        "exofop_toi": {"TIC ID": [7], "TOI": [100.01], "Period (days)": [3.5]},
        "exofop_ctoi": {"TIC ID": [8, 8], "CTOI": ["8.01", "8.02"], "Period (days)": [None, 9.0]},
        "nea_toi": {"tid": [9], "toi": [200.01], "pl_orbper": [4.0], "pl_rade": [2.0]},
        "nea_pscomppars": {
            "tic_id": ["TIC 7"],
            "pl_name": ["Synthetic b"],
            "pl_orbper": [3.5],
            "pl_rade": [11.0],
        },
        "tess_ebs": {"tess_id": [50], "period": [1.5]},
        "hawthorn2024": {
            "tic_id": [60],
            "hawthorn_id": [1],
            "period_marg_days": [30.0],
            "radius_rearth": [5.0],
        },
    }
    for name in ("exofop_toi", "exofop_ctoi"):
        frames[name]["Planet Radius (R_Earth)"] = [12.0] * len(frames[name]["TIC ID"])
    places = {"nea_toi": (10.0, 0.0), "nea_pscomppars": (20.0, 0.0), "tess_ebs": (30.0, 0.0)}
    for name, (ra, dec) in places.items():
        frames[name] |= {"ra": [ra], "dec": [dec]}
    frames["hawthorn2024"] |= {"ra_deg": [40.0], "dec_deg": [0.0]}
    directory.mkdir()
    for name, columns in frames.items():
        pd.DataFrame(columns).to_parquet(directory / f"{name}.parquet")
        (directory / f"{name}.provenance.json").write_text(json.dumps({"retrieved_utc": "x"}))


def test_a3_lists_each_catalogue_entry_by_tic_or_by_position(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _known_tables(tmp_path / "known")
    monkeypatch.setattr(triage2, "known_dir", lambda: tmp_path / "known")
    stars = pd.DataFrame(
        {
            "tic_id": [7, 8, 70, 71],
            "ra_deg": [20.0, 90.0, 30.0 + 41.0 / 3600, 30.0 + 43.0 / 3600],
            "dec_deg": [0.0, 0.0, 0.0, 0.0],
        }
    )
    entries, used = triage2.known_entries(stars)
    found = entries.set_index(["tic_id", "known_table", "known_name"]).sort_index()
    assert sorted(found.index) == [
        (7, "exofop_toi", "100.01"),
        (7, "nea_pscomppars", "Synthetic b"),
        (8, "exofop_ctoi", "8.01"),
        (8, "exofop_ctoi", "8.02"),
        (70, "tess_ebs", "50"),  # 41 arcsec away; TIC 71 is 43 arcsec away and is not listed
    ]
    near = found.loc[70, "tess_ebs", "50"]
    assert near["known_by"] == "position"
    assert near["known_separation_arcsec"] == pytest.approx(41.0, abs=0.01)
    assert np.isnan(near["known_radius_rearth"])
    assert found.loc[7, "nea_pscomppars", "Synthetic b"]["known_by"] == "TIC"
    assert found.loc[8, "exofop_ctoi", "8.02"]["known_period_days"] == 9.0
    assert len(used) == 6


def test_a_missing_known_table_stops(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(triage2, "known_dir", lambda: tmp_path)
    with pytest.raises(SystemExit, match="sync-known"):
        triage2.known_entries(pd.DataFrame({"tic_id": [1], "ra_deg": [0.0], "dec_deg": [0.0]}))


def test_a_stored_stage_1_triage_must_agree(tmp_path: Path) -> None:
    table = _with_stage1([_tce(1, 5.0), _tce(2, 6.0, triage_edge=True)])
    path = tmp_path / "triage_tces.csv"
    assert "no stage-1 triage" in triage2.check_stored(table, path)
    table.to_csv(path, index=False)
    assert "the same 2 TCEs" in triage2.check_stored(table, path)
    changed = table.assign(survives=[False, False])
    with pytest.raises(SystemExit, match="1 of 2 TCEs"):
        triage2.check_stored(changed, path)
    with pytest.raises(SystemExit, match="2 TCEs there, 1 here"):
        triage2.check_stored(table.iloc[:1], path)


def _campaign(tmp_path: Path) -> tuple[Path, Path]:
    """Write a synthetic campaign of three stars and its first look; return its two directories."""
    root, preview = tmp_path / "campaigns" / "campaign-1", tmp_path / "previews" / "campaign-1"
    for directory in (root / "lightcurves", root / "search" / "observed", preview):
        directory.mkdir(parents=True)
    (root / "LABEL.txt").write_text("synthetic")
    stars = [1, 2, 7]
    pd.DataFrame({"ID": stars, "rad": 1.0, "Teff": 5700.0, "lumclass": "DWARF"}).to_parquet(
        root / "tic_params.parquet"
    )
    pd.DataFrame({"tic_id": stars, "ra_deg": 20.0, "dec_deg": [5.0, 6.0, 0.0]}).to_parquet(
        root / "selection.parquet"
    )
    rng = np.random.default_rng(1)
    times = {1: 5.0, 2: 10.4, 7: 5.0}
    rows = []
    for tic in stars:
        points = _points([(10.0, 10.21)]).assign(camera=1, ccd=1, background=10.0)
        points["flux_norm"] += rng.normal(0.0, 1e-3, len(points))
        points.loc[(points["time_btjd"] - times[tic]).abs() < 0.07, "flux_norm"] -= 0.008
        points.to_parquet(root / "lightcurves" / f"tic{tic}_points.parquet")
        pd.DataFrame(
            {"sector": [1], "camera": [1], "ccd": [1], "source_product": ["TESS-SPOC"]}
        ).to_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
        rows.append(_tce(tic, times[tic]))
    first = pd.DataFrame(rows)[[c for c in rows[0] if not c.startswith("triage_")]]
    first = first.drop(columns=["known_object", "edge_days"])
    first["known_matches"] = ["", "", "exofop_toi (TIC)"]
    first["passes_novelty"] = [True, True, False]
    for column in triage2.stage1.SHOWN:
        if column not in first and column in {"tmag", "star_flag", "cross_product_sigma"}:
            first[column] = 0.0
    for column in ("cross_product_sign", "flux_background_flag"):
        first[column] = False
    first["cross_product_state"] = "not covered"
    first["flux_background_correlation"] = 0.0
    for column in (
        "star_in_hawthorn_sample",
        "event_outside_hawthorn_sectors",
        "star_has_tess_spoc",
        "background_flag",
    ):
        first[column] = False
    first.to_csv(preview / "promoted_tces.csv", index=False)
    return root, preview


def test_the_script_writes_triage2_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root, preview = _campaign(tmp_path)
    _known_tables(tmp_path / "known")
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GOLGE_CODE_COMMIT", "synthetic")
    monkeypatch.setattr(sys, "argv", ["p4_campaign_triage.py", "campaign-1"])
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    triage2.main()
    written = {p for p in tmp_path.rglob("*") if p.is_file()} - before
    assert written
    assert all(p.is_relative_to(preview / "triage2") for p in written)
    result = json.loads((preview / "triage2" / "triage2.json").read_text(encoding="utf-8"))
    assert (result["survivors"], result["known_survivors"]) == (1, 1), result
    assert result["stage1_survivors"] == 2
    assert result["code"] == "synthetic"
    assert "2026-12-29" in result["note"]
    known = pd.read_csv(preview / "triage2" / "known_tces.csv")
    assert set(known["tic_id"]) == {7}
    assert set(known["known_table"]) == {"exofop_toi", "nea_pscomppars"}
    changed = pd.read_csv(preview / "triage2" / "differences.csv")
    assert changed["tic_id"].tolist() == [2, 7]
    assert len(list((preview / "triage2" / "survivors" / "figures").glob("*.png"))) == 1
    assert load_config("exploratory")["prereg2"]["known"]["list_file"] == "known_tces.csv"
    assert not (root / "triage").exists()
