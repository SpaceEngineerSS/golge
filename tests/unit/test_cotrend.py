"""Ensemble cotrending basis on synthetic data built for these tests."""

import numpy as np
import pandas as pd
import pytest

from golge.cotrend.basis import beta, fit, median_cross_correlation, pca, residual_matrix, sysrem

RNG = np.random.default_rng(21)
TIME = np.arange(0, 27, 200 / 86400)
TRENDS = np.vstack(
    [
        3e-3 * np.sin(2 * np.pi * TIME / 2.2),
        2e-3 * ((TIME % 13.7) / 13.7 - 0.5) ** 2 * 8,
    ]
)


def _stars(n: int) -> np.ndarray:
    amplitudes = RNG.normal(0, 1, (n, 2))
    flux = 1 + amplitudes @ TRENDS + RNG.normal(0, 1e-3, (n, TIME.size))
    flux[:, 3000:3300] = np.nan
    return flux


@pytest.mark.parametrize("builder", [sysrem, pca])
def test_basis_removes_shared_trends_and_keeps_a_masked_transit(builder: object) -> None:
    basis = builder(residual_matrix(list(_stars(60))), 2)  # type: ignore[operator]
    star = 1 + np.array([1.2, -0.8]) @ TRENDS + RNG.normal(0, 1e-3, TIME.size)
    transit = np.abs(TIME - 13.0) < 0.25
    star[transit] -= 2e-3
    residual = star / np.nanmedian(star) - 1
    corrected = residual - fit(basis, residual, exclude=np.abs(TIME - 13.0) < 0.5)
    outside = ~(np.abs(TIME - 13.0) < 0.5) & np.isfinite(corrected)
    # Cadences where the basis stars have no data cannot be corrected.
    assert np.isnan(corrected[3000:3300]).all()
    assert np.std(corrected[outside]) == pytest.approx(1e-3, rel=0.1)
    depth = np.median(corrected[outside]) - np.mean(corrected[transit])
    assert depth == pytest.approx(2e-3, rel=0.1)


def test_correction_lowers_cross_correlation_and_beta() -> None:
    stars = residual_matrix(list(_stars(80)))
    build, test = stars[:40], stars[40:]
    basis = pca(build, 2)
    corrected = np.vstack([row - fit(basis, row) for row in test])
    before = median_cross_correlation(TIME, test, 6.0, 100, 1)
    after = median_cross_correlation(TIME, corrected, 6.0, 100, 1)
    assert before > 0.5
    assert after < 0.2
    assert beta(TIME, test[0], [6.0, 9.0, 12.0]) > 2 * beta(TIME, corrected[0], [6.0, 9.0, 12.0])


def test_study_finds_two_components_and_a_minimum() -> None:
    from golge.config import load_config  # noqa: PLC0415
    from golge.cotrend.study import components, ladder, minimum_stars, retention  # noqa: PLC0415

    cfg = {
        **load_config("cotrend")["study"],
        "k_max": 4,
        "draws": 3,
        "ladder": [5, 20],
        "pairs": 60,
        "retention_stars": 2,
        "retention_hours": [6.0],
    }
    flux = _stars(70)
    build, held = residual_matrix(list(flux[:50])), residual_matrix(list(flux[50:]))
    _, chosen = components(TIME, build, held, cfg)
    assert chosen["pca"] == 2
    assert chosen["sysrem"] == 2
    steps = ladder(TIME, build, held, ("pca", 2), cfg)
    assert minimum_stars(steps, cfg) in (5, 20, None)
    assert set(steps["n_stars"]) == {5, 20, 50}
    kept = retention(TIME, build, flux[50:], ("pca", 2), cfg)
    assert set(kept["arm"]) == {"none", "unmasked", "masked"}
    assert kept["synthetic"].all()


def test_apply_corrects_a_sector_and_round_trips_a_basis(tmp_path: object) -> None:
    from pathlib import Path  # noqa: PLC0415

    from golge.cotrend.apply import bases_digest, cotrend_sector, load_bases, save_basis  # noqa: PLC0415

    directory = Path(str(tmp_path))
    vectors = TRENDS / np.sqrt(np.mean(TRENDS**2, axis=1))[:, None]
    save_basis(directory, (61, 4, 2), TIME, vectors, {"method": "pca", "k": 2})
    bases = load_bases(directory)
    assert set(bases) == {(61, 4, 2)}
    assert len(bases_digest(directory)) == 64
    star = 1 + np.array([1.5, 0.5]) @ TRENDS + RNG.normal(0, 1e-3, TIME.size)
    transit = np.abs(TIME - 13.0) < 0.25
    star[transit] -= 2e-3
    good = np.ones(TIME.size, dtype=bool)
    corrected, _ = cotrend_sector(
        star, TIME, good, bases[(61, 4, 2)], exclude=np.abs(TIME - 13.0) < 0.5
    )
    outside = ~(np.abs(TIME - 13.0) < 0.5)
    assert np.std(corrected[outside]) == pytest.approx(1e-3, rel=0.15)
    depth = np.median(corrected[outside]) - np.mean(corrected[transit])
    assert depth == pytest.approx(2e-3, rel=0.15)


def test_basis_matching_tolerates_barycentric_time_offsets() -> None:
    from golge.cotrend.apply import _matched  # noqa: PLC0415

    vectors = np.vstack([np.arange(TIME.size, dtype=float)])
    shifted = TIME[100:200] + 12.0 / 86400  # seconds, as between stars of one CCD
    matched = _matched((TIME, vectors), shifted)
    assert np.array_equal(matched[0], np.arange(100, 200, dtype=float))
    far_off = TIME[100:110] + 0.6 * 200 / 86400  # more than half a cadence away
    assert np.all(np.isnan(_matched((TIME, vectors), far_off + 1e3)))
    assert np.all(np.isfinite(_matched((TIME, vectors), far_off)))  # nearest neighbour


def test_ccd_sector_aligns_stars_by_cadence_number(tmp_path: object) -> None:
    """Two copies of the QLP fixture, the second with times shifted by 10 s (synthetic)."""
    from pathlib import Path  # noqa: PLC0415

    from astropy.io import fits  # noqa: PLC0415

    from golge.cotrend.study import load_ccd_sector  # noqa: PLC0415

    source = (
        Path(__file__).parents[1]
        / "fixtures"
        / ("hlsp_qlp_tess_ffi_s0013-0000000261136679_tess_v01_llc.fits")
    )
    first, second = Path(str(tmp_path)) / "a.fits", Path(str(tmp_path)) / "b.fits"
    first.write_bytes(source.read_bytes())
    with fits.open(source) as hdul:
        hdul[1].data["TIME"] = hdul[1].data["TIME"] + 10.0 / 86400
        hdul.writeto(second)
    with fits.open(source) as hdul:
        finite = int(np.isfinite(hdul[1].data["TIME"]).sum())
    time, flux = load_ccd_sector([str(first), str(second)])
    assert time.size == finite
    assert flux.shape == (2, finite)
    both = np.isfinite(flux).all(axis=0)
    assert both.sum() == np.isfinite(flux[0]).sum()


def test_study_parts_match_the_full_study(monkeypatch: pytest.MonkeyPatch) -> None:
    """Running retention first and the subsampling second changes no number."""
    from golge.config import load_config  # noqa: PLC0415
    from golge.cotrend import study  # noqa: PLC0415

    flux = _stars(70)
    monkeypatch.setattr(study, "load_ccd_sector", lambda _paths: (TIME, flux))
    cfg = {
        **load_config("cotrend")["study"],
        "k_max": 3,
        "draws": 2,
        "ladder": [5, 20],
        "pairs": 40,
        "held_out": 20,
        "retention_stars": 2,
        "retention_hours": [6.0],
    }
    full = study.study_ccd_sector([], cfg, "all")
    first = study.study_ccd_sector([], cfg, "retention")
    second = study.study_ccd_sector([], cfg, "ladder")
    assert "ladder" not in first
    assert "retention" not in second
    assert first["chosen"] == second["chosen"] == full["chosen"]
    assert first["method"] == second["method"] == full["method"]
    pd.testing.assert_frame_equal(first["retention"], full["retention"])
    pd.testing.assert_frame_equal(second["ladder"], full["ladder"])


def test_a_job_switch_decides_cotrending_whatever_the_configured_switch(tmp_path: object) -> None:
    from pathlib import Path  # noqa: PLC0415

    from golge.config import load_config  # noqa: PLC0415
    from golge.cotrend.apply import save_basis  # noqa: PLC0415
    from golge.search.pipeline import prepare_light_curve  # noqa: PLC0415
    from golge.search.stitch import StarLightCurve  # noqa: PLC0415

    directory = Path(str(tmp_path))
    vectors = TRENDS / np.sqrt(np.mean(TRENDS**2, axis=1))[:, None]
    save_basis(directory, (61, 4, 2), TIME, vectors, {"method": "pca", "k": 2})
    n = TIME.size
    lc = StarLightCurve(
        tic_id=1,
        time=TIME,
        flux=1 + np.array([1.5, 0.5]) @ TRENDS + RNG.normal(0, 1e-3, n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.full(n, 61),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 200.0),
        photometry={"QLP": "TGLC"},
        synthetic=True,
    )
    detrend_cfg = load_config("detrend")
    base = {"placements": {61: (4, 2)}}
    switch = {"enabled": True, "products": ["QLP"], "bases_path": str(directory)}
    _, _, off = prepare_light_curve(
        lc, {**base, "cotrend_apply": {**switch, "enabled": False}}, detrend_cfg
    )
    out, _, on = prepare_light_curve(lc, {**base, "cotrend_apply": switch}, detrend_cfg)
    assert off["cotrended"] == []
    assert on["cotrended"] == [61]
    assert out.synthetic
    assert np.nanstd(out.flux) < 0.5 * np.nanstd(lc.flux)


def test_diagnostic_jobs_carry_their_arm_and_need_bases(
    tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    import typer  # noqa: PLC0415

    from golge.cli import _cotrend_root, _diagnostic_jobs, _diagnostic_root  # noqa: PLC0415

    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    with pytest.raises(typer.BadParameter):
        _diagnostic_jobs([{"tic_id": 1, "config_hash": "h"}], "on")
    with pytest.raises(typer.BadParameter):
        _diagnostic_root("maybe")
    off = _diagnostic_jobs([{"tic_id": 1, "config_hash": "h"}], "off")[0]
    assert off["cotrend_apply"]["enabled"] is False
    assert off["config_hash"] not in ("h", "")
    assert (_cotrend_root() / "diagnostic" / "off").is_dir()
