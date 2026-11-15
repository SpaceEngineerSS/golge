"""The ADR 0005 chain's entry points, run on a data directory built here, without network.

Every MAST, AWS and TIC call is replaced by a fake, so the commands run end to
end and load every configuration key they use. The light curves stand in for
real ones and carry no flux; nothing here is a measurement.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner

from golge import cli
from golge.campaign import jobs
from golge.cotrend import confirm, preflight, sample
from golge.cotrend.preflight import missing

FIELDS = {
    "fields": [
        {
            "name": "south_cvz",
            "ra_deg": 90.0,
            "dec_deg": -66.6,
            "ccd_sectors": [[61, 4, 2], [87, 4, 2]],
        },
        {
            "name": "field1",
            "ra_deg": 30.0,
            "dec_deg": 20.0,
            "ccd_sectors": [[10, 1, 1], [60, 2, 3]],
        },
    ]
}


def _fake_tile_query(
    sectors: list[int], _cache: Path, _pause: float
) -> Callable[..., pd.DataFrame]:
    def query(_ra: float, dec: float, _radius: float) -> pd.DataFrame:
        base = 1000 if dec < 0 else 2000
        return pd.DataFrame(
            [
                {
                    "tic_id": base + i,
                    "ra_deg": 90.0 if dec < 0 else 30.0,
                    "dec_deg": -66.6 if dec < 0 else 20.0,
                    "sector": s,
                    "obsid": f"{base + i}-{s}",
                    "field": "tile",
                }
                for i in range(30)
                for s in sectors
            ]
        )

    return query


def _fake_header_ccds(
    rows: pd.DataFrame, path: Path, _pause: float, _threads: int = 1
) -> pd.DataFrame:
    placement = {s: (c, d) for f in FIELDS["fields"] for s, c, d in f["ccd_sectors"]}
    found = pd.DataFrame(
        {
            "tic_id": rows["tic_id"].astype(int).to_numpy(),
            "sector": rows["sector"].astype(int).to_numpy(),
            "camera": [placement[int(s)][0] for s in rows["sector"]],
            "ccd": [placement[int(s)][1] for s in rows["sector"]],
            "obsid": rows["obsid"].astype(str).to_numpy(),
            "tmag": [11.0 if int(t) % 2 else 12.5 for t in rows["tic_id"]],
        }
    )
    table = pd.concat([pd.read_parquet(path), found]) if path.is_file() else found
    table.drop_duplicates("obsid").to_parquet(path, index=False)
    return found[["tic_id", "sector", "camera", "ccd"]]


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    cotrend = tmp_path / "campaigns" / "cotrend"
    (cotrend / "confirm").mkdir(parents=True)
    (cotrend / "stage1b").mkdir()
    (cotrend / "confirm" / "fields.json").write_text(json.dumps(FIELDS), encoding="utf-8")
    pd.DataFrame({"tic_id": [1001]}).to_parquet(cotrend / "sample.parquet")
    pd.DataFrame({"tic_id": [2001]}).to_parquet(cotrend / "stage1b" / "sample.parquet")
    monkeypatch.setattr(confirm, "tile_query", _fake_tile_query)
    monkeypatch.setattr(sample, "header_ccds", _fake_header_ccds)
    monkeypatch.setattr(sample, "fetch_sample", lambda plan, *_a: plan.assign(path="synthetic"))
    monkeypatch.setattr(cli, "_ingest_test_stars", lambda *_a: None)
    monkeypatch.setattr(jobs, "stellar_table", lambda *_a: pd.DataFrame())
    return cotrend / "confirm"


def test_c01_sample_runs_end_to_end_without_network(data: Path) -> None:
    result = CliRunner().invoke(cli.app, ["cotrend-confirm-sample"])
    assert result.exit_code == 0, result.output
    tests = pd.read_parquet(data / "test_stars.parquet")
    assert not {1001, 2001} & set(tests["tic_id"])
    selection = pd.read_parquet(data / "stars" / "selection.parquet")
    assert set(selection["group"]) == {"south_cvz", "field1"}
    plan = pd.read_parquet(data / "sample.parquet")
    assert not set(plan["tic_id"]) & set(tests["tic_id"])
    assert set(plan["role"]) <= {"basis", "retention"}


def test_the_chain_preflight_passes_on_the_repository_configuration() -> None:
    assert missing() == []


def test_the_preflight_names_a_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    real = preflight.load_config

    def without_tile(name: str) -> dict[str, Any]:
        cfg = real(name)
        if name == "runtime":
            cfg = {
                **cfg,
                "cotrend": {k: v for k, v in cfg["cotrend"].items() if k != "cone_tile_deg"},
            }
        return cfg

    monkeypatch.setattr(preflight, "load_config", without_tile)
    assert missing() == ["configs/runtime.toml [cotrend] cone_tile_deg"]


def test_adoption_refuses_without_a_pass_and_without_pilot_qlp_sectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    confirm_dir = tmp_path / "campaigns" / "cotrend" / "confirm"
    confirm_dir.mkdir(parents=True)
    report = confirm_dir / "confirm_report.json"
    report.write_text(json.dumps({"verdict": "fail"}), encoding="utf-8")
    refused = CliRunner().invoke(cli.app, ["cotrend-adopt-sample"])
    assert refused.exit_code == 3
    assert "not adopted" in refused.output
    report.write_text(json.dumps({"verdict": "pass"}), encoding="utf-8")
    pilot = tmp_path / "campaigns" / "pilot"
    pilot.mkdir(parents=True)
    pd.DataFrame(
        {
            "tic_id": [1],
            "ra_deg": [10.0],
            "dec_deg": [20.0],
            "observed_ccds": [[[61, 4, 2]]],
            "selected": [True],
        }
    ).to_parquet(pilot / "selection.parquet")
    empty = CliRunner().invoke(cli.app, ["cotrend-adopt-sample"])
    assert empty.exit_code == 1
    assert "golge reingest" in empty.output
