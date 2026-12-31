"""The mass limit from epoch velocities (scripts/p4_velocities.py; docs/reports/p4-velocities.md)."""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import p4_velocities as velocities

NONE = np.array([0.0])


def quiet(error: float, n: int = 40) -> velocities.Epochs:
    """Return a star that does not move, observed over five years."""
    rng = np.random.default_rng(5)
    when = np.sort(rng.uniform(-1000.0, 900.0, n))
    return velocities.cleaned(when, 20.0 + rng.normal(0.0, error, n), np.full(n, error))


def test_jupiter_moves_the_sun_by_its_known_velocity() -> None:
    k = velocities.semi_amplitude(np.array([1.0]), np.array([1.0]), 4332.6, NONE)
    assert k[0] * 1e3 == pytest.approx(12.47, abs=0.05)


def test_a_circular_orbit_recedes_before_the_transit() -> None:
    v = velocities.motion(np.array([-2.5, 0.0, 2.5]), 0.0, 10.0, NONE, np.array([1.1]))
    np.testing.assert_allclose(v[0], [1.0, 0.0, -1.0], atol=1e-9)


def test_an_eccentric_orbit_repeats_and_has_the_mean_it_should() -> None:
    e, w = np.array([0.6]), np.array([0.7])
    when = np.linspace(0.0, 10.0, 20_001)[:-1]
    v = velocities.motion(when, 3.0, 10.0, e, w)[0]
    assert v.max() - v.min() == pytest.approx(2.0, abs=1e-3)
    assert v.mean() == pytest.approx(0.0, abs=1e-3)
    again = velocities.motion(when + 10.0, 3.0, 10.0, e, w)[0]
    np.testing.assert_allclose(v, again, atol=1e-6)
    at_transit = velocities.motion(np.array([3.0]), 3.0, 10.0, e, w)[0, 0]
    assert at_transit == pytest.approx(0.6 * math.cos(0.7), abs=1e-6)


def test_broken_epochs_are_left_out() -> None:
    rv = np.array([10.0, 11.0, 9.0, 10.5, -900.0, 9.5, 10.2, 60.0])
    kept = velocities.cleaned(np.arange(8.0), rv, np.ones(8))
    assert kept.left_out == 2
    assert kept.rv.max() < 12


def test_a_star_that_does_not_move_has_no_stellar_companion() -> None:
    found = velocities.judge(quiet(1.0), 0.0, 15.0, (1.0, 0.1), 1)
    assert found["says"] in {velocities.PLANET, velocities.NOT_A_STAR}
    assert found["mass_p99_7"] < 80
    assert velocities.judge(quiet(30.0), 0.0, 15.0, (1.0, 0.1), 1)["says"] == velocities.OPEN


def test_a_stellar_companion_is_called_a_star() -> None:
    rng = np.random.default_rng(9)
    epochs, t0, period = velocities.made_up(quiet(1.0), 1.0, 200.0, rng)
    found = velocities.judge(epochs, t0, period, (1.0, 0.05), 1)
    assert found["says"] == velocities.A_STAR
    assert found["mass_p0_3"] < 200 < found["mass_p99_7"]
