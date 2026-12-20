"""Tests of the follow-up steps (docs/reports/p3-vetting.md, Part D). All data synthetic."""

from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits

from golge.config import load_config
from golge.followup import archives, arrays, coverage, ctoi, periods, prf
from golge.vetting.aliases import Series

CFG = dict(load_config("exploratory")["followup"])
SYNTHETIC = True


def lightcurve(
    times: np.ndarray, dips: list[tuple[float, float]], t14: float, noise: float
) -> pd.DataFrame:
    """Return a synthetic points table with box dips (time, depth)."""
    rng = np.random.default_rng(7)
    flux = 1.0 + rng.normal(0.0, noise, len(times))
    for t, depth in dips:
        flux[np.abs(times - t) <= 0.5 * t14] -= depth
    return pd.DataFrame(
        {
            "time_btjd": times,
            "flux_norm": flux,
            "quality": np.zeros(len(times), int),
            "sector": 1,
            "synthetic": SYNTHETIC,
        }
    )


def test_a_second_event_is_found_and_matches() -> None:
    t14, depth = 0.16, 0.008
    times = np.arange(0.0, 20.0, 200.0 / 86400.0)
    series = Series.of(lightcurve(times, [(5.0, depth), (15.0, depth)], t14, 5e-4))
    found = coverage.scan(series, t14, CFG["scan_step_t14"])
    events = coverage.events(found, 5.0, t14, depth, 1e-4, CFG)
    assert len(events) == 1
    assert events.loc[0, "time_btjd"] == pytest.approx(15.0, abs=0.05)
    assert bool(events.loc[0, "matches"])


def test_a_long_dip_does_not_match() -> None:
    t14, depth = 0.16, 0.008
    times = np.arange(0.0, 20.0, 200.0 / 86400.0)
    series = Series.of(lightcurve(times, [(15.0, depth)], 4.0 * t14, 5e-4))
    found = coverage.scan(series, t14, CFG["scan_step_t14"])
    events = coverage.events(found, 5.0, t14, depth, 1e-4, CFG)
    assert len(events) == 1
    assert not bool(events.loc[0, "matches"])


def test_flat_data_are_covered_and_gaps_are_not() -> None:
    t14, depth = 0.16, 0.008
    times = np.concatenate(
        [np.arange(0.0, 5.0, 200.0 / 86400.0), np.arange(8.0, 10.0, 200.0 / 86400.0)]
    )
    series = Series.of(lightcurve(times, [], t14, 5e-4))
    found = coverage.scan(series, t14, CFG["scan_step_t14"])
    hit = coverage.covered(found, depth, CFG)
    spans = coverage.intervals(found.centre[hit], 0.5 * CFG["scan_step_t14"] * t14)
    assert len(spans) == 2
    assert spans[0][0] < 0.5
    assert spans[0][1] > 4.5
    assert spans[1][0] > 7.5
    assert not any(a < 6.5 < b for a, b in spans)


def test_the_grid_step_keeps_predicted_times_within_a_fraction_of_t14() -> None:
    grid = periods.grid(1.0, 3000.0, 0.16, 1000.0, 0.25)
    step = np.log(grid[1] / grid[0])
    assert step * 1000.0 == pytest.approx(0.25 * 0.16, rel=1e-6)
    assert grid[0] == pytest.approx(1.0)
    assert grid[-1] >= 3000.0


def test_covered_spans_exclude_the_right_periods() -> None:
    t0, t14 = 100.0, 0.16
    grid = periods.grid(10.0, 200.0, t14, 150.0, 0.25)
    pad = 0.5 * np.log(grid[1] / grid[0])
    excluded = periods.exclude(grid, t0, [(149.9, 150.1)], pad)
    for p in (50.0, 25.0, 16.6667, 12.5):
        assert excluded[np.argmin(np.abs(grid - p))], p
    assert not excluded[np.argmin(np.abs(grid - 60.0))]
    assert not excluded[np.argmin(np.abs(grid - 33.0))]


def test_a_span_containing_the_event_excludes_nothing() -> None:
    grid = periods.grid(10.0, 200.0, 0.16, 150.0, 0.25)
    assert not periods.exclude(grid, 100.0, [(99.0, 101.0)], 0.0).any()


def test_folding_finds_the_dip_at_its_period_only() -> None:
    t0, t14, period = 0.0, 0.16, 37.0
    rng = np.random.default_rng(3)
    time = np.sort(rng.uniform(100.0, 2000.0, 20000))
    flux = 1.0 + rng.normal(0.0, 0.002, len(time))
    phase = ((time - t0 + 0.5 * period) % period) - 0.5 * period
    flux[np.abs(phase) <= 0.5 * t14] -= 0.008
    grid = periods.grid(20.0, 60.0, t14, 2000.0, 0.25)
    folded = periods.fold(grid, time, flux, np.full(len(time), 0.002), t0, t14)
    depth = 1.0 - folded.mean
    at = int(np.argmin(np.abs(grid - period)))
    assert depth[at] == pytest.approx(0.008, abs=0.001)
    assert folded.count[at] > 10
    away = np.abs(grid - period) > 0.5
    assert np.nanmax(depth[away] / folded.error[away]) < 0.5 * depth[at] / folded.error[at]


def test_allowed_ranges_and_their_mass() -> None:
    grid = np.geomspace(1.0, 100.0, 101)
    excluded = (grid > 5.0) & (grid < 20.0)
    samples = np.concatenate([np.full(30, 2.0), np.full(50, 10.0), np.full(20, 50.0)])
    ranges = periods.allowed_ranges(grid, excluded, samples)
    assert len(ranges) == 2
    assert ranges["mass"].tolist() == pytest.approx([0.3, 0.2])
    assert ranges["mass_allowed"].tolist() == pytest.approx([0.6, 0.4])
    assert periods.sample_mass(grid, excluded, samples) == pytest.approx(0.5)


def test_times_convert_to_btjd() -> None:
    assert archives.gaia_to_btjd(np.array([2457000.0 - archives.GAIA_ZERO]))[0] == pytest.approx(
        0.0, abs=5e-4
    )
    where = SkyCoord(10.0 * u.deg, 20.0 * u.deg)
    hjd = archives.hjd_utc_to_btjd(np.array([2460000.0]), where)[0] + archives.BTJD_ZERO
    assert hjd - 2460000.0 == pytest.approx(0.0, abs=0.01)


def test_wasp_names_and_pages() -> None:
    assert archives.wasp_position("1SWASP J063032.79+294020.4") == pytest.approx(
        (97.636625, 29.672333), abs=1e-5
    )
    assert archives.wasp_position("1SWASP J000000.00-012030.0") == pytest.approx(
        (0.0, -1.341667), abs=1e-5
    )
    page = '<a href="/csv?object=1SWASP%20J063032.79%2B294020.4">x</a><a href="/csv?object=1SWASP%20J063032.79%2B294020.4">y</a>'
    assert archives.wasp_objects(page) == ["1SWASP J063032.79+294020.4"]


def test_wasp_fits_keeps_tamuz_corrected_points() -> None:
    columns = [
        fits.Column(name="TMID", format="J", array=np.array([1000, 2000, 3000])),
        fits.Column(name="TAMFLUX2", format="E", array=np.array([100.0, 101.0, 0.0])),
        fits.Column(name="FLAG", format="I", array=np.array([32, 0, 32])),
        fits.Column(name="IMAGEID", format="18A", array=np.array(["102000", "141000", "102000"])),
    ]
    table = fits.BinTableHDU.from_columns(columns, name="PHOTOMETRY")
    buffer = BytesIO()
    fits.HDUList([fits.PrimaryHDU(), table]).writeto(buffer)
    read = archives.read_wasp(buffer.getvalue(), SkyCoord(10.0 * u.deg, 20.0 * u.deg), 32)
    assert read["good"].tolist() == [True, False, False]
    assert read["cut"].tolist()[2] == archives.NO_FLUX
    assert read["group"].tolist() == ["camera 102", "camera 141", "camera 102"]


def test_ztf_cuts_in_documented_order() -> None:
    rows = [
        "oid,hjd,mag,catflags,filtercode,chi,limitmag",
        "1,2460000.5,12.6,0,zr,1.0,20.0",
        "1,2460001.5,12.7,0,zr,1.0,20.0",
        "2,2460000.5,14.0,0,zg,1.0,20.0",
        "2,2460001.5,14.0,32768,zg,1.0,20.0",
        "2,2460002.5,14.0,0,zg,7.5,20.0",
        "2,2460003.5,14.5,0,zg,1.0,14.2",
    ]
    read = archives.read_ztf("\n".join(rows), SkyCoord(10.0 * u.deg, 20.0 * u.deg), 4.0, 13.2)
    assert read["cut"].tolist() == [
        "light curve brighter than 13.2 mag (saturation)",
        "light curve brighter than 13.2 mag (saturation)",
        archives.KEPT,
        "catflags not 0",
        "chi above 4",
        "fainter than limitmag",
    ]


def test_outliers_are_cut_but_never_a_point_as_deep_as_the_event() -> None:
    rng = np.random.default_rng(5)
    flux = 1.0 + rng.normal(0.0, 0.001, 200)
    flux[10], flux[20], flux[30] = 0.992, 0.2, 1.3
    frame = archives.points(np.arange(200.0), flux, "a", [])
    cleaned = archives.clean(frame, 0.008, 5.0)
    assert bool(cleaned["good"].iloc[10])
    assert cleaned["cut"].iloc[20] == archives.OUTLIER
    assert cleaned["cut"].iloc[30] == archives.OUTLIER
    assert archives.cut_counts(cleaned) == {"kept": 198, archives.OUTLIER: 2}
    assert len(archives.prepare(cleaned, 0.5, removed_too=True)) == 200


def test_readers_keep_only_good_points() -> None:
    text = (
        "# synthetic\nbjd,mag,mag_err,limit,flux,flux_err,quality,detected,camera,image_num,curve,field,band,aperture\n"
        "2460000.5,14,0.01,16,10.0,0.1,0,1,bA,1,0,F,g,1.5\n2460001.5,14,0.01,16,10.0,0.1,64,1,bA,2,0,F,g,1.5\n"
    )
    table = archives.read_asassn(text)
    assert table["good"].tolist() == [True, False]
    assert table["time_btjd"].iloc[0] == pytest.approx(3000.5)


def test_red_noise_is_one_for_white_noise_and_larger_for_trends() -> None:
    rng = np.random.default_rng(11)
    time = np.sort(rng.uniform(0.0, 100.0, 5000))
    white = rng.normal(0.0, 0.01, len(time))
    assert archives.red_noise(time, white, 0.01, 0.5) == pytest.approx(1.0, abs=0.15)
    trend = white + 0.01 * np.sin(time / 3.0)
    assert archives.red_noise(time, trend, 0.01, 0.5) > 3.0
    frame = pd.DataFrame({"time_btjd": time, "flux": 1.0 + white, "group": "a", "good": True})
    prepared = archives.prepare(frame, 0.5)
    assert prepared["sigma"].iloc[0] == pytest.approx(0.01, rel=0.1)


def test_prepare_reads_text_and_missing_values() -> None:
    frame = pd.DataFrame(
        {
            "time_btjd": ["1.0", "2.0", "3.0", "x"],
            "flux": ["10.0", None, "10.0", "10.0"],
            "group": "a",
            "good": [True, True, None, True],
        },
        dtype=object,
    )
    prepared = archives.prepare(frame, 0.5)
    assert prepared["time_btjd"].tolist() == [1.0]
    assert prepared["flux"].tolist() == [1.0]
    assert archives.prepare(pd.DataFrame(columns=archives.COLUMNS), 0.5).empty


def gaussian_model(width: float) -> np.ndarray:
    """Return a synthetic supersampled PRF (Gaussian) with the SPOC models' layout."""
    samples = np.arange(prf.SUPPORT_PIXELS * prf.SAMPLES_PER_PIXEL) - prf.CENTRE_SAMPLE
    x = samples / prf.SAMPLES_PER_PIXEL
    image = np.exp(-0.5 * (x[:, None] ** 2 + x[None, :] ** 2) / width**2)
    return np.asarray(image / image[:: prf.SAMPLES_PER_PIXEL, :: prf.SAMPLES_PER_PIXEL].sum())


def test_render_conserves_flux_and_centres_the_star() -> None:
    model = gaussian_model(0.8)
    image = prf.render(model, (15, 15), 7.3, 6.6)
    assert image.sum() == pytest.approx(1.0, abs=0.01)
    rows, cols = np.indices(image.shape)
    assert (image * cols).sum() / image.sum() == pytest.approx(7.3, abs=0.05)
    assert (image * rows).sum() / image.sum() == pytest.approx(6.6, abs=0.05)


def test_interpolation_between_grid_models() -> None:
    a, b = gaussian_model(0.8), gaussian_model(1.2)
    models = [prf.Model(r, c, a if c == 0 else b) for r in (0.0, 100.0) for c in (0.0, 100.0)]
    mid = prf.interpolate(models, 50.0, 50.0)
    assert np.allclose(mid, 0.5 * (a + b))
    assert np.allclose(prf.interpolate(models, 50.0, -10.0), a)


def two_star_images(share_target: float) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Return synthetic out- and in-event images of two stars 0.7 pixel apart."""
    model = gaussian_model(0.9)
    stars = [prf.render(model, (15, 15), 7.0, 7.0), prf.render(model, (15, 15), 7.6, 7.35)]
    out_image = 10000.0 * stars[0] + 500.0 * stars[1] + 20.0
    drop = 80.0
    in_image = out_image - drop * share_target * stars[0] - drop * (1 - share_target) * stars[1]
    return out_image, in_image, stars


@pytest.mark.parametrize(
    ("share", "where"), [(1.0, "on the target"), (0.0, "on the neighbour"), (0.5, "shared")]
)
def test_shares_and_the_verdict(share: float, where: str) -> None:
    out_image, in_image, stars = two_star_images(share)
    weight = np.ones_like(out_image)
    mask = np.ones(out_image.shape, dtype=bool)
    fit_out, fit_in = (
        prf.fit_fluxes(out_image, weight, stars, mask),
        prf.fit_fluxes(in_image, weight, stars, mask),
    )
    s_t, s_n, total = prf.shares(fit_out.fluxes - fit_in.fluxes)
    assert s_t == pytest.approx(share, abs=1e-6)
    assert s_n == pytest.approx(1.0 - share, abs=1e-6)
    assert prf.verdict(s_t, 0.05, total, 1.0, CFG) == where
    assert prf.verdict(s_t, 0.5, total, 1.0, CFG) == "not decided"


def test_the_shift_is_recovered() -> None:
    model = gaussian_model(0.9)
    image = 5000.0 * prf.render(model, (15, 15), 7.25, 6.85) + 10.0
    shift = prf.fit_shift(
        image, np.ones_like(image), model, [(7.0, 7.0)], np.ones(image.shape, bool), 1.0
    )
    assert shift == pytest.approx((0.25, -0.15), abs=0.02)


def test_the_draft_row_follows_the_template() -> None:
    columns = [str(c) for c in CFG["ctoi_columns"]]
    text = ctoi.draft(
        columns,
        {
            "target": "TIC1.01",
            "flag": "newctoi",
            "epoch": ctoi.cell(2460630.68, 3),
            "notes": "synthetic",
        },
        ["DRAFT"],
    )
    lines = text.splitlines()
    assert lines[0] == "\\ DRAFT"
    assert lines[1].split("|") == columns
    row = dict(zip(columns, lines[2].split("|"), strict=True))
    assert row["epoch"] == "2460630.680"
    assert row["period"] == ""
    assert ctoi.cell(float("nan"), 2) == ""
    with pytest.raises(ValueError, match="not template columns"):
        ctoi.row(columns, {"planet_name": "x"})
    with pytest.raises(ValueError, match="notes exceed"):
        ctoi.row(columns, {"notes": "x" * 121})


def test_the_arrays_behind_the_figures_are_saved_and_read_back(tmp_path: Path) -> None:
    rng = np.random.default_rng(3)
    samples = {"period": rng.uniform(30.0, 300.0, 50), "k": rng.uniform(0.05, 0.2, 50)}
    arrays.write_samples(tmp_path, samples)
    back = pd.read_parquet(tmp_path / arrays.SAMPLES)
    assert list(back.columns) == ["period", "k"]
    np.testing.assert_allclose(back["period"], samples["period"])
    with pytest.raises(ValueError, match="unequal length"):
        arrays.write_samples(tmp_path, {"period": np.ones(3), "k": np.ones(2)})

    grid = np.geomspace(10.0, 100.0, 7)
    excluded = {"TESS": grid < 20.0, "Gaia DR4": grid > 80.0}
    judged = {name: {"Gaia DR4": np.zeros(7, bool)} for name in ("tested", "found")}
    table = arrays.grid_table(
        grid,
        excluded,
        tested=judged["tested"],
        found=judged["found"],
        depth={"Gaia DR4": np.full(7, 1e-3)},
        error={"Gaia DR4": np.full(7, 2e-4)},
    )
    arrays.write_grid(tmp_path, table)
    back = pd.read_parquet(tmp_path / arrays.GRID)
    assert back["excluded_TESS"].tolist() == excluded["TESS"].tolist()
    assert back["excluded_Gaia_DR4"].sum() == int(excluded["Gaia DR4"].sum())
    assert {"tested_Gaia_DR4", "found_Gaia_DR4", "depth_Gaia_DR4", "error_Gaia_DR4"} <= set(back)
    with pytest.raises(ValueError, match="does not match the grid"):
        arrays.grid_table(
            grid, {"TESS": np.zeros(3, bool)}, tested={}, found={}, depth={}, error={}
        )


def test_the_prf_images_hold_the_fitted_model_and_its_residual(tmp_path: Path) -> None:
    shape = (9, 9)
    model = np.exp(-0.5 * (np.subtract.outer(np.arange(-7, 8), 0.0) ** 2)[:, None] / 2.0)
    model = model * model.T
    stars = [prf.render(model, shape, 4.0, 4.0), prf.render(model, shape, 6.0, 3.0)]
    fit_out = prf.Fit(np.array([100.0, 30.0]), 2.0, 1.0)
    fit_in = prf.Fit(np.array([99.0, 30.0]), 2.0, 1.0)
    out_image = arrays.model_image(stars, fit_out)
    in_image = arrays.model_image(stars, fit_in)
    np.testing.assert_allclose(out_image, 100.0 * stars[0] + 30.0 * stars[1] + 2.0)
    images = arrays.prf_images(
        out_image,
        in_image,
        stars,
        (fit_out, fit_in),
        mask=np.ones(shape, bool),
        weight=np.ones(shape),
    )
    np.testing.assert_allclose(images["residual_out"], 0.0, atol=1e-12)
    np.testing.assert_allclose(images["difference"], stars[0])
    arrays.write_prf(tmp_path, images, {"SHARETGT": 1.0, "NSTARS": 2})
    back, header = arrays.read_prf(tmp_path)
    assert set(back) == set(arrays.PRF_IMAGES)
    np.testing.assert_allclose(back["model_out"], images["model_out"])
    assert header["SHARETGT"] == 1.0
    assert header["NSTARS"] == 2
    with pytest.raises(ValueError, match="longer than 8"):
        arrays.write_prf(tmp_path, images, {"share_target": 1.0})
    arrays.write_bootstrap(tmp_path, [0.9, 1.1], [20.0, 21.0])
    assert len(pd.read_parquet(tmp_path / arrays.BOOTSTRAP)) == 2


def test_union_days_counts_a_day_covered_by_two_products_once() -> None:
    # Two products of one sector cover the same days: the union, not the sum.
    spoc = [(0.0, 10.0), (12.0, 20.0)]
    qlp = [(5.0, 15.0)]
    assert coverage.union_days(spoc + qlp) == pytest.approx(20.0)
    assert coverage.union_days([]) == 0.0
    assert coverage.union_days([(3.0, 4.0), (0.0, 1.0)]) == pytest.approx(2.0)
