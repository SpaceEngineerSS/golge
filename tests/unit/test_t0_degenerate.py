"""The mid-time uncertainty of events whose ramps are not sampled; synthetic events."""

import numpy as np

from golge.search.single import _trapezoid, fit_t0

CADENCE = 600.0 / 86400.0  # the 10-minute cadence
DURATION = 0.041667  # one hour: six cadences, ramps of 0.6 cadence
DRAWS = 300


def errors(scale: float) -> np.ndarray:
    """Return the fitted uncertainty of DRAWS one-hour events, the flux multiplied by ``scale``."""
    rng = np.random.default_rng(20261209)
    time = 2500.0 + np.arange(400) * CADENCE
    out = []
    for _ in range(DRAWS):
        t0 = 2501.3 + rng.uniform(0.0, CADENCE)
        residual = _trapezoid(time, t0, 0.65, DURATION) + rng.normal(0.0, 0.01, time.size)
        guess = (float(time[np.argmin(np.abs(time - t0))]), DURATION, 0.65)
        out.append(fit_t0(time, residual * scale, guess, (0.01, 0.0))[1])
    return np.array(out)


def test_no_uncertainty_exceeds_the_bound_of_the_fit() -> None:
    found = errors(1.0)
    finite = found[np.isfinite(found)]
    # Before 2026-12-11 one draw in six returned thousands of days here.
    assert np.isnan(found).sum() > DRAWS // 4
    assert finite.size == 0 or float(finite.max()) <= DURATION


def test_rounding_cannot_move_an_uncertainty_beyond_the_bound() -> None:
    # The same events with the flux changed in its last digits: whatever the
    # fit returns, it is missing or within one duration, on both sides.
    first, second = errors(1.0), errors(1.0 + 1e-15)
    for found in (first, second):
        finite = found[np.isfinite(found)]
        assert finite.size == 0 or float(finite.max()) <= DURATION
    both = np.isfinite(first) & np.isfinite(second)
    assert float(np.abs(first[both] - second[both]).max(initial=0.0)) <= DURATION


def test_a_well_sampled_event_keeps_its_uncertainty() -> None:
    rng = np.random.default_rng(5)
    time = 2500.0 + np.arange(2000) * (120.0 / 86400.0)  # the 2-minute cadence
    duration, depth, t0 = 0.2, 0.01, 2501.4
    residual = _trapezoid(time, t0, depth, duration) + rng.normal(0.0, 0.001, time.size)
    fitted, error = fit_t0(time, residual, (t0 + 0.01, duration, depth), (0.001, 0.0))
    assert abs(fitted - t0) < 3 * error
    assert 0.0 < error < 0.01 * duration
