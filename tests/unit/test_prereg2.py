"""Tests of the rules of pre-registration 2 (golge.campaign.prereg2)."""

import numpy as np

from golge.campaign import prereg2
from golge.config import load_config

CFG = load_config("exploratory")["prereg2"]
STAGE1 = load_config("exploratory")["triage"]["edge"]


def test_edge_v2_sets_an_event_just_after_a_short_gap() -> None:
    # 200-s cadences with a 0.21-d gap in mid-orbit (TIC 284992028's case).
    cadence = 200 / 86400
    time = np.concatenate([np.arange(0.0, 10.0, cadence), np.arange(10.21, 20.0, cadence)])
    cols = prereg2.edge_v2(time, 10.245, 0.052, STAGE1, CFG["edge"])
    assert not cols["edge_stage1"]
    assert cols["edge_v2"]
    assert cols["edge_v2_fallback"]
    far = prereg2.edge_v2(time, 5.0, 0.2, STAGE1, CFG["edge"])
    assert not any(far[k] for k in ("edge_v2", "edge_v2_fallback", "edge_stage1"))


def _events(times: list[float], depth: float = 0.0083) -> list[prereg2.Event]:
    return [prereg2.Event(t, 0.015, depth, 0.0004, 0.14) for t in times]


def test_three_events_of_one_period_are_consistent() -> None:
    # TIC 207363637's events, with no data elsewhere.
    events = _events([1922.924672, 2687.500974, 3382.608869])
    result = prereg2.repeating_consistency(
        events, lambda _t, _d: 0.0, (1900.0, 3400.0), CFG["repeating"]
    )
    assert result["consistent"]
    assert abs(result["period"] - 69.509) < 0.01


def test_a_covered_epoch_without_an_event_breaks_consistency() -> None:
    events = _events([1922.924672, 2687.500974, 3382.608869])
    result = prereg2.repeating_consistency(
        events, lambda _t, _d: 1.0, (1900.0, 3400.0), CFG["repeating"]
    )
    assert not result["consistent"]
    assert result["reason"] == "missed epoch"


def test_unequal_depths_are_variability() -> None:
    events = [*_events([100.0, 200.0]), prereg2.Event(300.0, 0.01, 0.02, 0.0004, 0.14)]
    result = prereg2.repeating_consistency(
        events, lambda _t, _d: 0.0, (0.0, 400.0), CFG["repeating"]
    )
    assert result["reason"] == "depths"


def test_coverage_share_counts_cadences() -> None:
    cadence = 0.01
    covered = prereg2.coverage_share(np.arange(0.0, 1.0, cadence), cadence)
    assert covered(0.5, 0.2) == 1.0
    assert covered(5.0, 0.2) == 0.0


def test_t3_v2_needs_both_sides_and_a_narrow_radius() -> None:
    cadence = 200 / 86400
    time = np.arange(-1.0, 1.0, cadence)
    assert prereg2.t3_side_coverage(time, 0.0, 0.1, cadence, CFG["t3"], 4.0)["coverage_ok"]
    half = prereg2.t3_side_coverage(time[time > -0.03], 0.0, 0.1, cadence, CFG["t3"], 4.0)
    assert not half["coverage_ok"]
    assert prereg2.t3_v2("PASS", [0.9, 1.0, 1.2], coverage_ok=True, factor=3.0)[0] == "PASS"
    assert (
        prereg2.t3_v2("PASS", [0.08, 2.85, 5.74], coverage_ok=True, factor=3.0)[0] == "INCONCLUSIVE"
    )
    assert (
        prereg2.t3_v2("PASS", [0.9, 1.0, 1.2], coverage_ok=False, factor=3.0)[0] == "INCONCLUSIVE"
    )
    assert prereg2.t3_v2("FAIL", [3.0, 4.0, 5.0], coverage_ok=True, factor=3.0)[0] == "FAIL"


def test_binarity_fails_on_a_stellar_orbit_with_a_conjunction_at_the_event() -> None:
    cfg = CFG["binarity"]
    # e = 0, omega = 90 deg: the primary conjunction is at the periastron time, t = n P.
    circular = prereg2.Orbit("SB1", 10.0, 0.001, 0.0, 0.01, 0.0, 0.0, 90.0, 0.0, 0.3)
    common = {"sb2_or_eb": False, "acceleration": False, "ruwe": 1.0, "cfg": cfg}
    assert prereg2.binarity_verdict([circular], 50.0, rv=None, **common)[0] == "FAIL"
    # A quarter phase from both conjunctions: a companion, not the eclipser.
    assert prereg2.binarity_verdict([circular], 52.5, rv=None, **common)[0] == "INCONCLUSIVE"
    quiet = {"transits": 20.0, "pvalue": 0.5, "gof": 0.1}
    assert prereg2.binarity_verdict([], 0.0, rv=quiet, **common) == ("PASS", "")
    assert prereg2.binarity_verdict([], 0.0, rv=None, **common) == ("PASS", "astrometry only")
    noisy = {"transits": 20.0, "pvalue": 1e-6, "gof": 9.0}
    assert prereg2.binarity_verdict([], 0.0, rv=noisy, **common)[0] == "INCONCLUSIVE"


def test_conjunction_spread_is_the_timing_error_not_a_phase_wrap() -> None:
    # The secondary is half a period from the event; its spread must stay small.
    orbit = prereg2.Orbit("SB1", 10.0, 0.001, 0.0, 0.01, 0.0, 0.0, 90.0, 0.0, 0.3)
    off = prereg2.conjunction_offsets(orbit, 50.0, 20000, seed=1)
    assert abs(off["primary_median"]) < 0.005
    assert abs(abs(off["secondary_median"]) - 5.0) < 0.005
    assert off["secondary_sigma"] < 0.05


def test_a_blocked_service_gives_t6_not_run() -> None:
    # A6: one service never answers; after the retries and the extra round the
    # snapshot is incomplete and T6 is NOT RUN (fail-closed).
    waits: list[float] = []

    def blocked() -> object:
        msg = "blocked"
        raise ConnectionError(msg)

    snapshot = prereg2.catalogue_snapshot(
        {"SIMBAD": blocked, "VSX": lambda: [{"name": "none"}]},
        attempts=3,
        pause_s=15.0,
        retry_after_s=3600.0,
        sleep=waits.append,
        now=lambda: "2026-12-20T00:00:00+00:00",
    )
    assert not snapshot["complete"]
    assert snapshot["catalogues"]["VSX"]["complete"]
    assert len(snapshot["catalogues"]["VSX"]["sha256"]) == 64
    assert waits == [15.0, 15.0, 3600.0, 15.0, 15.0]
    verdict = prereg2.t6_withheld(snapshot)
    assert verdict is not None
    assert verdict[0] == "NOT RUN"
    assert "SIMBAD" in verdict[1]


def test_a_complete_snapshot_lets_t6_be_judged() -> None:
    snapshot = prereg2.catalogue_snapshot(
        {"VSX": list},
        attempts=3,
        pause_s=15.0,
        retry_after_s=3600.0,
        sleep=lambda _s: None,
        now=lambda: "2026-12-20T00:00:00+00:00",
    )
    assert snapshot["complete"]
    assert prereg2.t6_withheld(snapshot) is None
