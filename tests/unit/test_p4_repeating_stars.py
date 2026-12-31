"""The stars that only the repeating rule removed (scripts/p4_repeating_stars.py)."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_p4_joint_fit import T14, light_curve, theta

import p4_joint_fit as joint
import p4_repeating_stars as repeating


def tce(  # noqa: PLR0913 - one row of a table
    kind: str,
    t0: float,
    second: float = np.nan,
    *,
    snr: float = 20.0,
    reasons: str = "repeating events",
    known: bool = False,
) -> dict[str, object]:
    """Return one row of a triage table."""
    return {
        "tic_id": 1,
        "tce_id": f"{kind}-{t0}",
        "kind": kind,
        "snr": snr,
        "t0_btjd": t0,
        "t0_2_btjd": second,
        "duration_days": T14,
        "depth": 0.008,
        "triage_reasons": reasons,
        "known_object": known,
    }


def test_only_the_repeating_rule_alone_makes_a_tce_clean() -> None:
    table = pd.DataFrame(
        [
            tce("single", 1.0),
            tce("single", 2.0, reasons="edge; repeating events"),
            tce("single", 3.0, reasons=""),
            tce("single", 4.0, known=True),
        ]
    )
    assert repeating.clean_tces(table)["t0_btjd"].tolist() == [1.0]


def test_a_single_goes_before_a_duo_and_a_duo_before_a_periodic() -> None:
    rows = [tce("periodic", 1.0, snr=90.0), tce("duo", 2.0, 5.0, snr=50.0), tce("single", 3.0)]
    assert repeating.first_event(pd.DataFrame(rows))[0] == [3.0]
    assert repeating.first_event(pd.DataFrame(rows[:2]))[0] == [2.0, 5.0]
    assert repeating.first_event(pd.DataFrame(rows[:1]))[0] == [1.0]


def test_a_planet_passes_and_a_dip_off_its_period_stops_it() -> None:
    points, _ = light_curve(theta())
    clean = pd.DataFrame([tce("single", 4.0), tce("single", 17.52, snr=10.0)])
    read = repeating.read_star(points, clean)
    assert read["stopped"] == ""
    assert read["ephemeris"]["period"] == pytest.approx(13.52, abs=2e-4)
    more = pd.concat([clean, pd.DataFrame([tce("duo", 9.0, 17.52)])], ignore_index=True)
    assert repeating.read_star(points, more)["stopped"] == "unexplained dips"


def test_a_binary_with_a_second_eclipse_is_stopped() -> None:
    points, _ = light_curve(theta())
    points, _ = joint.inject(points, theta(k=0.05, t0=4.0 + 13.52 / 2))
    assert (
        repeating.read_star(points, pd.DataFrame([tce("single", 4.0)]))["stopped"]
        == "secondary eclipse"
    )


def test_dips_without_one_period_are_stopped() -> None:
    points, _ = light_curve(theta(period=2000.0))
    assert repeating.read_star(points, pd.DataFrame([tce("single", 4.0)]))["stopped"] == "no period"
