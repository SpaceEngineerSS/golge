"""Tests of the paper's TIKE file list (scripts/paper_tike_files.py). All files synthetic."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import paper_tike_files


def touch(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_list_holds_the_stars_and_tables_and_nothing_else(tmp_path: Path) -> None:
    touch(tmp_path / "campaigns/campaign-7/selection.parquet")
    touch(
        tmp_path / "previews/campaign-7/triage/triage_tces.csv",
        "tic_id,survives\n11,True\n12,False\n",
    )
    touch(
        tmp_path / "previews/campaign-7@abc/second_look/second_look.csv",
        'tic_id,second_look_neighbour_tics\n13,"[14, 15]"\n',
    )
    touch(tmp_path / "previews/campaign-7@abc/second_look/figures/a.png")
    for tic in (11, 12, 13, 14):
        touch(tmp_path / f"campaigns/campaign-7/lightcurves/tic{tic}_points.parquet")
    touch(tmp_path / "previews/vetting@x/99/vetting.json")
    touch(tmp_path / "cache/tesscut/tic99_s0001_15px.fits")
    touch(tmp_path / "cache/tesscut/tic98_s0001_15px.fits")
    touch(tmp_path / "campaigns/gate/fits/sealed.parquet")
    listed = paper_tike_files.listing(tmp_path)
    assert "campaigns/campaign-7/lightcurves/tic11_points.parquet" in listed
    assert "campaigns/campaign-7/lightcurves/tic12_points.parquet" not in listed
    assert "campaigns/campaign-7/lightcurves/tic14_points.parquet" in listed
    assert "cache/tesscut/tic99_s0001_15px.fits" in listed
    assert "cache/tesscut/tic98_s0001_15px.fits" not in listed
    assert not any(p.endswith(".png") or "gate" in p for p in listed)
