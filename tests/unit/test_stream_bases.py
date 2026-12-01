"""Streaming bases for the gate and injection stars (operator decision 2026-11-16).

Data directories and star tables are made up here; the light curves are the
recorded QLP fixture and altered copies of it (synthetic).
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from astropy.io import fits

from golge.config import load_config
from golge.cotrend import stream_bases
from golge.cotrend.confirm import basis_job
from golge.data import compact
from golge.data.readers import FileProvenance

FIXTURE = (
    Path(__file__).parents[1]
    / "fixtures"
    / "hlsp_qlp_tess_ffi_s0013-0000000261136679_tess_v01_llc.fits"
)


def test_predicted_keys_take_qlp_sectors_without_an_earlier_product() -> None:
    selection = pd.DataFrame(
        {
            "tic_id": [1, 2],
            "observed_ccds": [[[10, 1, 2], [11, 1, 3], [40, 2, 2]], [[10, 1, 2]]],
            "products": [
                json.dumps({"QLP": [10, 11, 40], "TESS-SPOC": [11], "TGLC": []}),
                json.dumps({"QLP": [10], "TESS-SPOC": [], "TGLC": [10]}),
            ],
        }
    )
    keys = stream_bases.predicted_keys(selection, ["TESS-SPOC", "QLP", "TGLC"])
    assert keys == {(10, 1, 2): [1, 2], (40, 2, 2): [1]}
    assert stream_bases.order(keys) == [(10, 1, 2), (40, 2, 2)]


def test_status_and_too_few_stars(tmp_path: Path) -> None:
    bases, work = tmp_path / "bases", tmp_path / "work"
    key = (20, 1, 1)
    assert stream_bases.status(key, bases, work) == "pending"
    cfg = {"basis_min": 200}
    plan = pd.DataFrame({"tic_id": [1, 2, 3], "role": ["basis", "basis", "retention"]})
    fetched: list[int] = []

    def fetch(p: pd.DataFrame) -> pd.DataFrame:
        fetched.append(len(p))
        return p

    def run(_key: tuple[int, int, int], _sample: pd.DataFrame) -> dict[str, object]:
        raise AssertionError

    summary = stream_bases.build_key(key, (lambda _k: plan, fetch, run), cfg, work)
    assert summary["basis"] is False
    assert summary["n_basis"] == 2
    assert fetched == []  # nothing downloaded for a CCD-sector that cannot have a basis
    assert stream_bases.status(key, bases, work) == "none"
    (bases).mkdir()
    (bases / "s0021_c1_1.npz").write_bytes(b"")
    assert stream_bases.status((21, 1, 1), bases, work) == "basis"


def _star(tmp: Path, index: int) -> FileProvenance:
    rng = np.random.default_rng(index)
    name = FIXTURE.name.replace("0000000261136679", f"{900000000 + index:016d}")
    path = tmp / "cache" / "mast" / "qlp" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with fits.open(FIXTURE) as hdul:
        flux = hdul[1].data["SAP_FLUX"]
        hdul[1].data["SAP_FLUX"] = flux * np.float32(1 + 0.01 * rng.normal()) + np.float32(
            0.001
        ) * rng.normal(size=flux.size).astype(np.float32)
        hdul[0].header["TICID"] = 900000000 + index
        hdul.writeto(path)
    body = path.read_bytes()
    sha = hashlib.sha256(body).hexdigest()
    record = {
        "source_url": f"https://example.invalid/{name}",
        "sha256": sha,
        "retrieved_utc": "2026-11-16T00:00:00+00:00",
        "size_bytes": len(body),
    }
    path.with_name(name + ".provenance.json").write_text(json.dumps(record), encoding="utf-8")
    from datetime import datetime  # noqa: PLC0415

    return FileProvenance(
        path, record["source_url"], sha, datetime.fromisoformat(record["retrieved_utc"])
    )


def test_basis_job_is_identical_from_compact_tables_and_fits(tmp_path: Path) -> None:
    stars = [_star(tmp_path, i) for i in range(14)]
    basis, kept = stars[:10], stars[10:]
    cotrend = load_config("cotrend")
    cfg = {
        **cotrend["study"],
        **cotrend["confirm"],
        "basis_min": 5,
        "k": 2,
        "retention_hours": [6.0],
    }
    cadences, files = compact.write_ccd_sector((13, 3, 1), stars, tmp_path / "compact")
    outputs = {}
    for label, extra in (("fits", {}), ("compact", {"compact": [str(cadences), str(files)]})):
        job = {
            "sector": 13,
            "camera": 3,
            "ccd": 1,
            "basis_paths": [str(s.path) for s in basis],
            "retention_paths": [str(s.path) for s in kept],
            "cfg": cfg,
            "out_dir": str(tmp_path / label / "retention"),
            "bases_dir": str(tmp_path / label / "bases"),
            "config_hash": "test",
            **extra,
        }
        outputs[label] = basis_job(job)
    assert outputs["fits"] == {**outputs["compact"]}
    for name in ("s0013_c3_1_retention.parquet",):
        a = pd.read_parquet(tmp_path / "fits" / "retention" / name)
        b = pd.read_parquet(tmp_path / "compact" / "retention" / name)
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    if outputs["fits"]["basis"]:
        with (
            np.load(tmp_path / "fits" / "bases" / "s0013_c3_1.npz") as a,
            np.load(tmp_path / "compact" / "bases" / "s0013_c3_1.npz") as b,
        ):
            assert np.array_equal(a["vectors"], b["vectors"], equal_nan=True)
            assert np.array_equal(a["time"], b["time"])


def test_looked_up_files_are_released_only_when_recorded(tmp_path: Path) -> None:
    a, b = _star(tmp_path, 1), _star(tmp_path, 2)
    lookup = tmp_path / "lookup.parquet"
    pd.DataFrame(
        {"tic_id": [900000001], "sector": [13], "camera": [3], "ccd": [1], "obsid": ["x"]}
    ).to_parquet(lookup)
    deleted = stream_bases.release_looked_up(tmp_path, lookup, [13])
    assert deleted == [a.path.resolve()]
    assert b.path.exists()
    assert a.path.with_name(a.path.name + ".provenance.json").exists()


def test_a_decision_of_the_adoption_run_stands(tmp_path: Path) -> None:
    bases, work, adopt = tmp_path / "bases", tmp_path / "work", tmp_path / "adopt"
    key = (36, 2, 1)
    (adopt / "retention").mkdir(parents=True)
    (adopt / "retention" / "s0036_c2_1_summary.json").write_text("{}", encoding="utf-8")
    assert stream_bases.status(key, bases, work) == "pending"
    assert stream_bases.status(key, bases, [work, adopt]) == "none"


def test_option_b_policy_is_frozen_once_and_decides_small_ccd_sectors(tmp_path: Path) -> None:
    work, bases = tmp_path / "work", tmp_path / "bases"
    work.mkdir()
    needs = {(10, 1, 2): [1, 2, 3], (11, 1, 3): [4, 5], (40, 2, 2): [6, 7, 8, 9]}
    policy = stream_bases.freeze_policy(work, needs, 3)
    assert policy["build"] == ["s0010_c1_2", "s0040_c2_2"]
    again = stream_bases.freeze_policy(work, {**needs, (11, 1, 3): [4, 5, 10]}, 3)
    assert again == policy  # frozen: later counts do not change it
    assert stream_bases.policy_status((11, 1, 3), bases, work, policy) == "uncotrended"
    assert stream_bases.policy_status((10, 1, 2), bases, work, policy) == "pending"
    assert stream_bases.policy_status((99, 1, 1), bases, work, policy) == "uncotrended"
    assert stream_bases.policy_status((11, 1, 3), bases, work, None) == "pending"
    bases.mkdir()
    (bases / "s0011_c1_3.npz").write_bytes(b"")
    assert stream_bases.policy_status((11, 1, 3), bases, work, policy) == "basis"


def test_addendum_adds_build_keys_without_rewriting_the_policy(tmp_path: Path) -> None:
    assert stream_bases.load_policy(tmp_path) is None
    policy = stream_bases.freeze_policy(tmp_path, {(1, 1, 1): [1, 2, 3], (2, 1, 1): [4]}, 3)
    before = (tmp_path / "policy.json").read_bytes()
    first = stream_bases.freeze_addendum(tmp_path, "fold1", ["s0002_c1_1"], {"s0002_c1_1": 3}, 3)
    again = stream_bases.freeze_addendum(tmp_path, "fold1", ["s0009_c1_1"], {}, 3)
    assert again == first
    assert (tmp_path / "policy.json").read_bytes() == before
    merged = stream_bases.load_policy(tmp_path)
    assert merged is not None
    assert merged["build"] == sorted([*policy["build"], "s0002_c1_1"])
    assert merged["addenda"] == ["policy_fold1.json"]
    bases = tmp_path / "bases"
    assert stream_bases.policy_status((2, 1, 1), bases, tmp_path, merged) == "pending"
    assert stream_bases.policy_status((2, 1, 1), bases, tmp_path, policy) == "uncotrended"
