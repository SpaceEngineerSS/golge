"""The artefact measures of the triage report; every light curve here is synthetic."""

import numpy as np
import pandas as pd
import pytest

from golge.campaign.artefacts import (
    MEASURED,
    NOT_MEASURED,
    background_excursion,
    basis_state,
    event_artefacts,
    flux_shape,
    orbit_position,
)
from golge.campaign.explore import (
    PROPOSED_REASONS,
    TRIAGE_REASONS,
    active_reasons,
    campaign_config,
    preview_dir,
    same_time_triage,
    triage_reasons,
)

CFG = campaign_config("campaign-2")["triage"]
CADENCE = 1800.0 / 86400.0  # the 30-minute cadence
T0 = 2000.0 + 400.5 * CADENCE  # between two cadences: a one-hour event holds two
HOUR = 1.0 / 24.0


def series(seed: int = 3) -> tuple[np.ndarray, np.random.Generator]:
    return 2000.0 + np.arange(800) * CADENCE, np.random.default_rng(seed)


def test_a_background_spike_of_two_cadences_is_measured_against_the_local_scatter() -> None:
    time, rng = series()
    background = 100.0 + 0.5 * (time - T0) + rng.normal(0.0, 0.2, time.size)  # a ramp, 0.2 % noise
    quiet = background_excursion(time, background, T0, HOUR, CFG["background_excursion"])
    assert quiet["state"] == MEASURED
    assert abs(quiet["sigma"]) < CFG["background_excursion"]["min_sigma"]
    assert not quiet["flag"]
    spiked = background.copy()
    spiked[np.abs(time - T0) <= 0.5 * HOUR] += 3.0  # +3 % on the two cadences of the event
    found = background_excursion(time, spiked, T0, HOUR, CFG["background_excursion"])
    assert found["flag"]
    assert found["sigma"] > 10.0
    assert found["fraction"] == pytest.approx(0.03, abs=0.01)
    # A dip of the background is an excursion too, with its sign.
    dipped = background.copy()
    dipped[np.abs(time - T0) <= 0.5 * HOUR] -= 3.0
    assert background_excursion(time, dipped, T0, HOUR, CFG["background_excursion"])["sigma"] < -10


def test_a_background_without_neighbours_or_scatter_is_not_measured() -> None:
    time, _ = series()
    flat = np.full(time.size, 100.0)
    assert background_excursion(time, flat, T0, HOUR, CFG["background_excursion"])["state"] == (
        NOT_MEASURED
    )
    few = np.abs(time - T0) < 2 * HOUR
    result = background_excursion(time[few], flat[few], T0, HOUR, CFG["background_excursion"])
    assert result == {
        "state": NOT_MEASURED,
        "sigma": pytest.approx(float("nan"), nan_ok=True),
        "fraction": pytest.approx(float("nan"), nan_ok=True),
        "flag": False,
    }


def box(time: np.ndarray, depth: float, duration: float) -> np.ndarray:
    return np.where(np.abs(time - T0) <= 0.5 * duration, -depth, 0.0)


def test_a_transit_has_no_overshoot_and_a_dip_with_a_rebound_has_one() -> None:
    time, rng = series()
    noise = rng.normal(0.0, 0.001, time.size)
    duration, depth = 4 * HOUR, 0.01
    transit = 1.0 + box(time, depth, duration) + noise
    clean = flux_shape(time, transit, (T0, duration, depth), CFG["flux_shape"])
    assert clean["state"] == MEASURED
    assert clean["dip"] == pytest.approx(depth, rel=0.1)
    assert abs(clean["overshoot_ratio"]) < 0.2
    assert clean["spike_ratio"] < CFG["adjacent_brightening"]["min_ratio"]
    after = (time - T0 > 0.5 * duration) & (time - T0 <= 1.5 * duration)
    rebound = transit + np.where(after, depth, 0.0)
    found = flux_shape(time, rebound, (T0, duration, depth), CFG["flux_shape"])
    assert found["overshoot_ratio"] == pytest.approx(1.0, abs=0.15)
    assert found["overshoot_sigma"] > CFG["overshoot"]["min_sigma"]
    assert abs(found["before_ratio"]) < 0.2


def test_a_single_bright_cadence_beside_the_event_is_the_spike() -> None:
    time, rng = series()
    depth = 0.005
    flux = 1.0 + box(time, depth, HOUR) + rng.normal(0.0, 0.001, time.size)
    beside = int(np.argmin(np.abs(time - (T0 + 1.0 * HOUR))))
    flux[beside] += 0.035
    found = flux_shape(time, flux, (T0, HOUR, depth), CFG["flux_shape"])
    assert found["spike_sigma"] > 20
    assert found["spike_ratio"] == pytest.approx(7.0, abs=0.7)


def test_the_orbit_position_counts_from_the_last_gap() -> None:
    time = np.concatenate([np.arange(0.0, 12.0, 0.02), np.arange(13.5, 26.0, 0.02)])
    where = orbit_position(time, 18.3, 0.5)
    assert where["from_start"] == pytest.approx(4.8, abs=0.01)
    assert where["to_end"] == pytest.approx(25.98 - 18.3, abs=0.01)
    assert 0.0 < where["phase"] < 1.0
    assert np.isnan(orbit_position(time, 12.7, 0.5)["from_start"])  # in the gap
    assert np.isnan(orbit_position(np.empty(0), 1.0, 0.5)["phase"])


def test_the_basis_state_is_read_from_the_search_summary() -> None:
    summary = {"cotrended_sectors": [44, 45], "uncotrended_sectors": [72]}
    assert basis_state(44, "QLP", summary) == "basis"
    assert basis_state(72, "QLP", summary) == "no basis"
    assert basis_state(26, "TESS-SPOC", summary) == "not cotrended product (TESS-SPOC)"
    assert basis_state(26, "QLP", None) == "unknown"


def star_points(*, spike_in: str | None, background_step: float) -> pd.DataFrame:
    """Return two products of one sector with a one-hour dip, and what is asked for beside it."""
    time, rng = series(5)
    frames = []
    for product in ("QLP", "TESS-SPOC"):
        flux = 1.0 + box(time, 0.004, HOUR) + rng.normal(0.0, 0.0008, time.size)
        if spike_in == product:
            flux[int(np.argmin(np.abs(time - (T0 - 1.0 * HOUR))))] += 0.03
        background = 50.0 + rng.normal(0.0, 0.1, time.size)
        background[np.abs(time - T0) <= 0.5 * HOUR] += background_step
        frames.append(
            pd.DataFrame(
                {
                    "time_btjd": time,
                    "flux_norm": flux,
                    "background": background,
                    "quality": 0,
                    "sector": 72,
                    "camera": 1,
                    "ccd": 2,
                    "source_product": product,
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


def test_the_columns_of_a_tce_cover_both_products_and_the_sector_state() -> None:
    chosen = {72: "QLP"}
    summary = {"cotrended_sectors": [], "uncotrended_sectors": [72]}
    tce = ([T0], HOUR, 0.004)
    quiet = event_artefacts(star_points(spike_in=None, background_step=0.0), chosen, tce, CFG)
    assert quiet["background_excursion_state"] == MEASURED
    assert not quiet["triage_background_excursion"]
    assert not quiet["triage_overshoot"]
    assert not quiet["triage_adjacent_brightening"]
    assert quiet["event_basis_state"] == "unknown"
    assert not quiet["event_no_basis"]
    assert quiet["orbit_days_from_start"] == pytest.approx(T0 - 2000.0, abs=0.01)
    assert np.isnan(quiet["orbit_days_from_start_2"])
    # The spike is in the second product only, and the background jumps at the event.
    busy = event_artefacts(
        star_points(spike_in="TESS-SPOC", background_step=1.5), chosen, tce, CFG, summary
    )
    assert busy["triage_background_excursion"]
    assert busy["background_excursion_sigma"] > 5
    assert busy["triage_adjacent_brightening"]
    assert busy["adjacent_spike_product"] == "TESS-SPOC"
    assert busy["event_basis_state"] == "no basis"
    assert busy["event_no_basis"]


def test_an_event_without_data_has_no_measure_and_sets_no_rule() -> None:
    points = star_points(spike_in=None, background_step=0.0)
    out = event_artefacts(points, {72: "QLP"}, ([3000.0], HOUR, 0.004), CFG)
    assert out["background_excursion_state"] == NOT_MEASURED
    assert out["flux_shape_state"] == NOT_MEASURED
    assert out["event_basis_state"] == "no data"
    assert not any(out[c] for c in out if c.startswith("triage_"))


def test_a_proposed_rule_counts_only_once_it_is_adopted() -> None:
    row = {"triage_edge": False, "triage_background_excursion": True, "triage_no_basis": True}
    assert [c for c, _ in active_reasons(CFG)][: len(TRIAGE_REASONS)] == [
        c for c, _ in TRIAGE_REASONS
    ]
    adopted = {**CFG, "background_excursion": {**CFG["background_excursion"], "adopted": True}}
    waiting = {**CFG, "background_excursion": {**CFG["background_excursion"], "adopted": False}}
    assert "background excursion at the event" in triage_reasons(row, active_reasons(adopted))
    assert "background excursion at the event" not in triage_reasons(row, active_reasons(waiting))
    # Every proposed rule has its table, with the switch, in the configuration.
    for _, _, table in PROPOSED_REASONS:
        assert isinstance(CFG[table]["adopted"], bool)


def test_the_same_time_excess_is_in_units_of_the_poisson_scatter() -> None:
    out = same_time_triage([(131, 69.1)], CFG["same_time"])
    assert out["same_time_sigma"] == pytest.approx((131 - 69.1) / np.sqrt(69.1))
    assert not out["triage_same_time"]  # a ratio of 1.9: below the first rule's level
    assert np.isnan(same_time_triage([], CFG["same_time"])["same_time_sigma"])


def test_a_tagged_report_directory_lies_beside_the_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GOLGE_PREVIEW_TAG", raising=False)
    first = preview_dir("campaign-4")
    monkeypatch.setenv("GOLGE_PREVIEW_TAG", "abc1234")
    second = preview_dir("campaign-4")
    assert first.name == "campaign-4"
    assert second.name == "campaign-4@abc1234"
    assert second.parent == first.parent
