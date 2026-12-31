"""The joint shape test T3J (scripts/p4_joint_fit.py; docs/reports/p4-joint-fit.md)."""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import p4_joint_fit as joint
from golge.vetting import shape

STAR = shape.Star(1.3, 0.13, 0.85, 0.04, 0.45, 0.15, 0.1)
T14 = 0.12
SPANS = {55: (0.0, 24.0), 81: (700.0, 724.0), 92: (985.0, 1009.0)}


def light_curve(
    theta: list[float], noise: float = 5e-4, cadence_s: float = 600.0
) -> tuple[pd.DataFrame, float]:
    """Return three sectors of white noise with the transits of ``theta``, and their depth."""
    rng = np.random.default_rng(1)
    parts = []
    for sector, (lo, hi) in SPANS.items():
        when = np.arange(lo, hi, cadence_s / 86400.0)
        when = when[(when < lo + 11.0) | (when > lo + 12.5)]
        parts.append(
            pd.DataFrame(
                {
                    "time_btjd": when,
                    "flux_norm": 1.0 + rng.normal(0.0, noise, len(when)),
                    "quality": 0,
                    "sector": sector,
                    "cadence_s": cadence_s,
                    "source_product": "QLP",
                }
            )
        )
    points = pd.concat(parts, ignore_index=True)
    return joint.inject(points, theta)


def theta(k: float = 0.09, b: float = 0.3, period: float = 13.52, t0: float = 4.0) -> list[float]:
    """Return a circular transit around ``STAR``."""
    return [t0, period, k, b, STAR.rho_solar, STAR.u1, STAR.u2, 0.0, 0.0]


def test_a_circular_orbit_gives_the_curve_of_t3() -> None:
    when = np.linspace(-0.2, 0.2, 200)
    data = shape.Data(when, np.ones_like(when), 1e-3, 600.0 / 86400.0)
    ours = joint.Curves([data], 0.0, 13.52).flux(theta(t0=0.0))
    theirs = shape._Model(data, 0.0).flux(np.array([0.0, 0.09, 0.3, 13.52, 1.3, 0.45, 0.15]))  # noqa: SLF001 - T3's own model
    assert ours is not None
    assert theirs is not None
    np.testing.assert_allclose(ours[0], theirs, atol=1e-7)


def test_an_orbit_that_touches_the_star_is_refused() -> None:
    data = shape.Data(np.linspace(-0.2, 0.2, 50), np.ones(50), 1e-3, 0.002)
    values = theta(t0=0.0)
    values[7] = 0.97
    assert joint.Curves([data], 0.0, 13.52).flux(values) is None


def test_the_period_is_found_from_one_event() -> None:
    points, _ = light_curve(theta())
    found, why = joint.find_period(joint.box_depths(points, T14), [4.0], T14)
    assert why == ""
    assert found is not None
    assert found.period == pytest.approx(13.52, abs=2e-4)
    assert found.cycles == [0, 1, 52, 53, 73, 74]


def test_an_epoch_without_a_dip_refuses_the_period() -> None:
    points, _ = light_curve(theta())
    flat = (points["time_btjd"] - (4.0 + 52 * 13.52)).abs() < 0.2
    points.loc[flat, "flux_norm"] = 1.0
    found, _ = joint.find_period(joint.box_depths(points, T14), [4.0], T14)
    assert found is None or 52 not in found.cycles or abs(found.period - 13.52) > 1e-3


def test_a_single_dip_gives_no_period() -> None:
    points, _ = light_curve(theta(period=2000.0))
    found, why = joint.find_period(joint.box_depths(points, T14), [4.0], T14)
    assert found is None
    assert why == "no period is accepted"


def test_equal_dips_pass_and_unequal_or_secondary_ones_fail() -> None:
    points, _ = light_curve(theta())
    boxes = joint.box_depths(points, T14)
    found, _ = joint.find_period(boxes, [4.0], T14)
    assert found is not None
    signs = joint.binary_signs(boxes, found)
    assert not signs["odd_even_differ"]
    assert not signs["secondary_seen"]
    # The same dips read as those of half the period: every other one is missing its twin.
    second, _ = joint.inject(points, [4.0 + 13.52 / 2, *theta(k=0.05)[1:]])
    assert joint.binary_signs(joint.box_depths(second, T14), found)["secondary_seen"]
    found.depths = [
        d * (1.5 if n % 2 else 1.0) for d, n in zip(found.depths, found.cycles, strict=True)
    ]
    assert joint.binary_signs(boxes, found)["odd_even_differ"]


def result(low: float, high: float, grazing: float, ratio: float) -> joint.JointResult:
    middle = math.sqrt(low * high)
    return joint.JointResult(
        {"radius_rjup": [low, middle, high], "t12_over_t14": [ratio] * 3},
        grazing,
        low,
        high,
        0.0,
        1,
    )


@pytest.mark.parametrize(
    ("low", "high", "grazing", "ratio", "expected"),
    [
        (0.8, 1.1, 0.0, 0.1, joint.PASS),
        (2.1, 2.6, 0.0, 0.1, joint.FAIL),
        (0.8, 1.1, 0.6, 0.1, joint.INCONCLUSIVE),
        (0.8, 1.1, 0.0, 0.45, joint.INCONCLUSIVE),
        (0.8, 2.5, 0.0, 0.1, joint.INCONCLUSIVE),
    ],
)
def test_the_levels_are_those_of_t3(
    low: float, high: float, grazing: float, ratio: float, expected: str
) -> None:
    quiet = {"odd_even_differ": False, "secondary_seen": False}
    assert joint.judge(result(low, high, grazing, ratio), quiet, 3.0)[0] == expected


def test_the_joint_fit_recovers_the_radius(monkeypatch: pytest.MonkeyPatch) -> None:
    points, _ = light_curve(theta(), cadence_s=1800.0)
    boxes = joint.box_depths(points, T14)
    found, _ = joint.find_period(boxes, [4.0], T14)
    assert found is not None
    monkeypatch.setitem(joint.levels(), "fit_nlive", 40)
    monkeypatch.setitem(joint.levels(), "fit_dlogz", 1.0)
    done = joint.fit_and_judge(points, boxes, found, STAR, T14, found.cycles)
    true = 0.09 * STAR.radius_rsun * joint.RSUN_IN_RJUP
    assert done["fit"]["radius_rjup_p2_5"] < true < done["fit"]["radius_rjup_p97_5"]
    assert done["T3J"] == joint.PASS


def system(kind: str, verdict: str, *, held: bool | None) -> dict[str, object]:
    return {"kind": kind, "T3J": verdict, "interval_holds_truth": held, "truth": {"grazing": False}}


@pytest.mark.parametrize(
    ("missed", "slipped", "passed"), [(0, 0, True), (12, 3, True), (13, 0, False), (0, 4, False)]
)
def test_the_test_passes_only_at_its_levels(missed: int, slipped: int, *, passed: bool) -> None:
    n = joint.EACH_KIND
    systems = [system("planet", joint.PASS, held=i >= missed) for i in range(n)]
    systems += [
        system("companion", joint.PASS if i < slipped else joint.FAIL, held=True) for i in range(n)
    ]
    out = joint.summarise(systems, [{"kind": "planet", "refused": ""}])
    assert out["passed"] is passed
    assert not joint.summarise(systems[1:], [])["passed"]


def test_a_dip_without_flux_on_one_side_is_not_fitted() -> None:
    points, _ = light_curve(theta())
    found, _ = joint.find_period(joint.box_depths(points, T14), [4.0], T14)
    assert found is not None
    assert len(joint.usable_dips(points, found, T14, found.cycles)[0]) == len(found.cycles)
    at = found.t0 + found.cycles[0] * found.period
    cut = points[~points["time_btjd"].between(at + 0.6 * T14, at + 10 * T14)]
    dips, _, left = joint.usable_dips(cut, found, T14, found.cycles)
    assert left == [found.cycles[0]]
    assert len(dips) == len(found.cycles) - 1
