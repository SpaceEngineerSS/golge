"""Readiness, staged bases and per-star tags of the validation searches; tables made up here."""

from pathlib import Path

import pandas as pd

from golge.validation import run


def _segments() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tic_id": [1, 1, 1, 1],
            "source_product": ["QLP", "TESS-SPOC", "QLP", "TGLC"],
            "sector": [10, 10, 40, 41],
            "camera": [1, 1, 2, 3],
            "ccd": [2, 2, 3, 4],
            "synthetic": True,
        }
    )


def test_star_keys_are_its_stitched_qlp_sectors() -> None:
    keys = run.star_keys(_segments(), ["TESS-SPOC", "QLP", "TGLC"])
    assert keys == [(40, 2, 3)]  # sector 10 is TESS-SPOC, 41 has no QLP


def test_a_star_waits_until_every_key_is_decided(tmp_path: Path) -> None:
    bases, work = tmp_path / "bases", tmp_path / "work"
    keys = [(40, 2, 3), (41, 1, 1)]
    ready, states = run.readiness(keys, bases, [work])
    assert not ready
    bases.mkdir()
    (bases / "s0040_c2_3.npz").write_bytes(b"basis")
    (bases / "s0040_c2_3.json").write_text("{}", encoding="utf-8")
    (work / "retention").mkdir(parents=True)
    (work / "retention" / "s0041_c1_1_summary.json").write_text("{}", encoding="utf-8")
    ready, states = run.readiness(keys, bases, [work])
    assert ready
    assert states == {"s0040_c2_3": "basis", "s0041_c1_1": "none"}
    assert run.readiness([], bases, [work])[0]  # no QLP sector: ready at once


def test_staged_bases_and_tags(tmp_path: Path) -> None:
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    (source / "s0040_c2_3.npz").write_bytes(b"basis-a")
    (source / "s0040_c2_3.json").write_text("{}", encoding="utf-8")
    copied = run.stage_bases([(40, 2, 3), (41, 1, 1)], source, target)
    assert sorted(p.name for p in copied) == ["s0040_c2_3.json", "s0040_c2_3.npz"]
    assert run.stage_bases([(40, 2, 3)], source, target) == []  # already staged
    assert not list(target.glob("*.partial"))
    tag = run.bases_tag([(40, 2, 3), (41, 1, 1)], target)
    assert tag == run.bases_tag([(41, 1, 1), (40, 2, 3)], target)
    (target / "s0040_c2_3.npz").write_bytes(b"basis-b")
    assert run.bases_tag([(40, 2, 3), (41, 1, 1)], target) != tag


def test_qlp_stars_wait_for_the_frozen_policy(tmp_path: Path) -> None:
    bases, work = tmp_path / "bases", tmp_path / "work"
    keys = [(41, 1, 1)]
    assert not run.readiness(keys, bases, [work])[0]
    policy = {"build": [], "min_stars": 3}
    ready, states = run.readiness(keys, bases, [work], policy)
    assert ready
    assert states == {"s0041_c1_1": "uncotrended"}
    built = {"build": ["s0041_c1_1"], "min_stars": 3}
    assert not run.readiness(keys, bases, [work], built)[0]
